import base64
import io
from datetime import datetime, timedelta

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestPortfolioCollections(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True, mail_notrack=True))
        cls.today = fields.Date.context_today(cls.env["gh.kpi.service"])
        cls.history = cls.env["gh.history.service"]
        cls.config = cls.env["gh.dashboard.config"]._get_config()
        cls.config.write({"risk_band_basis": "instalments", "default_scope": "episode", "band_ontrack": 0.1267,
                          "band_norisk": 0.3801, "band_low": 0.9501, "band_atrisk": 1.2668, "band_high": 2.0269,
                          "par_1": 7, "par_2": 14, "par_3": 21})

    # ---------------------------------------------------------------- classification
    def test_risk_bands_instalment_multiples(self):
        """Decision D1 (4 Dec 2026): On track = zero arrears only; any arrears is at least No risk."""
        risk = lambda ps, arrears, inst=78940, dflt=False: self.history._risk_category(ps, arrears, inst, dflt, self.config)
        self.assertEqual(risk("ahead", 0), "ahead")
        self.assertEqual(risk("ontrack", 0), "ontrack")
        self.assertEqual(risk("behind", 0), "ontrack", "zero arrears is On track whatever the payment status")
        self.assertEqual(risk("ontrack", 5000), "norisk", "payment status On track no longer hides arrears")
        self.assertEqual(risk("ahead", 5000), "norisk", "Ahead with arrears is not Ahead")
        self.assertEqual(risk("behind", 10000), "norisk", "the old 10,000 On track sliver is now No risk")
        self.assertEqual(risk("behind", 30000), "norisk")
        self.assertEqual(risk("behind", 75000), "low")
        self.assertEqual(risk("behind", 100000), "atrisk")
        self.assertEqual(risk("behind", 160000), "high")
        self.assertEqual(risk("behind", 236820), "critical")
        self.assertEqual(risk("behind", 999999, dflt=True), "default")
        self.assertEqual(risk("behind", 30000, inst=200000), "norisk")

    def test_risk_bands_ugx(self):
        """Decision D2: fixed UGX limits, the same for every product."""
        self.config.write({"risk_band_basis": "ugx", "band_ugx_norisk": 30000, "band_ugx_low": 75000,
                           "band_ugx_atrisk": 100000, "band_ugx_high": 160000})
        risk = lambda arrears, inst: self.history._risk_category("behind", arrears, inst, False, self.config)
        for inst in (78940, 200000):
            self.assertEqual([risk(1, inst), risk(30000, inst), risk(30001, inst), risk(75000, inst), risk(100000, inst),
                              risk(160000, inst), risk(160001, inst)],
                             ["norisk", "norisk", "low", "low", "atrisk", "high", "critical"])
        self.assertEqual(self.env["gh.dashboard.config"]._fields["risk_band_basis"].default(self.config), "ugx")

    def test_recompute_risk_categories(self):
        rider = self.env["rider"].create({"first_name": "R", "last_name": "Recompute"})
        c = self.env["rider.contract"].create({"rider_id": rider.id})
        end = self.today - timedelta(days=self.today.weekday() + 1)
        snap = self.env["gh.contract.snapshot"].create({
            "period_type": "week", "period_end": end, "contract_id": c.id, "is_active": True, "arrears": 5000.0,
            "instalment": 78940.0, "payment_state": "ontrack", "risk_category": "ontrack", "source": "manual"})
        kpi = self.env["gh.kpi.snapshot"].create({"period_type": "week", "period_start": end - timedelta(days=6),
                                                  "period_end": end, "metric_code": "P11", "dim_key": "risk:norisk",
                                                  "value_count": 0, "source": "manual"})
        self.history._recompute_risk_categories()
        self.assertEqual(snap.risk_category, "norisk")
        self.assertGreaterEqual(kpi.value_count, 1)

    def test_period_resolution(self):
        svc = self.env["gh.kpi.service"]
        p = svc._resolve_period("week", "2026-11-26")
        self.assertEqual((p["from"], p["to"]), ("2026-11-23", "2026-11-29"))
        p = svc._resolve_period("quarter", "2026-11-26")
        self.assertEqual((p["from"], p["to"], p["label"]), ("2026-10-01", "2026-12-31", "Q4 2026"))
        p = svc._resolve_period("year", "2025-03-03")
        self.assertTrue(p["historic"])
        self.assertEqual(p["next_ref"], "2026-01-01")
        p = svc._resolve_period("custom", False, "2026-02-10", "2026-01-05")
        self.assertEqual((p["from"], p["to"]), ("2026-01-05", "2026-02-10"))

    def test_past_period_without_snapshot_says_no_data(self):
        """Decision D18: year 2025 never shows today's figures."""
        data = self.env["gh.kpi.service"].get_portfolio_dashboard(period_type="year", ref_date="2025-06-01")
        self.assertTrue(data["period"]["historic"])
        self.assertEqual(data["core"].get("error"), "no_data")
        self.assertIn("2025", data["core"]["message"])

    def test_par_buckets(self):
        par = lambda dpd: self.history._par_bucket(dpd, self.config)
        self.assertEqual([par(0), par(1), par(7), par(8), par(14), par(15), par(21), par(22), par(90)],
                         ["par0", "par7", "par7", "par14", "par14", "par21", "par21", "par28", "par28"])

    def test_default_scope(self):
        rider = self.env["rider"].create({"first_name": "D", "last_name": "Scope"})
        c = self.env["rider.contract"].create({"rider_id": rider.id})
        c.write({"state": "terminated"})
        self.env["default.tracking"].create({"contract_id": c.id, "date": self.today, "state": "ongoing"})
        ids = self.history._in_default_ids({c.id: "terminated"}, {c.id: "behind"}, self.config)
        self.assertIn(c.id, ids, "episode scope: terminated after a default, not written off")
        self.config.default_scope = "payment_state"
        self.assertNotIn(c.id, self.history._in_default_ids({c.id: "terminated"}, {c.id: "behind"}, self.config))
        self.config.default_scope = "episode"

    # ---------------------------------------------------------------- collections
    def test_payment_categories_and_check(self):
        rider = self.env["rider"].create({"first_name": "P", "last_name": "Cat"})
        contract = self.env["rider.contract"].create({"rider_id": rider.id})
        Log = self.env["payment.log"]
        when = datetime.combine(self.today, datetime.min.time()) + timedelta(hours=9)
        base = {"status": "success", "payment_type": "inbound", "attempt_date": when, "contract_id": contract.id}
        logs = Log.create([dict(base, amount=100, payment_reference="t-l", request_data='{"memo": "LEASE - MOBILE_MONEY - UXX1"}'),
                           dict(base, amount=50, payment_reference="t-s", request_data='{"memo": "SWAP"}'),
                           dict(base, amount=7, payment_reference="t-x", request_data='{"memo": "MYSTERY"}')])
        classify = self.env["gh.payment.category.rule"]._classifier()
        cats = {l.payment_reference: classify(l) for l in logs}
        self.assertEqual(cats, {"t-l": "lease", "t-s": "swap", "t-x": "other"})
        service = self.env["gh.kpi.service"]
        amounts, _ids = service._by_category(logs)
        self.assertEqual(amounts["lease"], 100)
        core = {"ok": True, "categories": [{"actual": v} for v in amounts.values()], "total": 157,
                "count": 3, "unmapped_count": 1}
        check = service._collections_checks(core)[0]
        self.assertFalse(check["ok"], "an unmapped receipt must fail C04")

    # ---------------------------------------------------------------- history
    def test_tracked_state_reconstruction_and_growth(self):
        rider = self.env["rider"].create({"first_name": "H", "last_name": "Ist"})
        contract = self.env["rider.contract"].create({"rider_id": rider.id})
        contract.write({"state": "running"})
        field = self.env["ir.model.fields"]._get("rider.contract", "state")
        msg = self.env["mail.message"].create({"model": "rider.contract", "res_id": contract.id,
                                               "message_type": "notification",
                                               "date": datetime.combine(self.today - timedelta(days=20), datetime.min.time())})
        self.env["mail.tracking.value"].create({"mail_message_id": msg.id, "field_id": field.id,
                                                "old_value_char": "Deposit", "new_value_char": "Running"})
        self.env.cr.execute("UPDATE rider_contract SET create_date = %s WHERE id = %s",
                            (datetime.combine(self.today - timedelta(days=40), datetime.min.time()), contract.id))
        contract.invalidate_recordset(["create_date"])
        d_before, d_after = self.today - timedelta(days=30), self.today - timedelta(days=10)
        values = self.history._tracked_values_at("rider.contract", "state", contract, [d_before, d_after])
        self.assertEqual(values[(contract.id, d_before)], "deposit", "before the first change: its old value, label mapped to key")
        self.assertEqual(values[(contract.id, d_after)], "running")

    def test_growth_identity_from_snapshots(self):
        Snap = self.env["gh.contract.snapshot"]
        Snap.search([]).unlink()
        riders = self.env["rider"].create([{"first_name": f"G{i}", "last_name": "Row"} for i in range(4)])
        contracts = self.env["rider.contract"].create([{"rider_id": r.id} for r in riders])
        e1, e2 = self.today - timedelta(days=14), self.today - timedelta(days=7)
        mk = lambda c, end: {"contract_id": c.id, "rider_id": c.rider_id.id, "period_type": "week", "period_end": end,
                             "is_active": True, "source": "manual"}
        Snap.create([mk(contracts[0], e1), mk(contracts[1], e1), mk(contracts[1], e2), mk(contracts[2], e2), mk(contracts[3], e2)])
        rows = self.env["gh.kpi.service"]._growth_rows("week", None, 10)
        self.assertEqual(len(rows), 1)
        g = rows[0]
        self.assertEqual((g["opening"], g["first_time"], g["returning"], g["exits"], g["closing"]), (2, 2, 0, 1, 3))
        self.assertTrue(g["ok"])
        self.assertEqual(g["retention"], 50.0)
        self.assertEqual(g["net_growth_pct"], 50.0, "(3 - 2) / 2")
        trends = self.env["gh.kpi.service"]._riders_trends(self.today, None, "week", "26w")
        self.assertEqual(trends["net_growth"]["pct"], 50.0)
        self.assertEqual((trends["net_growth"]["opening"], trends["net_growth"]["closing"]), (2, 3))

    # ---------------------------------------------------------------- targets and budget
    def _xlsx(self, rows):
        import openpyxl
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["metric_code", "period", "dimension", "value"])
        for r in rows:
            ws.append(r)
        buf = io.BytesIO()
        wb.save(buf)
        return base64.b64encode(buf.getvalue())

    def test_target_import_validation_and_lock(self):
        year = self.today.year
        version = self.env["gh.kpi.target.version"].create({"name": "Test plan", "kind": "original"})
        wizard = self.env["gh.target.import.wizard"].create({"version_id": version.id, "file": self._xlsx([
            ["C05", f"{year}-01", "lease", 1000], ["XX9", f"{year}-01", "", 1], ["C05", f"{year}-01", "lease", 2]])})
        wizard.action_import()
        self.assertIn("unknown metric code", wizard.report)
        self.assertIn("duplicate", wizard.report)
        self.assertFalse(version.line_ids, "nothing is imported while any row is invalid")
        wizard.file = self._xlsx([["C05", f"{year}-{m:02d}", "lease", 3100] for m in range(1, 13)])
        wizard.action_import()
        self.assertEqual(len(version.line_ids), 12)
        version.action_approve()
        self.assertEqual(version.state, "approved")
        with self.assertRaises(UserError):
            version.line_ids[0].value = 1
        with self.assertRaises(UserError):
            version.unlink()
        # monthly target spread by day: January 1-10 = 10/31 of 3,100
        Target = self.env["gh.kpi.target"]
        jan = fields.Date.to_date(f"{year}-01-01")
        self.assertAlmostEqual(Target._value(version, "C05", jan, jan + timedelta(days=9), "category:lease"), 1000.0)

    def test_variance_direction(self):
        v = self.env["gh.kpi.service"]._variance
        self.assertTrue(v(110, 100, "up")["favourable"])
        self.assertFalse(v(110, 100, "down")["favourable"], "costs above budget are unfavourable")
        self.assertEqual(v(110, 100, "up")["pct"], 10.0)
        self.assertIsNone(v(5, 0, "up")["pct"], "budget 0 gives n/a")
        self.assertIsNone(v(None, 100, "up")["favourable"])

    def test_all_dashboards_return_every_panel(self):
        service = self.env["gh.kpi.service"]
        for method in ("get_riders_dashboard", "get_portfolio_dashboard", "get_collections_dashboard", "get_budget_dashboard"):
            payload = getattr(service, method)()
            failed = {k: v.get("error") for k, v in payload.items()
                      if isinstance(v, dict) and v.get("ok") is False and v.get("error") != "live_only"}
            self.assertFalse(failed, f"{method}: {failed}")

    def test_round_2026_12_feedback_payload(self):
        """Client feedback 1 Dec 2026: UGX bands, weekly losses, new defaults %, waiting days, freshness."""
        service = self.env["gh.kpi.service"]
        group = self.env["gh.product.group"].create({"name": "Band test", "weekly_instalment_ref": 78940})
        core = service._portfolio_core([])
        row = next(b for b in core["band_ugx"] if b["group"] == "Band test")
        self.assertEqual(row["limits"], [10000.0, 30000.0, 75000.0, 100000.0, 160000.0],
                         "instalment multiples × 78,940, rounded to 100")
        group.unlink()
        payload = service.get_portfolio_dashboard()
        defaults = payload["defaults"]
        self.assertIn("weekly", defaults)
        self.assertIn("new_this_year", defaults)
        if defaults["weekly"]:
            self.assertLessEqual(len(defaults["weekly"]), 26)
        rep = payload["repossessions"]
        self.assertIn("waiting_rows", rep)
        self.assertEqual(rep["reconcile"]["riders_refinancing"],
                         rep["reconcile"]["waiting_available"] + rep["reconcile"]["other_available"])
        fresh = service.get_data_freshness()
        self.assertEqual(fresh["today"], fields.Date.to_string(self.today))
        if fresh["last_payment"]:
            self.assertEqual(fresh["days_since"], (self.today - fields.Date.to_date(fresh["last_payment"])).days)

    def test_licence_reminder_once(self):
        rider = self.env["rider"].create({"first_name": "L", "last_name": "Ic",
                                          "license_end_date": self.today + timedelta(days=10)})
        contract = self.env["rider.contract"].create({"rider_id": rider.id})
        contract.write({"state": "running"})
        Reminder = self.env["gh.licence.reminder"]
        first = Reminder._cron_licence_reminders().filtered(lambda a: a.res_id == rider.id)
        self.assertEqual(len(first), 1)
        self.assertEqual(first.date_deadline, rider.license_end_date)
        second = Reminder._cron_licence_reminders().filtered(lambda a: a.res_id == rider.id)
        self.assertFalse(second, "no duplicate while the first reminder is open")

    def test_check7_compares_frozen_live_snapshot(self):
        end = self.today - timedelta(days=(self.today.weekday() + 1))  # last Sunday
        self.env["gh.kpi.snapshot"]._upsert(self.env.company, "week", end - timedelta(days=6), end,
                                            [("R01", "", 0.0, 99999)], "cron")
        self.env["gh.contract.snapshot"].create({"contract_id": self.env["rider.contract"].create(
            {"rider_id": self.env["rider"].create({"first_name": "C", "last_name": "Seven"}).id}).id,
            "period_type": "week", "period_end": end, "source": "cron", "is_active": True})
        result = self.history.backfill(end - timedelta(days=1), end + timedelta(days=1), ("week",))
        self.assertEqual(result.get("frozen_week"), 1, "a live snapshot freezes its period")
        self.assertIn("R01 live 99,999", result["check7"][0])
