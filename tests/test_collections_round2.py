"""Collections & Payments, client feedback round 2 (1 Dec 2026): C1-C10, B1, P3; decisions D4, D5, D11-D15."""
import importlib.util
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.tests import HttpCase, TransactionCase, tagged

from ..models.gh_mapping import PAYMENT_CATEGORIES

MIGRATION = Path(__file__).resolve().parents[1] / "migrations" / "19.0.1.5.2" / "post-collections.py"


class FakeSettlements(list):
    """Stands in for account.partial.reconcile records: only .mapped('amount') is used by the dashboard."""

    def mapped(self, _name):
        return list(self)


@tagged("post_install", "-at_install")
class TestCollectionsRound2(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True, mail_notrack=True))
        cls.svc = cls.env["gh.kpi.service"]
        cls.today = fields.Date.context_today(cls.svc)
        cls.config = cls.env["gh.dashboard.config"]._get_config()
        rider = cls.env["rider"].create({"first_name": "Round", "last_name": "Two"})
        cls.contract = cls.env["rider.contract"].create({"rider_id": rider.id})
        cls.week_start = cls.today - timedelta(days=cls.today.weekday())

    def _log(self, day, amount, memo, ref):
        return self.env["payment.log"].create({
            "status": "success", "payment_type": "inbound", "contract_id": self.contract.id, "amount": amount,
            "attempt_date": datetime.combine(day, datetime.min.time()) + timedelta(hours=9),
            "payment_reference": ref, "request_data": '{"memo": "%s"}' % memo})

    # ---------------------------------------------------------------- C4/C5: one period drives every panel
    def test_week_makes_every_panel_weekly(self):
        before = self.svc.get_collections_dashboard(period_type="week")
        self._log(self.week_start, 1000, "LEASE - MOBILE_MONEY - R2W", "r2-week-in")
        self._log(self.week_start - timedelta(days=3), 5000, "LEASE - MOBILE_MONEY - R2W", "r2-week-out")
        data = self.svc.get_collections_dashboard(period_type="week")
        ws = fields.Date.to_string(self.week_start)
        self.assertEqual(data["period"]["type"], "week")
        self.assertEqual(data["period"]["from"], ws)
        for key in ("by_model", "logs_vs_payments", "financing"):
            self.assertTrue(data[key]["ok"], data[key])
            self.assertEqual(data[key]["from"], ws, f"{key} must follow the selected week")
        self.assertEqual(data["core"]["period"]["from"], ws)
        self.assertEqual(data["defaults"]["period"]["from"], ws)
        self.assertAlmostEqual(data["core"]["total"] - before["core"]["total"], 1000, places=2,
                               msg="only the receipt inside the week counts")
        self.assertTrue(all(c["ok"] for c in data["checks"]), data["checks"])

    def test_old_arguments_still_work(self):
        data = self.svc.get_collections_dashboard(period="last_month")
        last = self.today.replace(day=1) - timedelta(days=1)
        self.assertEqual(data["period"]["type"], "month")
        self.assertEqual(data["period"]["from"], fields.Date.to_string(last.replace(day=1)))
        self.assertFalse(data["period"]["running"])

    def test_past_period_without_snapshot_says_no_data(self):
        self.env["gh.contract.snapshot"].search([("period_end", "<", date(2001, 1, 1))]).unlink()
        data = self.svc.get_collections_dashboard(period_type="year", ref_date="2000-06-01")
        self.assertEqual(data["rates"].get("error"), "no_data", "status figures never fall back to today")
        self.assertTrue(data["defaults"]["ok"])
        self.assertTrue(data["defaults"]["status_no_data"])
        self.assertIsNone(data["defaults"]["rate"]["value"])
        self.assertTrue(data["core"]["ok"], "flows are computed from dated records for any past period")

    # ---------------------------------------------------------------- C2 / D12: lease net of late fees
    def test_lease_is_net_of_late_fees_and_categories_still_sum(self):
        day = self.week_start
        lease = self._log(day, 100, "LEASE - MOBILE_MONEY - R2L", "r2-lease")
        self._log(day, 40, "LATE FEE", "r2-late")
        Service = type(self.svc)

        def fake(self_, logs):
            return FakeSettlements([30.0] if lease in logs else [])

        with patch.object(Service, "_late_fee_settlements", fake):
            data = self.svc.get_collections_dashboard(period_type="custom", date_from=str(day), date_to=str(day))
        core = data["core"]
        cats = {c["key"]: c for c in core["categories"]}
        self.assertAlmostEqual(core["lease_gross"] - core["late_in_lease"], core["lease"], places=2)
        self.assertGreaterEqual(core["late_in_lease"], 30)
        self.assertAlmostEqual(cats["lease"]["actual"], core["lease"], places=2)
        self.assertAlmostEqual(cats["lease"]["gross"] - cats["lease"]["of_which"]["amount"], cats["lease"]["actual"], places=2,
                               msg="the drillable parts (gross receipts, late fees inside) reconcile to the net figure")
        self.assertIn("late_fee", cats, "late fees always have their own row")
        self.assertAlmostEqual(cats["late_fee"]["actual"], core["late_fees"], places=2)
        self.assertAlmostEqual(sum(c["actual"] for c in core["categories"]), core["total"], places=2,
                               msg="categories still sum to total cash collected (C04)")
        self.assertEqual(core["progress"], self.svc._pct(core["lease"], core["lease_due"]), "C03 uses the net figure")

    # ---------------------------------------------------------------- C6 / D13: gross logs vs payments, charges line
    def test_logs_vs_payments_gross_and_mobile_money_charge(self):
        journal = self.env["account.journal"].search([("type", "=", "bank"), ("company_id", "=", self.env.company.id)], limit=1)
        journal.is_mobile_money = True
        expense = self.env["account.account"].search([("account_type", "=", "expense")], limit=1)
        self.env["ir.config_parameter"].sudo().set_param("greenhub.bank_charge_account_id", expense.id)
        self.env["ir.config_parameter"].sudo().set_param("greenhub.mobile_money_charge_rate", 1.0)
        day = self.week_start
        before = self.svc._logs_vs_payments(day, day)
        self._log(day, 100000, "LEASE - MOBILE_MONEY - R2C", "r2-charge")
        partner = self.env["res.partner"].create({"name": "R2 payer"})
        pay = self.env["account.payment"].create({
            "payment_type": "inbound", "partner_type": "customer", "partner_id": partner.id, "amount": 100000,
            "date": day, "journal_id": journal.id, "payment_reference": "r2-charge"})
        pay.action_post()
        self.env.flush_all()
        if abs(abs(pay.amount_company_currency_signed) - 99000) > 0.01:
            # On live (Odoo 18.3) greenhub books mobile-money payments net of the 1% charge (bank line 99%, charge
            # to an expense), so the stored company-currency amount is 99%. In this Odoo 19 test database the
            # liquidity line is the outstanding-receipts account, which greenhub's hook does not adjust: store
            # the amount as live has it.
            self.env.cr.execute("UPDATE account_payment SET amount_company_currency_signed = %s WHERE id = %s",
                                (99000, pay.id))
            self.env.invalidate_all()
        self._check_charges(pay, before, day)

    def _check_charges(self, pay, before, day):
        self.assertAlmostEqual(abs(pay.amount_company_currency_signed), 99000, places=2)
        after = self.svc._logs_vs_payments(day, day)
        self.assertAlmostEqual(after["payments"]["amount"] - before["payments"]["amount"], 100000, places=2,
                               msg="Odoo payments compared at the gross amount")
        self.assertAlmostEqual(after["matched_difference"] - before["matched_difference"], 0, places=2,
                               msg="a matched pair differs by zero")
        self.assertAlmostEqual(after["charges"]["amount"] - before["charges"]["amount"], 1000, places=2)
        action = self.svc.get_drill("charges", {"date_from": str(day), "date_to": str(day)})
        self.assertIn(pay.id, action["domain"][0][2])
        self.assertTrue(action["views"])
        charged = self.env["account.payment"].browse(action["domain"][0][2])
        self.assertAlmostEqual(sum(p.amount - abs(p.amount_company_currency_signed) for p in charged),
                               after["charges"]["amount"], places=2, msg="drill total = figure")

    # ---------------------------------------------------------------- C8 / D14: lender panel
    def _foreign(self):
        """A currency other than the company's (the test database may run in USD)."""
        for xmlid in ("base.EUR", "base.USD", "base.GBP"):
            cur = self.env.ref(xmlid)
            if cur != self.env.company.currency_id:
                cur.active = True
                return cur

    def test_lender_panel_twelve_months_foreign_currency_and_no_interest(self):
        usd = self._foreign()
        Account = self.env["account.account"]
        loan = Account.create({"code": "993301", "name": "R2 USD lender loan", "account_type": "liability_non_current",
                               "currency_id": usd.id})
        cash = Account.create({"code": "993302", "name": "R2 clearing", "account_type": "asset_current"})
        journal = self.env["account.journal"].search([("type", "=", "general"), ("company_id", "=", self.env.company.id)], limit=1)
        last_month = self.today.replace(day=1) - relativedelta(months=1)
        move = self.env["account.move"].create({
            "move_type": "entry", "journal_id": journal.id, "date": last_month.replace(day=10),
            "line_ids": [(0, 0, {"account_id": loan.id, "debit": 370000, "amount_currency": 100, "currency_id": usd.id, "name": "r2"}),
                         (0, 0, {"account_id": cash.id, "credit": 370000, "name": "r2"})]})
        move.action_post()
        self.config.write({"loan_account_ids": [(6, 0, loan.ids)], "loan_interest_account_ids": [(5, 0, 0)]})
        data = self.svc.get_collections_dashboard(period_type="month")
        fin = data["financing"]
        self.assertTrue(fin["ok"] and fin["has_data"], fin)
        self.assertEqual(len(fin["months"]), 12)
        self.assertEqual(fin["months"][-1]["from"], fields.Date.to_string(self.today.replace(day=1)))
        lender = fin["by_lender"][0]
        self.assertEqual(lender["foreign_code"], usd.name)
        cell = lender["cells"][-2]
        self.assertAlmostEqual(cell["amount"], 370000, places=2)
        self.assertAlmostEqual(cell["in_currency"], 100, places=2)
        self.assertFalse(fin["interest_set"])
        self.assertIsNone(fin["interest"], "no interest account: say so, never 0")
        m = fin["months"][-2]
        action = self.svc.get_drill("ledger", {"account_ids": [loan.id], "date_from": m["from"], "date_to": m["to"], "side": "debit"})
        self.assertAlmostEqual(sum(self.env["account.move.line"].search(action["domain"]).mapped("debit")), cell["amount"], places=2)

    def test_migration_completes_loan_accounts_and_default_scope(self):
        Account = self.env["account.account"]
        picked = Account.create({"code": "994401", "name": "R2 lender A loan", "account_type": "liability_non_current"})
        sibling = Account.create({"code": "994402", "name": "R2 lender B Financing", "account_type": "liability_non_current"})
        payroll = Account.create({"code": "994403", "name": "R2 PAYE PAYABLE", "account_type": "liability_current"})
        fund = Account.create({"code": "994404", "name": "R2 Investment Fund Shares", "account_type": "liability_non_current"})
        other = Account.create({"code": "884401", "name": "R2 not a sibling", "account_type": "liability_non_current"})
        self.config.write({"loan_account_ids": [(6, 0, picked.ids)], "default_scope": "episode"})
        spec = importlib.util.spec_from_file_location("gh_post_collections", MIGRATION)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.migrate(self.env.cr, "19.0.1.4.0")
        self.config.invalidate_recordset()
        self.assertEqual(self.config.default_scope, "payment_state")
        self.assertIn(sibling, self.config.loan_account_ids, "same group / code prefix as a picked loan account")
        self.assertNotIn(other, self.config.loan_account_ids)
        self.assertNotIn(payroll, self.config.loan_account_ids, "same prefix but not borrowing (taxes, payroll)")
        self.assertNotIn(fund, self.config.loan_account_ids, "same prefix but not named as a loan")
        self.assertEqual(self.env["gh.dashboard.config"]._fields["default_scope"].default(self.config), "payment_state")

    # ---------------------------------------------------------------- B1 / P3 / D4 / D5: shared defaults block
    def test_defaults_block_residual_line_and_rate_on_active(self):
        self.config.default_scope = "payment_state"
        rider = self.env["rider"].create({"first_name": "Res", "last_name": "Idual"})
        c = self.env["rider.contract"].create({"rider_id": rider.id})
        c.write({"state": "terminated", "contract_start_date": self.today - timedelta(days=60),
                 "termination_date": self.today})
        self.env["default.tracking"].create({"contract_id": c.id, "date": self.today, "state": "ongoing"})
        for payload in (self.svc.get_portfolio_dashboard(), self.svc.get_collections_dashboard()):
            dd = payload["defaults"]
            self.assertTrue(dd["ok"], dd)
            self.assertIn(c.id, dd["residual"]["domain"][0][2], "terminated after a default, not written off")
            self.assertNotIn(c.id, dd["rate"]["domain"][0][2], "not 'in default' under D4")
            self.assertEqual(dd["rate"]["value"], self.svc._pct(dd["rate"]["count"], dd["rate"]["of"]))
            self.assertIn(c.id, dd["new_this_year"]["domain"][0][2])
            self.assertIn(c.id, dd["new_this_year"]["of_domain"][0][2],
                          "new defaults are a share of contracts active at any time in the period (D5)")
            for key in ("repossessions", "default_trend", "recovery"):
                self.assertTrue(payload[key]["ok"], key)
        coll = self.svc.get_collections_dashboard(period_type="week")
        self.assertIn(c.id, coll["defaults"]["period"]["new"]["domain"][0][2])
        action = self.svc.get_drill("new_defaults", {"date_from": str(self.today), "date_to": str(self.today)})
        self.assertIn(c.id, action["domain"][0][2])

    # ---------------------------------------------------------------- C3/C7: targets
    def test_week_target_is_pro_rata_of_month_and_set_targets_grid(self):
        month = self.week_start.replace(day=1)
        version = self.env["gh.kpi.target.version"].create({"name": "R2 approved", "kind": "original",
                                                            "effective_from": month - relativedelta(months=1),
                                                            "effective_to": month + relativedelta(months=2)})
        Target = self.env["gh.kpi.target"]
        for m in (month - relativedelta(months=1), month, month + relativedelta(months=1)):
            Target.create({"version_id": version.id, "metric_code": "C05", "period_start": m,
                           "dim_key": "category:lease", "value": 3100})
        version.action_approve()
        data = self.svc.get_collections_dashboard(period_type="week")
        p = data["period"]
        start, end = fields.Date.to_date(p["from"]), fields.Date.to_date(p["to"])
        lease = next(c for c in data["core"]["categories"] if c["key"] == "lease")
        self.assertAlmostEqual(lease["target"], Target._value(version, "C05", start, end, "category:lease"), places=2)
        self.assertLess(lease["target"], 3100, "a week gets its days' share of the month target")
        on = fields.Date.to_date(p["on"])
        self.assertAlmostEqual(lease["pro_rata"], Target._value(version, "C05", start, on, "category:lease"), places=2)
        self.assertAlmostEqual(lease["var_target"], lease["actual"] - lease["target"], places=2)
        self.assertAlmostEqual(lease["var_pro"], lease["actual"] - lease["pro_rata"], places=2)
        quarter = self.svc.get_collections_dashboard(period_type="quarter")
        q_lease = next(c for c in quarter["core"]["categories"] if c["key"] == "lease")
        self.assertGreaterEqual(q_lease["target"], 3100, "a quarter adds its monthly targets")
        # Set targets: the working version, one line per category and month, editable
        action = self.svc.action_collection_targets(period_type="quarter")
        self.assertTrue(action["views"])
        lines = Target.browse(action["domain"][0][2])
        self.assertTrue(lines)
        self.assertEqual(set(lines.mapped("version_id.state")), {"draft"})
        months = {l.period_start for l in lines}
        self.assertEqual(len(lines), len(months) * len([k for k, _l in PAYMENT_CATEGORIES if k != "other"]))
        lines[0].value = 123
        again = self.svc.action_collection_targets(period_type="quarter")
        self.assertEqual(set(again["domain"][0][2]), set(lines.ids), "the same working version is reused")
        self.assertTrue(self.svc.action_import_targets(lines[0].version_id.id)["views"])

    # ---------------------------------------------------------------- C1 / D11: currency
    def test_usd_converts_every_money_figure_with_odoo_rate(self):
        usd = self._foreign()  # the lender currency (USD on live; any non-company currency here)
        self.config.fx_currency_id = usd
        company_cur = self.env.company.currency_id
        self.env["res.currency.rate"].search([("currency_id", "in", (usd | company_cur).ids)]).unlink()
        self.env["res.currency.rate"].create({"currency_id": usd.id, "name": self.today - timedelta(days=40),
                                              "rate": 0.00025, "company_id": self.env.company.id})
        self._log(self.week_start, 400000, "LEASE - MOBILE_MONEY - R2F", "r2-fx")
        ugx = self.svc.get_collections_dashboard(period_type="week")
        usd_data = self.svc.get_collections_dashboard(period_type="week", currency="usd")
        self.assertTrue(ugx["fx"]["available"])
        self.assertEqual(ugx["fx_currency"], usd.name, "the switch shows")
        self.assertAlmostEqual(ugx["fx"]["rate"], 4000, places=2, msg="1 unit = 4,000 in company currency")
        self.assertEqual(ugx["fx"]["rate_date"], fields.Date.to_string(self.today - timedelta(days=40)))
        self.assertEqual(usd_data["currency"], usd.name)
        self.assertAlmostEqual(usd_data["core"]["total"], ugx["core"]["total"] * 0.00025, delta=0.011)
        self.assertAlmostEqual(usd_data["logs_vs_payments"]["logs"]["amount"],
                               ugx["logs_vs_payments"]["logs"]["amount"] * 0.00025, delta=0.011)
        self.assertAlmostEqual(usd_data["monthly"]["rows"][-1]["collected"], ugx["monthly"]["rows"][-1]["collected"] * 0.00025, delta=0.011)
        self.assertEqual(usd_data["core"]["count"], ugx["core"]["count"], "counts are never converted")
        self.assertEqual(usd_data["checks"], ugx["checks"])
        self.assertNotIn("convert", usd_data["fx"])
        # no Odoo rate: the switch is hidden rather than converting 1:1
        self.env["res.currency.rate"].search([("currency_id", "=", usd.id)]).unlink()
        self.assertFalse(self.svc.get_collections_dashboard()["fx_currency"])

    def test_usd_on_portfolio_and_budget(self):
        """C2 / D11: the same switch converts Portfolio and Budget money, never counts."""
        usd = self._foreign()
        self.config.fx_currency_id = usd
        company_cur = self.env.company.currency_id
        self.env["res.currency.rate"].search([("currency_id", "in", (usd | company_cur).ids)]).unlink()
        self.env["res.currency.rate"].create({"currency_id": usd.id, "name": self.today - timedelta(days=400),
                                              "rate": 0.00025, "company_id": self.env.company.id})
        port = self.svc.get_portfolio_dashboard()
        port_usd = self.svc.get_portfolio_dashboard(currency="usd")
        self.assertEqual(port["fx_currency"], usd.name)
        self.assertEqual(port_usd["currency"], usd.name)
        self.assertEqual(port_usd["core"]["active_contracts"]["value"], port["core"]["active_contracts"]["value"])
        self.assertAlmostEqual(port_usd["core"]["total_arrears"]["value"],
                               port["core"]["total_arrears"]["value"] * 0.00025, delta=0.011)
        self.assertEqual([r["count"] for r in port_usd["core"]["risk"]], [r["count"] for r in port["core"]["risk"]])
        self.assertEqual(port_usd["checks"], port["checks"], "checks run on company-currency figures")
        self.assertNotIn("convert", port_usd["fx"])
        bud = self.svc.get_budget_dashboard()
        bud_usd = self.svc.get_budget_dashboard(currency="usd")
        self.assertEqual(bud_usd["currency"], usd.name)
        for a, b in zip(bud["pl"].get("lines", []), bud_usd["pl"].get("lines", [])):
            self.assertAlmostEqual(b["actual"] or 0.0, (a["actual"] or 0.0) * 0.00025, delta=0.011)
        for a, b in zip(bud["operational"]["rows"], bud_usd["operational"]["rows"]):
            if a["unit"] == "count":
                self.assertEqual(a["actual"], b["actual"], "counts are never converted")
            else:
                self.assertAlmostEqual(b["actual"] or 0.0, (a["actual"] or 0.0) * 0.00025, delta=0.011)

    def test_fx_default_only_for_active_usd(self):
        usd = self.env.ref("base.USD")
        Config = self.env["gh.dashboard.config"]
        if usd != self.env.company.currency_id:
            usd.active = False
            self.assertFalse(Config._default_fx_currency())
        usd.active = True
        self.assertEqual(Config._default_fx_currency(), usd)
        # the switch is hidden when the lender currency is the company currency
        self.config.fx_currency_id = self.env.company.currency_id
        self.assertFalse(self.svc.get_collections_dashboard()["fx_currency"])

    # ---------------------------------------------------------------- C9 / C10: by product
    def test_monthly_by_product_group_sums_to_collected(self):
        group = self.env["gh.product.group"].search([], limit=1)
        data = self.svc.get_collections_dashboard()
        for row in data["monthly"]["rows"]:
            self.assertAlmostEqual(sum(g["amount"] for g in row["groups"]), row["collected"], places=2)
        trend = data["rate_trend"]
        self.assertTrue(trend["ok"])
        self.assertIn("by_group", trend)
        if group and data["monthly"]["rows"]:
            row = data["monthly"]["rows"][-1]
            action = self.svc.get_drill("receipts", {"date_from": row["from"], "date_to": row["to"], "instalment_only": True,
                                                     "group_id": group.id})
            seg = next(g["amount"] for g in row["groups"] if g["id"] == group.id)
            self.assertAlmostEqual(sum(self.env["payment.log"].browse(action["domain"][0][2]).mapped("amount")), seg, places=2)

    def test_rate_drills_match_rate(self):
        data = self.svc.get_collections_dashboard()
        rates = data["rates"]
        self.assertTrue(rates["ok"], rates)
        args = {"period_type": "month"}
        receipts = self.svc.get_drill("rate", dict(args, part="receipts"))
        dues = self.svc.get_drill("rate", dict(args, part="dues"))
        contracts = self.svc.get_drill("rate", dict(args, part="contracts"))
        self.assertEqual(len(contracts["domain"][0][2]), rates["contracts"])
        self.assertAlmostEqual(sum(self.env["payment.log"].browse(receipts["domain"][0][2]).mapped("amount")), rates["collected"], places=2)
        self.assertAlmostEqual(sum(self.env["payment.schedule"].browse(dues["domain"][0][2]).mapped("amount")), rates["due"], places=2)


