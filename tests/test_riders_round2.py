"""Riders & Customers, client feedback round 2 (C1, A8, D1, D2, D3, D5)."""
import base64
import importlib.util
import io
from datetime import timedelta
from pathlib import Path

import openpyxl
from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.tests import HttpCase, TransactionCase, tagged

MIGRATION = Path(__file__).resolve().parents[1] / "migrations" / "19.0.1.5.0" / "post-riders.py"


def load_migration():
    spec = importlib.util.spec_from_file_location("gh_post_riders", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@tagged("post_install", "-at_install")
class TestRidersRound2(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True, mail_notrack=True))
        cls.service = cls.env["gh.kpi.service"]
        cls.today = fields.Date.context_today(cls.service)
        cls.config = cls.env["gh.dashboard.config"]._get_config()
        cls.env["gh.product.group"].search([]).write({"active": False})
        cls.env["gh.vehicle.category.rule"].search([]).write({"active": False})
        # anything outside the fixture is out of the way
        cls.env["rider.contract"].search([("state", "in", ("running", "pause"))]).write({"state": "draft"})
        cls.env["fleet.vehicle"].search([]).write({"active": False})

        brand = cls.env["fleet.vehicle.model.brand"].create({"name": "R2Brand"})
        cls.model_a = cls.env["fleet.vehicle.model"].create({"name": "R2 Alpha", "brand_id": brand.id})
        cls.model_x = cls.env["fleet.vehicle.model"].create({"name": "R2 Loose", "brand_id": brand.id})
        cls.product_a = cls.env["product.product"].create({"name": "R2 lease A"})
        cls.group_a = cls.env["gh.product.group"].create({
            "name": "R2 Group A", "color_slot": "zembo",
            "product_ids": [(6, 0, cls.product_a.ids)], "vehicle_model_ids": [(6, 0, cls.model_a.ids)]})
        Rule = cls.env["gh.vehicle.category.rule"]
        Rule.create({"name": "contract", "sequence": 1, "category": "on_contract", "on_active_contract": True})
        Rule.create({"name": "available", "sequence": 80, "category": "available", "vehicle_states": "available"})

        def vehicle(model, state):
            v = cls.env["fleet.vehicle"].create({"model_id": model.id})
            v.write({"state": state})
            return v

        cls.v_on = vehicle(cls.model_a, "active")          # on contract
        cls.v_new = vehicle(cls.model_a, "available")      # unassigned, never contracted
        cls.v_refi = vehicle(cls.model_a, "available")     # unassigned, had a contract
        cls.v_loose = vehicle(cls.model_x, "available")    # model in no product group
        cls.v_nomodel = vehicle(cls.model_x, "available")  # no model at all (11 such bikes live on 24 Nov)
        cls.env.cr.execute("UPDATE fleet_vehicle SET model_id = NULL WHERE id = %s", (cls.v_nomodel.id,))
        cls.v_nomodel.invalidate_recordset(["model_id"])

        def rider(first, **vals):
            return cls.env["rider"].create(dict({"first_name": first, "last_name": "R2", "gender": "female",
                                                 "date_of_birth": cls.today - relativedelta(years=30)}, **vals))

        cls.r_valid = rider("Val", license_end_date=cls.today + timedelta(days=200), rider_license_number="L1")
        cls.r_expired = rider("Exp", license_end_date=cls.today - timedelta(days=3), rider_license_number="L2")
        cls.r_learner = rider("Lea", license_end_date=cls.today + timedelta(days=200), gh_permit_type="learner")
        cls.r_none = rider("Non", valid_driving_permit="no")
        cls.r_missing = rider("Mis", rider_license_number="L5")  # number but no end date
        cls.r_gone = rider("Gon")

        def contract(r, bike, state, start_days=10):
            c = cls.env["rider.contract"].create({"rider_id": r.id, "product_product_id": cls.product_a.id,
                                                   "bike_id": bike.id if bike else False})
            c.write({"state": state, "contract_start_date": cls.today - timedelta(days=start_days)})
            return c

        cls.c1 = contract(cls.r_valid, cls.v_on, "running")
        cls.c2 = contract(cls.r_expired, False, "running")
        cls.c3 = contract(cls.r_learner, False, "pause")
        cls.c4 = contract(cls.r_none, False, "running")
        cls.c5 = contract(cls.r_missing, False, "running")
        cls.c_old = contract(cls.r_gone, cls.v_refi, "closed", start_days=400)

    # ------------------------------------------------------------------ C1 period control
    def test_default_period_is_current_month_live(self):
        payload = self.service.get_riders_dashboard()
        self.assertEqual(payload["period"]["type"], "month")
        self.assertFalse(payload["historic"])
        self.assertEqual(payload["as_of"], fields.Date.to_string(self.today))
        for key in ("core", "fleet", "fleet_matrix", "licences", "safety", "flows", "trends"):
            self.assertTrue(payload[key]["ok"], f"{key}: {payload[key].get('error')}")
        self.assertEqual(payload["core"]["active_riders"]["value"], 5)
        self.assertNotIn("as_of_options", payload)

    def test_old_as_of_param_maps_to_a_week(self):
        payload = self.service.get_riders_dashboard(as_of=fields.Date.to_string(self.today - timedelta(days=60)))
        self.assertEqual(payload["period"]["type"], "week")
        self.assertTrue(payload["historic"])

    def test_past_period_without_snapshot_shows_no_data_never_today(self):
        far = self.today - relativedelta(years=3)
        self.env["gh.contract.snapshot"].search([]).unlink()
        payload = self.service.get_riders_dashboard(period_type="month", ref_date=fields.Date.to_string(far))
        self.assertTrue(payload["historic"])
        for key in ("core", "fleet", "fleet_matrix", "licences"):
            self.assertEqual(payload[key].get("error"), "no_data", key)
        # flows are counted over the period's dates; nothing started then
        self.assertTrue(payload["flows"]["ok"])
        self.assertEqual(payload["flows"]["first_time"]["value"], 0)
        self.assertTrue(payload["safety"]["ok"])

    def test_past_period_reads_the_snapshot(self):
        end = self.today - timedelta(days=self.today.weekday() + 8)  # a Sunday at least a week ago
        self.env["gh.history.service"]._snapshot_live("week", end, source="manual")
        live_fleet = self.service._fleet(self.today, None)
        payload = self.service.get_riders_dashboard(period_type="week", ref_date=fields.Date.to_string(end))
        self.assertTrue(payload["historic"])
        self.assertEqual(payload["snapshot_end"], fields.Date.to_string(end))
        self.assertEqual(payload["core"]["active_riders"]["value"], 5)
        fleet = payload["fleet"]
        self.assertTrue(fleet["ok"])
        self.assertFalse(fleet["live"])
        self.assertEqual(fleet["unassigned"]["value"], live_fleet["unassigned"]["value"])
        self.assertEqual(fleet["fleet_total"], live_fleet["fleet_total"])
        self.assertEqual(fleet["on_contract"]["value"], live_fleet["on_contract"]["value"])
        self.assertEqual(sum(r["total"]["value"] for r in fleet["unassigned_rows"]), fleet["unassigned"]["value"])
        # live-only panels say "no data", they do not vanish or show today's figures
        self.assertEqual(payload["fleet_matrix"]["error"], "no_data")
        self.assertEqual(payload["licences"]["error"], "no_data")
        # every stored figure drills to the stored values that make it up
        cell = fleet["unassigned_rows"][0]["total"]
        action = self.service.get_drill(cell["drill"]["kind"], cell["drill"]["args"])
        snaps = self.env["gh.kpi.snapshot"].search(action["domain"])
        self.assertEqual(sum(snaps.mapped("value_count")), cell["value"])
        # product filter uses the per-group dims
        filtered = self.service.get_riders_dashboard(product_group_id=self.group_a.id, period_type="week",
                                                     ref_date=fields.Date.to_string(end))
        self.assertEqual(filtered["fleet"]["unassigned"]["value"], 2)

    # ------------------------------------------------------------------ A8 / D1 vehicles
    def test_unassigned_table_and_no_model_row(self):
        fleet = self.service._fleet(self.today, None)
        self.assertEqual(fleet["unassigned"]["value"], 4)
        rows = {r["key"]: r for r in fleet["unassigned_rows"]}
        self.assertEqual(rows[self.group_a.id]["new"]["value"], 1)
        self.assertEqual(rows[self.group_a.id]["refinancing"]["value"], 1)
        self.assertEqual(rows["unmapped"]["total"]["value"], 1)
        self.assertEqual(rows["nomodel"]["total"]["value"], 1)
        self.assertEqual(sum(r["total"]["value"] for r in rows.values()), fleet["unassigned"]["value"])
        for r in rows.values():
            for part in ("new", "refinancing", "total"):
                self.assertEqual(len(r[part]["domain"][0][2]), r[part]["value"])
            self.assertEqual(r["new"]["value"] + r["refinancing"]["value"], r["total"]["value"])
        matrix = {r["key"]: r for r in fleet["matrix"]["rows"]}
        self.assertEqual(matrix["nomodel"]["total"], 1, "no-model bikes have their own row")
        self.assertEqual(matrix["unmapped"]["total"], 1)
        action = self.service.get_drill("fleet_cell", {"row_key": "nomodel", "label": "x"})
        self.assertEqual(action["domain"][0][2], [self.v_nomodel.id])
        by_model = {r["label"]: r for r in fleet["available_by_model"]}
        self.assertIn("No model set", by_model)

    def test_state_labels_are_distinct(self):
        labels = self.service._state_labels()
        if labels:
            self.assertEqual(len(set(labels.values())), len(labels), labels)

    def test_snapshot_rows_match_live_fleet(self):
        info = self.env["gh.history.service"]._vehicle_rows([self.today], live=True)[self.today]
        rows = {(c, d): n for c, d, _f, n in self.service._fleet_snapshot_rows(
            info[3]["categories"], info[1], info[3]["row_key"])}
        fleet = self.service._fleet(self.today, None)
        self.assertEqual(rows[("R06", "")], fleet["unassigned"]["value"])
        self.assertEqual(rows[("R07", "kind:fleet")], fleet["fleet_total"])
        self.assertEqual(rows[("R07", "kind:on_contract")], fleet["on_contract"]["value"])
        self.assertEqual(rows[("R06", "group:nomodel|kind:new")], 1)
        self.assertEqual(rows[(f"R06", f"group:{self.group_a.id}|kind:refinancing")], 1)

    def test_backfill_produces_fleet_dims(self):
        start = self.today - timedelta(days=21)
        self.env["gh.history.service"].backfill(start, self.today, ("week",), force=True)
        snaps = self.env["gh.kpi.snapshot"].search([("metric_code", "=", "R07"), ("dim_key", "=", "kind:fleet"),
                                                   ("period_type", "=", "week"), ("period_end", ">=", start)])
        self.assertTrue(snaps)
        trends = self.service._riders_trends(self.today, None, "week", "all")
        if trends["unassigned"]:
            self.assertIn("fleet", trends["unassigned"][-1])

    def test_migration_splits_vehicle_groups(self):
        mig = load_migration()
        tvs = self.env["fleet.vehicle.model.brand"].create({"name": "TVS"})
        alpha = self.env["fleet.vehicle.model"].create({"name": "ALPHA E-HLX", "brand_id": tvs.id})
        self.group_a.vehicle_model_ids = [(4, alpha.id)]  # sitting in another group: must move
        created = mig.split_vehicle_groups(self.env)
        self.assertEqual(len(created), 1, "WYLEX absent: skipped silently")
        self.assertEqual(created.vehicle_model_ids, alpha)
        self.assertNotIn(alpha, self.group_a.vehicle_model_ids)
        used = set(self.env["gh.product.group"].search([("id", "!=", created.id)]).mapped("color_slot"))
        self.assertNotIn(created.color_slot, used, "next free colour slot")
        self.assertFalse(mig.split_vehicle_groups(self.env), "idempotent")

    # ------------------------------------------------------------------ D2 accidents and incidents
    def test_accidents_and_incidents(self):
        incident = self.env["fleet.service.type"].create({"name": "Rider incident (R2)", "category": "service"})
        other = self.env["fleet.service.type"].create({"name": "R2 tyre", "category": "service"})
        self.config.incident_service_type_ids = [(5, 0, 0)]
        self.config.action_suggest_incident_types()
        self.assertIn(incident, self.config.incident_service_type_ids)
        self.assertNotIn(other, self.config.incident_service_type_ids)
        Acc = self.env["fleet.vehicle.accident"]
        Log = self.env["fleet.vehicle.log.services"]
        start = self.today.replace(day=1)
        Acc.create({"vehicle_id": self.v_on.id, "date": start})
        Acc.create({"vehicle_id": self.v_on.id, "date": start - timedelta(days=1)})  # previous period
        Log.create({"vehicle_id": self.v_on.id, "service_type_id": incident.id, "date": start})
        Log.create({"vehicle_id": self.v_on.id, "service_type_id": other.id, "date": start})
        payload = self.service.get_riders_dashboard(range_key="all")
        safety = payload["safety"]
        acc_in = Acc.search_count([("date", ">=", start), ("date", "<=", self.today)])
        self.assertEqual(safety["accidents"]["value"], acc_in)
        self.assertEqual(len(safety["accidents"]["domain"][0][2]), safety["accidents"]["value"])
        self.assertEqual(safety["incidents"]["value"],
                         Log.search_count([("date", ">=", start), ("date", "<=", self.today),
                                           ("service_type_id", "in", self.config.incident_service_type_ids.ids)]))
        bikes = payload["fleet"]["on_contract"]["value"]
        self.assertEqual(safety["accidents"]["per_100"], round(100.0 * acc_in / bikes, 1))
        trend = safety["trend"]
        self.assertEqual(sum(a["value"] for a in trend["accidents"]), Acc.search_count([("date", "<=", self.today)]))
        for bar in trend["accidents"] + trend["incidents"]:
            self.assertEqual(len(bar["domain"][0][2]), bar["value"])
        # no types chosen: no incidents, and no name matching in the KPI
        self.config.incident_service_type_ids = [(5, 0, 0)]
        safety = self.service._safety(self.service._resolve_period(), None, bikes)
        self.assertEqual(safety["incidents"]["value"], 0)
        self.assertFalse(safety["incidents"]["configured"])

    # ------------------------------------------------------------------ D3 licences
    def test_licence_groups(self):
        lic = self.service._licences(self.today, None)
        groups = {r["key"]: r for r in lic["rows"]}
        self.assertEqual([r["key"] for r in lic["rows"]], ["valid", "expired", "learner", "none", "missing"])
        self.assertEqual(groups["valid"]["domain"][0][2], [self.r_valid.id])
        self.assertEqual(groups["expired"]["domain"][0][2], [self.r_expired.id])
        self.assertEqual(groups["learner"]["domain"][0][2], [self.r_learner.id], "learner takes precedence")
        self.assertEqual(groups["none"]["domain"][0][2], [self.r_none.id])
        self.assertEqual(groups["missing"]["domain"][0][2], [self.r_missing.id])
        self.assertEqual(sum(r["count"] for r in lic["rows"]), lic["total"])
        core = self.service._riders_core(self.today, None)
        self.assertEqual(lic["total"], core["active_riders"]["value"])
        self.assertEqual(lic["expiring_count"]["count"], 0)

    def test_permit_type_on_the_rider_form(self):
        view = self.env.ref("Greenhub_dashboards.view_rider_form_gh_permit")
        arch = self.env["rider"].get_view(view.inherit_id.id, "form")["arch"]
        self.assertIn('name="gh_permit_type"', arch)

    # ------------------------------------------------------------------ D5 download
    def test_contract_list_totals_equal_the_dashboard(self):
        file = self.service.get_contract_list_xlsx()
        rows = self.service._portfolio_rows(self.today, False, None)
        core = self.service._portfolio_core(rows)
        totals = file["totals"]
        self.assertEqual(totals["contracts"], core["active_contracts"]["value"])
        self.assertAlmostEqual(totals["arrears"], core["total_arrears"]["value"], places=2)
        self.assertAlmostEqual(totals["late_fees"], core["total_arrears"]["late_fees"], places=2)
        self.assertAlmostEqual(totals["credit"], core["credit"]["value"], places=2)
        self.assertEqual(totals["ever_late_fee"], core["active_contracts"]["value"] - core["perfect"]["value"])
        book = openpyxl.load_workbook(io.BytesIO(base64.b64decode(file["content"])))
        sheet = book.active
        data = list(sheet.iter_rows(min_row=2, values_only=True))[:-1]  # last row = totals
        self.assertEqual(len(data), core["active_contracts"]["value"])
        self.assertAlmostEqual(sum(r[6] for r in data), core["total_arrears"]["value"], places=2)
        self.assertEqual(sum(1 for r in data if r[12] == "Yes"), totals["ever_late_fee"])
        self.assertEqual(sheet.cell(row=1, column=13).value, "Ever charged a late fee")
        filtered = self.service.get_contract_list_xlsx(product_group_id=self.group_a.id)
        self.assertEqual(filtered["rows"], 5)


