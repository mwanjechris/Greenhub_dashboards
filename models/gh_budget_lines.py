"""Budget lines: actual against budget for every budget line (client feedback 1 Dec 2026, decision D16).

A budget line is one Odoo account in an Odoo report budget (Accounting > Reporting > Profit and Loss >
Budget), the same object finance already uses (APRIL/MAY BUDGET on live). Budgets are uploaded from Excel
with one column per month; actuals are Odoo's posted journal items. The dashboard writes nothing except the
budget the user uploads through the wizard.

Odoo stores budget amounts with the ledger sign (debit positive): income budgets are negative, like income
balances. Figures are shown the way the P&L shows them: income and costs both positive.
"""
import base64
import io
import re
from collections import defaultdict
from datetime import date, datetime

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

PL_TYPES = ("income", "income_other", "expense", "expense_depreciation", "expense_direct_cost")
INCOME_TYPES = ("income", "income_other")
MONTH_NAMES = {m.lower(): i for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], start=1)}


class GhKpiServiceBudgetLines(models.AbstractModel):
    _inherit = "gh.kpi.service"

    def _ledger_by_account(self, account_ids, date_from, date_to):
        if not account_ids:
            return {}
        rows = self.env["account.move.line"].sudo()._read_group(
            [("account_id", "in", list(account_ids)), ("parent_state", "=", "posted"),
             ("company_id", "=", self.env.company.id), ("date", ">=", date_from), ("date", "<=", date_to)],
            ["account_id"], ["balance:sum"])
        return {account.id: total or 0.0 for account, total in rows}

    def _budget_by_account(self, budget, date_from, date_to):
        if not budget:
            return {}
        rows = self.env["account.report.budget.item"].sudo()._read_group(
            [("budget_id", "=", budget.id), ("date", ">=", date_from.replace(day=1)), ("date", "<=", date_to)],
            ["account_id"], ["amount:sum"])
        return {account.id: total or 0.0 for account, total in rows}

    def _budget_lines(self, budget, start, end):
        """One row per account that is budgeted in the year or has P&L postings in the period."""
        ds = fields.Date.to_string
        year_start, year_end = date(end.year, 1, 1), date(end.year, 12, 31)
        b_period = self._budget_by_account(budget, start, end)
        b_ytd = self._budget_by_account(budget, year_start, end)
        b_year = self._budget_by_account(budget, year_start, year_end)
        Account = self.env["account.account"].sudo()
        pl_accounts = Account.search([("account_type", "in", PL_TYPES),
                                      ("company_ids", "in", self.env.company.id)])
        a_period = self._ledger_by_account(pl_accounts.ids, start, end)
        a_ytd = self._ledger_by_account(pl_accounts.ids, year_start, end)
        budgeted = set(b_year) | set(b_ytd) | set(b_period)
        ids = budgeted | {a for a, v in a_period.items() if v} | {a for a, v in a_ytd.items() if v}
        type_labels = dict(Account._fields["account_type"]._description_selection(self.env))
        rows = []
        for account in Account.browse(sorted(ids)):
            income = account.account_type in INCOME_TYPES
            sign = -1.0 if income else 1.0
            direction = "up" if income else "down"
            has_budget = account.id in budgeted
            vals = {
                "budget": sign * b_period.get(account.id, 0.0) if has_budget else None,
                "actual": sign * a_period.get(account.id, 0.0),
                "ytd_budget": sign * b_ytd.get(account.id, 0.0) if has_budget else None,
                "ytd_actual": sign * a_ytd.get(account.id, 0.0),
                "year_budget": sign * b_year.get(account.id, 0.0) if has_budget else None,
            }
            rows.append(dict(
                vals, account_id=account.id, code=account.code, name=account.name,
                category=type_labels.get(account.account_type, account.account_type), income=income,
                budgeted=account.id in budgeted, direction=direction,
                variance=self._variance(vals["actual"], vals["budget"], direction),
                ytd_variance=self._variance(vals["ytd_actual"], vals["ytd_budget"], direction),
                actual_domain=[("account_id", "=", account.id), ("parent_state", "=", "posted"),
                               ("company_id", "=", self.env.company.id), ("date", ">=", ds(start)), ("date", "<=", ds(end))],
                ytd_domain=[("account_id", "=", account.id), ("parent_state", "=", "posted"),
                            ("company_id", "=", self.env.company.id), ("date", ">=", ds(year_start)), ("date", "<=", ds(end))],
                budget_domain=[("budget_id", "=", budget.id if budget else 0), ("account_id", "=", account.id),
                               ("date", ">=", ds(start.replace(day=1))), ("date", "<=", ds(end))],
            ))
        income_first = {True: 0, False: 1}
        rows.sort(key=lambda r: (income_first[r["income"]], r["category"], r["code"] or ""))
        totals = {}
        for key, income in (("income", True), ("costs", False)):
            part = [r for r in rows if r["income"] == income]
            tot = {f: sum(r[f] or 0.0 for r in part) for f in ("budget", "actual", "ytd_budget", "ytd_actual", "year_budget")}
            direction = "up" if income else "down"
            tot.update(count=len(part), variance=self._variance(tot["actual"], tot["budget"], direction),
                       ytd_variance=self._variance(tot["ytd_actual"], tot["ytd_budget"], direction))
            totals[key] = tot
        return {"rows": rows, "totals": totals, "budget": budget.name if budget else False,
                "budget_id": budget.id if budget else False,
                "from": ds(start), "to": ds(end), "year": end.year,
                "budgeted_count": sum(1 for r in rows if r["budgeted"]),
                "unbudgeted_count": sum(1 for r in rows if not r["budgeted"])}


