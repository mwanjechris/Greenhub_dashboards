"""Contract list download (round2-riders, D5).

One row per active (Running / Paused) contract, built from the same rows the Portfolio tiles are summed from
(gh.history.service._live_contract_rows and _ever_late_fee_ids), so the file's totals equal the dashboard.
"""
import base64
import io

import xlsxwriter

from odoo import _, api, fields, models
from odoo.exceptions import AccessError

from .gh_kpi_portfolio import PAR_LABELS, RISK_LABELS


class GhKpiServiceExport(models.AbstractModel):
    _inherit = "gh.kpi.service"

    def _contract_list_rows(self, product_group_id=False):
        today = self._today()
        rows = [r for r in self.env["gh.history.service"]._live_contract_rows(today, "week") if r["is_active"]]
        if product_group_id:
            rows = [r for r in rows if r["product_group_id"] == product_group_id]
        return today, rows, self._ever_late_fee_ids([r["contract_id"] for r in rows])

    @api.model
    def get_contract_list_xlsx(self, product_group_id=False):
        """Base64 xlsx of the active contracts: {filename, content, mimetype, rows, totals}.
        Offered on Riders and Portfolio, so either of those dashboards' groups may download it."""
        self._check_access()
        if not any(self.env.user.has_group(self.DASHBOARD_GROUPS[k][0]) for k in ("riders", "portfolio")):
            raise AccessError(_("The contract list needs access to the Riders or the Portfolio dashboard."))
        today, rows, late = self._contract_list_rows(product_group_id or False)
        Contract = self.env["rider.contract"].sudo()
        state_labels = dict(Contract._fields["state"]._description_selection(self.env))
        pay_labels = dict(Contract._fields["payment_state"]._description_selection(self.env))
        groups = {g.id: g.name for g in self.env["gh.product.group"].sudo().with_context(active_test=False).search([])}
        contracts = {c.id: c for c in Contract.browse([r["contract_id"] for r in rows])}

        headers = [_("Contract"), _("Rider"), _("Product group"), _("Product"), _("State"), _("Payment status"),
                   _("Arrears"), _("Late fees outstanding"), _("Rider credit"), _("Days past due"),
                   _("Risk category"), _("PAR bucket"), _("Ever charged a late fee")]
        buf = io.BytesIO()
        book = xlsxwriter.Workbook(buf, {"in_memory": True})
        sheet = book.add_worksheet(_("Active contracts")[:31])
        bold = book.add_format({"bold": True})
        money = book.add_format({"num_format": "#,##0"})
        money_bold = book.add_format({"num_format": "#,##0", "bold": True})
        sheet.write_row(0, 0, headers, bold)
        totals = {"contracts": 0, "arrears": 0.0, "late_fees": 0.0, "credit": 0.0, "ever_late_fee": 0}
        rows.sort(key=lambda r: (contracts[r["contract_id"]].display_name or ""))
        for i, r in enumerate(rows, start=1):
            c = contracts[r["contract_id"]]
            ever = r["contract_id"] in late
            sheet.write(i, 0, c.display_name or "")
            sheet.write(i, 1, c.rider_id.display_name or "")
            sheet.write(i, 2, groups.get(r["product_group_id"], _("Not in a product group")))
            sheet.write(i, 3, c.product_product_id.display_name or "")
            sheet.write(i, 4, state_labels.get(r["state"], r["state"] or ""))
            sheet.write(i, 5, pay_labels.get(r["payment_state"], r["payment_state"] or ""))
            sheet.write_number(i, 6, r["arrears"], money)
            sheet.write_number(i, 7, r["penalties"], money)
            sheet.write_number(i, 8, r["credit"], money)
            sheet.write_number(i, 9, r["dpd"])
            sheet.write(i, 10, RISK_LABELS.get(r["risk_category"], r["risk_category"] or ""))
            sheet.write(i, 11, PAR_LABELS.get(r["par_bucket"], r["par_bucket"] or ""))
            sheet.write(i, 12, _("Yes") if ever else _("No"))
            totals["contracts"] += 1
            totals["arrears"] += r["arrears"]
            totals["late_fees"] += r["penalties"]
            totals["credit"] += r["credit"]
            totals["ever_late_fee"] += int(ever)
        last = len(rows) + 1
        sheet.write(last, 0, _("Total (%s contracts)", totals["contracts"]), bold)
        sheet.write_number(last, 6, totals["arrears"], money_bold)
        sheet.write_number(last, 7, totals["late_fees"], money_bold)
        sheet.write_number(last, 8, totals["credit"], money_bold)
        sheet.write_number(last, 12, totals["ever_late_fee"], money_bold)
        sheet.freeze_panes(1, 0)
        sheet.set_column(0, 3, 22)
        sheet.set_column(4, 12, 14)
        book.close()
        group = groups.get(product_group_id) if product_group_id else None
        name = "greenhub_contracts_%s%s.xlsx" % (fields.Date.to_string(today), ("_" + group.replace(" ", "_")) if group else "")
        return {"filename": name, "content": base64.b64encode(buf.getvalue()).decode(),
                "mimetype": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "rows": totals["contracts"], "totals": totals}
