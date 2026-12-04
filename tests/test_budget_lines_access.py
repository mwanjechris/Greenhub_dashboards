"""Round 2 (4 Dec 2026): budget lines with Excel upload (decision D16) and access per dashboard (D17)."""
import base64
import io
from datetime import date, timedelta

from odoo import fields
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestBudgetLines(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.svc = cls.env["gh.kpi.service"]
        today = fields.Date.context_today(cls.svc)
        cls.month_end = today.replace(day=1) - timedelta(days=1)
        cls.month = cls.month_end.replace(day=1)
        cls.year = cls.month_end.year
        Account = cls.env["account.account"]
        mk = lambda code, name, kind: Account.create({"code": code, "name": name, "account_type": kind})
        cls.income = mk("GHB4001", "GH budget test income", "income")
        cls.salary = mk("GHB5001", "GH budget test salaries", "expense")
        cls.rent = mk("GHB5002", "GH budget test rent", "expense")
        cls.cash = mk("GHB1001", "GH budget test clearing", "asset_current")
        cls.journal = cls.env["account.journal"].search([("type", "=", "general"), ("company_id", "=", cls.env.company.id)], limit=1)
        move = cls.env["account.move"].create({
            "move_type": "entry", "journal_id": cls.journal.id, "date": cls.month.replace(day=10),
            "line_ids": [(0, 0, {"account_id": a.id, "debit": max(v, 0), "credit": max(-v, 0), "name": "t"})
                         for a, v in ((cls.income, -1000.0), (cls.salary, 600.0), (cls.rent, 50.0), (cls.cash, 350.0))]})
        move.action_post()

    def _xlsx(self, rows):
        import openpyxl
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["Account code", "Account name"] + [f"{self.year}-{m:02d}" for m in range(1, 13)])
        for r in rows:
            ws.append(r)
        buf = io.BytesIO()
        wb.save(buf)
        return base64.b64encode(buf.getvalue())

    def _upload(self, rows, **kw):
        wiz = self.env["gh.budget.import.wizard"].create(dict(
            {"year": self.year, "mode": "new", "name": "GH test budget", "file": self._xlsx(rows)}, **kw))
        wiz.action_import()
        return wiz

    def test_upload_and_lines(self):
        months = [0.0] * 12
        inc, sal = list(months), list(months)
        inc[self.month.month - 1] = 1200.0
        sal[self.month.month - 1] = 500.0
        wiz = self._upload([["GHB4001", "income"] + inc, ["GHB5001", "salaries"] + sal])
        self.assertTrue(wiz.budget_id, wiz.report)
        budget = wiz.budget_id
        # stored with the ledger sign, like Odoo's own budget cells
        item = budget.item_ids.filtered(lambda i: i.account_id == self.income)
        self.assertEqual(item.amount, -1200.0)
        out = self.svc._budget_lines(budget, self.month, self.month_end)
        by = {r["code"]: r for r in out["rows"]}
        self.assertEqual(by["GHB4001"]["budget"], 1200.0)
        self.assertEqual(by["GHB4001"]["actual"], 1000.0, "income shown positive")
        self.assertFalse(by["GHB4001"]["variance"]["favourable"], "income below budget is unfavourable")
        self.assertEqual(by["GHB5001"]["actual"], 600.0)
        self.assertEqual(by["GHB5001"]["variance"]["abs"], 100.0)
        self.assertFalse(by["GHB5001"]["variance"]["favourable"], "costs above budget are unfavourable")
        self.assertEqual(by["GHB5001"]["year_budget"], 500.0)
        self.assertFalse(by["GHB5002"]["budgeted"], "rent has postings but no budget")
        self.assertIsNone(by["GHB5002"]["budget"])
        # the actual drill domain gives the same total as the figure
        lines = self.env["account.move.line"].search(by["GHB5001"]["actual_domain"])
        self.assertEqual(sum(lines.mapped("balance")), 600.0)
        # the dashboard shows the table for the picked budget
        data = self.svc.get_budget_dashboard(budget_id=budget.id, period="month", through=fields.Date.to_string(self.month))
        self.assertTrue(data["budget_lines"]["ok"], data["budget_lines"])
        self.assertEqual(data["budget_lines"]["budgeted_count"], 2)

    def test_upload_refuses_bad_files(self):
        wiz = self._upload([["NOPE99", "x"] + [1] * 12, ["GHB5001", "a"] + [1] * 12, ["GHB5001", "dup"] + [1] * 12,
                            ["GHB5002", "b", "abc"] + [1] * 11])
        self.assertFalse(wiz.budget_id)
        self.assertIn("NOPE99", wiz.report)
        self.assertIn("already on row", wiz.report)
        self.assertIn("not a number", wiz.report)
        self.assertFalse(self.env["account.report.budget"].search([("name", "=", "GH test budget")]))

    def test_replace_year(self):
        wiz = self._upload([["GHB5001", "a"] + [100.0] * 12])
        budget = wiz.budget_id
        self._upload([["GHB5002", "b"] + [7.0] * 12], mode="replace", budget_id=budget.id, name=False)
        self.assertEqual(set(budget.item_ids.mapped("account_id.code")), {"GHB5002"})
        self.assertEqual(sum(budget.item_ids.mapped("amount")), 84.0)

    def test_template(self):
        import openpyxl
        wiz = self.env["gh.budget.import.wizard"].create({"year": self.year, "mode": "new", "name": "x"})
        wiz.action_template()
        ws = openpyxl.load_workbook(io.BytesIO(base64.b64decode(wiz.template))).worksheets[0]
        codes = [r[0] for r in ws.iter_rows(min_row=2, values_only=True)]
        self.assertIn("GHB5001", codes)
        self.assertNotIn("GHB1001", codes, "balance-sheet accounts are not budget lines")


@tagged("post_install", "-at_install")
class TestDashboardAccess(TransactionCase):

    def test_access_per_dashboard(self):
        user = self.env["res.users"].create({
            "name": "GH collections only", "login": "gh_coll_only@example.com",
            "group_ids": [(6, 0, [self.env.ref("Greenhub_dashboards.group_gh_dash_collections").id])]})
        svc = self.env["gh.kpi.service"].with_user(user)
        self.assertTrue(user.has_group("Greenhub_dashboards.group_gh_dashboard_user"), "dashboard group implies the base")
        with self.assertRaises(AccessError):
            svc.get_portfolio_dashboard()
        with self.assertRaises(AccessError):
            svc.get_budget_dashboard()
        svc._check_access("collections")  # no error
        with self.assertRaises(AccessError, msg="contract list belongs to Riders / Portfolio"):
            svc.get_contract_list_xlsx()
        self.assertFalse(hasattr(type(self.env["gh.history.service"]), "comparison_csv"),
                         "no public, unchecked RPC entry point on the history service")
        manager = self.env.ref("Greenhub_dashboards.group_gh_dashboard_manager")
        for key in ("riders", "portfolio", "collections", "budget"):
            self.assertIn(self.env.ref(f"Greenhub_dashboards.group_gh_dash_{key}"), manager.all_implied_ids)
        menu = self.env.ref("Greenhub_dashboards.menu_gh_portfolio")
        self.assertEqual(menu.group_ids, self.env.ref("Greenhub_dashboards.group_gh_dash_portfolio"))