class GhBudgetImportWizard(models.TransientModel):
    """Upload an approved budget from Excel: one row per budget line (account), one column per month."""
    _name = "gh.budget.import.wizard"
    _description = "Upload a budget from Excel"

    year = fields.Integer(required=True, default=lambda self: fields.Date.context_today(self).year)
    mode = fields.Selection([("new", "Create a new budget"), ("replace", "Replace that year's lines in a budget")],
                            default="new", required=True)
    name = fields.Char("Budget name", help="Name of the new Odoo budget, e.g. 2027 Approved budget.")
    budget_id = fields.Many2one("account.report.budget", string="Budget",
                                domain=lambda self: [("company_id", "=", self.env.company.id)])
    file = fields.Binary(attachment=False)
    filename = fields.Char()
    report = fields.Text(readonly=True)
    template = fields.Binary(readonly=True, attachment=False)
    template_name = fields.Char(default="greenhub_budget_template.xlsx")

    def _reopen(self):
        return {"type": "ir.actions.act_window", "res_model": self._name, "res_id": self.id,
                "view_mode": "form", "views": [[False, "form"]], "target": "new"}

    @staticmethod
    def _month_of(header, year):
        """Column header -> month number: 2026-01, Jan, January, Jan-26, a date cell."""
        if isinstance(header, (date, datetime)):
            return header.month if header.year == year else None
        text = str(header or "").strip().lower()
        m = re.fullmatch(r"(\d{4})-(\d{1,2})", text)
        if m:
            return int(m.group(2)) if int(m.group(1)) == year else None
        m = re.match(r"([a-z]{3})", text)
        if m and m.group(1) in MONTH_NAMES:
            return MONTH_NAMES[m.group(1)]
        return None

    def _parse(self, content):
        import openpyxl
        try:
            wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        except Exception as exc:  # noqa: BLE001 - shown to the user
            raise UserError(_("The file is not an Excel .xlsx file (%s).", exc)) from exc
        rows = [r for r in wb.worksheets[0].iter_rows(values_only=True)]
        if not rows:
            raise UserError(_("The file is empty."))
        header = list(rows[0])
        if str(header[0] or "").strip().lower() not in ("account code", "account", "code"):
            raise UserError(_("Cell A1 must be \"Account code\". Download the template to see the layout."))
        month_cols = {i: self._month_of(h, self.year) for i, h in enumerate(header) if i >= 1}
        month_cols = {i: m for i, m in month_cols.items() if m}
        if not month_cols:
            raise UserError(_("No month columns for %s found in row 1 (use 2026-01 … 2026-12 or Jan … Dec).", self.year))
        if len(set(month_cols.values())) != len(month_cols):
            raise UserError(_("A month appears twice in row 1."))
        Account = self.env["account.account"].sudo()
        accounts = {a.code: a for a in Account.search([("company_ids", "in", self.env.company.id)])}
        errors, warnings, lines, seen = [], [], [], {}
        for n, row in enumerate(rows[1:], start=2):
            row = list(row) + [None] * (len(header) - len(row))
            code = str(row[0] if row[0] is not None else "").strip()
            if code.endswith(".0"):
                code = code[:-2]
            if not code and not any(row[i] for i in month_cols):
                continue
            account = accounts.get(code)
            if not account:
                errors.append(_("Row %(n)s: account code '%(c)s' is not in the chart of accounts", n=n, c=code))
                continue
            if account.account_type not in PL_TYPES:
                warnings.append(_("Row %(n)s: %(c)s %(a)s is not a profit-and-loss account", n=n, c=code, a=account.name))
            if code in seen:
                errors.append(_("Row %(n)s: account %(c)s already on row %(r)s", n=n, c=code, r=seen[code]))
                continue
            seen[code] = n
            sign = -1.0 if account.account_type in INCOME_TYPES else 1.0
            for i, month in month_cols.items():
                value = row[i]
                if value in (None, ""):
                    continue
                try:
                    amount = float(str(value).replace(",", "")) if not isinstance(value, (int, float)) else float(value)
                except ValueError:
                    errors.append(_("Row %(n)s, %(m)s: '%(v)s' is not a number", n=n, m=header[i], v=value))
                    continue
                if amount:
                    # entered as shown on the P&L (income positive); stored with the ledger sign like Odoo does
                    lines.append({"account_id": account.id, "date": date(self.year, month, 1), "amount": sign * amount})
        missing = sorted(set(range(1, 13)) - set(month_cols.values()))
        if missing:
            warnings.append(_("No column for month(s) %s: those months get no budget.", ", ".join(str(m) for m in missing)))
        return lines, errors, warnings

    def action_import(self):
        self.ensure_one()
        if not self.env.user.has_group("Greenhub_dashboards.group_gh_dashboard_manager"):
            raise UserError(_("Only a Dashboard Manager can upload budgets."))
        if not self.file:
            raise UserError(_("Choose the Excel file first."))
        lines, errors, warnings = self._parse(base64.b64decode(self.file))
        if errors:
            self.report = _("Nothing was saved. Fix these rows and upload again:\n") + "\n".join(errors)
            return self._reopen()
        Budget = self.env["account.report.budget"].sudo()
        if self.mode == "new":
            if not self.name:
                raise UserError(_("Give the new budget a name."))
            budget = Budget.create({"name": self.name, "company_id": self.env.company.id})
        else:
            budget = self.budget_id
            if not budget:
                raise UserError(_("Pick the budget to replace."))
            budget.item_ids.filtered(lambda i: i.date.year == self.year).unlink()
        budget.write({"item_ids": [(0, 0, line) for line in lines]})
        self.budget_id = budget
        accounts = len({l["account_id"] for l in lines})
        self.report = _("Saved %(n)s budget lines (%(i)s month amounts) in \"%(b)s\" for %(y)s.",
                        n=accounts, i=len(lines), b=budget.name, y=self.year) + \
            ("\n" + _("Warnings:\n") + "\n".join(warnings) if warnings else "")
        return self._reopen()

    def action_template(self):
        """Excel template: every P&L account, with this year's amounts from the chosen budget if one is set."""
        import openpyxl
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "budget"
        months = [f"{self.year}-{m:02d}" for m in range(1, 13)]
        ws.append(["Account code", "Account name", "Category"] + months + ["Total"])
        Account = self.env["account.account"].sudo()
        type_labels = dict(Account._fields["account_type"]._description_selection(self.env))
        existing = defaultdict(lambda: [0.0] * 12)
        if self.budget_id:
            for item in self.budget_id.item_ids.filtered(lambda i: i.date.year == self.year):
                sign = -1.0 if item.account_id.account_type in INCOME_TYPES else 1.0
                existing[item.account_id.id][item.date.month - 1] += sign * item.amount
        for account in Account.search([("account_type", "in", PL_TYPES), ("company_ids", "in", self.env.company.id)],
                                      order="code"):
            amounts = existing.get(account.id, [None] * 12)
            row_n = ws.max_row + 1
            ws.append([account.code, account.name, type_labels.get(account.account_type)] + list(amounts)
                      + [f"=SUM(D{row_n}:O{row_n})"])
        notes = wb.create_sheet("how to fill")
        for line in (
            ["One row per budget line (an Odoo account). Delete rows you do not budget."],
            ["Enter amounts as they appear on the Profit and Loss: income and costs both as positive numbers."],
            ["Columns D to O are the months of the year chosen in the upload window. Column B, C and Total are ignored."],
            ["Upload: Green Hub Dashboards > Budget & Performance > Upload budget."],
        ):
            notes.append(line)
        buf = io.BytesIO()
        wb.save(buf)
        self.template = base64.b64encode(buf.getvalue())
        return self._reopen()