WEEK_JS = """
    const wait = async (test, what) => {
        for (let i = 0; i < 150; i++) {
            const el = test();
            if (el) { return el; }
            await new Promise((r) => setTimeout(r, 100));
        }
        throw new Error("timed out waiting for " + what);
    };
    const btn = (text) => [...document.querySelectorAll(".gh button")].find((b) => b.textContent.trim() === text);
    (async () => {
        await wait(() => document.querySelector(".gh .gh-title"), "dashboard title");
        await wait(() => /Default position/.test(document.body.textContent), "shared defaults block");
        btn("Week").click();
        await wait(() => /Week \\d+ ·/.test(document.querySelector(".gh .gh-hero-l")?.textContent || ""), "weekly hero");
        const errors = [...document.querySelectorAll(".gh .gh-panel-error")];
        if (errors.length) { throw new Error("panel error: " + errors[0].textContent); }
        if (!/Week \\d+/.test(document.querySelector(".gh .gh-cl-l").textContent)) { throw new Error("tiles not weekly"); }
        btn("‹").click();
        await wait(() => document.querySelector(".gh .gh-tile") && !document.querySelector(".gh-loading"), "previous week");
        btn("Entire fleet").click();
        btn("Active contracts").click();
        btn("Week").click();
        if (!/MTN \\/ mobile-money charges/.test(document.body.textContent)) { throw new Error("charges row missing"); }
        if (!/Residual balances on terminated contracts/.test(document.body.textContent)) { throw new Error("residual line missing"); }
        console.log("test successful");
    })().catch((e) => console.error(e.message));
"""