UI_JS = """
    const wait = async (test, what) => {
        for (let i = 0; i < 150; i++) {
            const el = test();
            if (el) { return el; }
            await new Promise((r) => setTimeout(r, 100));
        }
        throw new Error("timed out waiting for " + what);
    };
    const noData = () => [...document.querySelectorAll(".gh .empty b")].filter((b) => /No data recorded/.test(b.textContent)).length;
    (async () => {
        await wait(() => document.querySelector(".gh .gh-title"), "dashboard title");
        if (noData()) { throw new Error("the current month must be live, not 'no data'"); }
        await wait(() => document.querySelector(".gh .gh-meta-t") && /to date/.test(document.querySelector(".gh .gh-meta").textContent), "period line");
        // download: the file is built on the server and handed to the browser as a blob link
        let downloaded = null;
        const create = URL.createObjectURL;
        URL.createObjectURL = (blob) => { downloaded = blob; return create.call(URL, blob); };
        document.querySelector(".gh .gh-download").click();
        await wait(() => downloaded && downloaded.size > 1000, "the xlsx download");
        // previous period, nothing recorded: status panels say so, live-only panels too, flows still show
        document.querySelector(".gh button[title='Previous period']").click();
        await wait(() => noData() >= 3, "no-data boxes for a past period");
        if (!/is over/.test(document.querySelector(".gh .gh-body").textContent)) { throw new Error("no past-period banner"); }
        if (!document.querySelector(".gh [data-gh-help='R13P']")) { throw new Error("period flows missing"); }
        // back to a running period
        document.querySelector(".gh button[title='Next period']").click();
        await wait(() => noData() === 0, "live again");
        await wait(() => document.querySelector(".gh [data-gh-help='R18L'] table"), "licence groups");
        console.log("test successful");
    })().catch((e) => console.error(e.message));
"""


@tagged("post_install", "-at_install")
class TestRidersRound2Ui(HttpCase):

    def test_period_bar_no_data_and_download(self):
        self.env["gh.contract.snapshot"].search([]).unlink()
        self.env["gh.kpi.snapshot"].search([]).unlink()
        product = self.env["product.product"].create({"name": "R2 UI lease"})
        self.env["gh.product.group"].create({"name": "R2 UI", "product_ids": [(6, 0, product.ids)]})
        rider = self.env["rider"].create({"first_name": "Ui", "last_name": "R2", "gender": "male"})
        self.env["rider.contract"].create({"rider_id": rider.id, "product_product_id": product.id}).write({"state": "running"})
        action = self.env.ref("Greenhub_dashboards.action_gh_riders_dashboard")
        self.browser_js(f"/odoo/action-{action.id}", UI_JS, login="admin", timeout=120)