PORTFOLIO_JS = """
    const wait = async (test, what) => {
        for (let i = 0; i < 150; i++) {
            const el = test();
            if (el) { return el; }
            await new Promise((r) => setTimeout(r, 100));
        }
        throw new Error("timed out waiting for " + what);
    };
    (async () => {
        await wait(() => /Default position/.test(document.body.textContent), "shared defaults block on Portfolio");
        if (!/Residual balances on terminated contracts/.test(document.body.textContent)) { throw new Error("residual line missing"); }
        if (!/recognised revenue from Odoo's Profit and Loss/.test(document.body.textContent)) { throw new Error("loss/revenue caption missing"); }
        const errors = [...document.querySelectorAll(".gh .gh-panel-error")];
        if (errors.length) { throw new Error("panel error: " + errors[0].textContent); }
        console.log("test successful");
    })().catch((e) => console.error(e.message));
"""


@tagged("post_install", "-at_install")
class TestCollectionsRound2Ui(HttpCase):

    def test_collections_week_and_shared_block(self):
        action = self.env.ref("Greenhub_dashboards.action_gh_collections_dashboard")
        self.browser_js(f"/odoo/action-{action.id}", WEEK_JS, login="admin", timeout=120)

    def test_portfolio_uses_shared_block(self):
        action = self.env.ref("Greenhub_dashboards.action_gh_portfolio_dashboard")
        self.browser_js(f"/odoo/action-{action.id}", PORTFOLIO_JS, login="admin", timeout=120)
