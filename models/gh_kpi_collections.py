"""Collections & Payments KPIs (spec 5.3, C01-C17). Cash received, never called revenue."""
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError

from .gh_history import ACTIVE_STATES, OPEN_SCHEDULE_STATES, RISK_ORDER, month_ends, week_ends
from .gh_mapping import INSTALMENT_CATEGORIES, PAYMENT_CATEGORIES


class GhKpiServiceCollections(models.AbstractModel):
    _inherit = "gh.kpi.service"

    def _period(self, period, date_from, date_to, on):
        if period == "last_month":
            start = (on.replace(day=1) - relativedelta(months=1))
            return start, on.replace(day=1) - timedelta(days=1)
        if period == "custom" and date_from and date_to:
            return fields.Date.to_date(date_from), min(fields.Date.to_date(date_to), on)
        return on.replace(day=1), on

    def _logs(self, date_from, date_to, product_group_id=None):
        logs = self.env["payment.log"].sudo().search([
            ("status", "=", "success"), ("payment_type", "!=", "outbound"),
            ("attempt_date", ">=", datetime.combine(date_from, time.min)),
            ("attempt_date", "<=", datetime.combine(date_to, time.max))])
        if product_group_id:
            by_product, _m, _g = self.env["gh.product.group"]._group_maps()
            logs = logs.filtered(lambda l: l.contract_id and by_product.get(l.contract_id.product_product_id.id)
                                 and by_product[l.contract_id.product_product_id.id].id == product_group_id)
        return logs

    def _by_category(self, logs):
        classify = self.env["gh.payment.category.rule"]._classifier()
        amounts, ids = defaultdict(float), defaultdict(list)
        for log in logs:
            cat = classify(log)
            amounts[cat] += log.amount
            ids[cat].append(log.id)
        return amounts, ids

    def _late_fee_settlements(self, logs):
        """Odoo reconciliations that settled penalty (late-fee) invoices with these receipts' payments.

        The app labels every instalment payment LEASE, so late fees cannot be told apart from the receipt.
        Odoo can: each receipt has an Odoo payment with the same payment reference, and the part of it
        reconciled with a penalty invoice is late fee. Amounts are gross (the rider's receivable is credited
        the full receipt; the MTN charge is booked separately), so they share the receipts' basis.
        Write-offs settling penalty invoices are not cash and are not included."""
        Partial = self.env["account.partial.reconcile"].sudo()
        refs = [r for r in logs.mapped("payment_reference") if r]
        if not refs:
            return Partial
        payments = self.env["account.payment"].sudo().search([("payment_reference", "in", refs)])
        penalty_moves = [m.id for m, _n in self.env["payment.schedule"].sudo()._read_group(
            [("penalties_invoice_id", "!=", False)], ["penalties_invoice_id"], ["__count"])]
        if not payments or not penalty_moves:
            return Partial
        return Partial.search([("credit_move_id", "in", payments.move_id.line_ids.ids),
                               ("debit_move_id.move_id", "in", penalty_moves)])

    def _contracts_of_group(self, product_group_id, domain):
        contracts = self.env["rider.contract"].sudo().search(domain)
        if product_group_id:
            by_product, _m, _g = self.env["gh.product.group"]._group_maps()
            contracts = contracts.filtered(lambda c: by_product.get(c.product_product_id.id)
                                           and by_product[c.product_product_id.id].id == product_group_id)
        return contracts

    def _due(self, date_from, date_to, contracts, lease_only=False):
        domain = [("due_date", ">=", date_from), ("due_date", "<=", date_to), ("state", "!=", "cancelled"),
                  ("contract_id", "in", contracts.ids)]
        if lease_only:
            domain.append(("contract_id.type", "=", "Lease_to_own"))
        lines = self.env["payment.schedule"].sudo().search(domain)
        return lines

    def _convert(self, amount, currency, on):
        company_currency = self.env.company.currency_id
        if amount is None or currency == company_currency:
            return amount
        return company_currency._convert(amount, currency, self.env.company, on)

    def _rates_for_month(self, month_end, product_group_id):
        """C08/C09 for one calendar month, from month snapshots when present, else live."""
        start = month_end.replace(day=1)
        snaps = self.env["gh.contract.snapshot"].sudo().search([
            ("period_type", "=", "month"), ("period_end", "=", month_end), ("is_active", "=", True),
            ("company_id", "=", self.env.company.id)] + ([("product_group_id", "=", product_group_id)] if product_group_id else []))
        if snaps:
            contract_ids = snaps.mapped("contract_id").ids
        else:
            contract_ids = self._contracts_of_group(product_group_id, [("state", "in", ACTIVE_STATES)]).ids
        history = self.env["gh.history.service"]
        collected = sum(history._collected_by_contract(start, month_end, contract_ids).values())
        due = sum(history._due_by_contract(start, month_end, contract_ids).values())
        fleet = self._fleet(month_end, product_group_id) if month_end >= self._today() - timedelta(days=31) else None
        standard = history._group_standard_instalment()
        available_due = 0.0
        available_count = 0
        if fleet:
            _p, by_model, _g = self.env["gh.product.group"]._group_maps()
            available = self.env["fleet.vehicle"].sudo().browse(fleet["unassigned"]["domain"][0][2])
            available_count = len(available)
            weeks = ((month_end - start).days + 1) / 7.0
            available_due = sum(standard.get(by_model[v.model_id.id].id, 0.0) for v in available
                                if by_model.get(v.model_id.id)) * weeks
        return {"month": month_end.strftime("%B %Y"), "collected": collected, "due": due,
                "from": fields.Date.to_string(start), "to": fields.Date.to_string(month_end),
                "active_rate": self._pct(collected, due),
                "fleet_rate": self._pct(collected, due + available_due), "available": available_count,
                "available_due": available_due}

    def _forecast(self, on, product_group_id):
        config = self.env["gh.dashboard.config"]._get_config()
        contracts = self._contracts_of_group(product_group_id, [("state", "in", ACTIVE_STATES)])
        rows = {r["contract_id"]: r for r in self.env["gh.history.service"]._live_contract_rows(on)}
        # expected rate per risk category: trailing weekly snapshots, collected / due
        snaps = self.env["gh.contract.snapshot"].sudo().search([
            ("period_type", "=", "week"), ("is_active", "=", True), ("company_id", "=", self.env.company.id),
            ("period_end", ">=", on - timedelta(weeks=config.rate_window_weeks)), ("period_end", "<=", on),
            ("source", "!=", "backfill")])  # risk categories need recorded arrears (see Portfolio ARREARS_RELIABLE)
        due_by, coll_by = defaultdict(float), defaultdict(float)
        for s in snaps:
            due_by[s.risk_category] += s.due_in_period
            coll_by[s.risk_category] += s.collected_in_period
        rates = {k: (coll_by[k] / due_by[k]) if due_by[k] else None for k in RISK_ORDER}
        weeks = []
        start = on + timedelta(days=1)
        lines = self.env["payment.schedule"].sudo().search([
            ("contract_id", "in", contracts.ids), ("state", "in", OPEN_SCHEDULE_STATES),
            ("due_date", ">=", start), ("due_date", "<", start + timedelta(weeks=config.forecast_weeks))])
        buckets = defaultdict(lambda: [0.0, 0.0])
        missing_rate = False
        for line in lines:
            week = (line.due_date - start).days // 7
            amount = line.balance if line.state == "partial" else line.amount
            buckets[week][0] += amount
            cat = rows.get(line.contract_id.id, {}).get("risk_category")
            rate = rates.get(cat)
            if rate is None:
                missing_rate = True
                rate = 1.0
            buckets[week][1] += amount * rate
        for i in range(config.forecast_weeks):
            ws = start + timedelta(weeks=i)
            weeks.append({"week": ws.strftime("%d %b"), "contractual": buckets[i][0], "risk_adjusted": buckets[i][1],
                          "from": fields.Date.to_string(ws), "to": fields.Date.to_string(ws + timedelta(days=6))})
        return {"weeks": weeks, "rates": {k: round(v * 100, 1) if v is not None else None for k, v in rates.items()},
                "window": config.rate_window_weeks, "rates_complete": not missing_rate,
                "schedule_horizon": max((l.due_date for l in lines), default=None) and
                fields.Date.to_string(max(l.due_date for l in lines))}

    def _monthly_vs_due(self, on, product_group_id, months=10):
        """C11: instalment receipts per month (split by product group, round2-collections C10) against dues."""
        out = []
        contracts = self._contracts_of_group(product_group_id, [])
        classify = self.env["gh.payment.category.rule"]._classifier()
        by_product, _m, groups = self.env["gh.product.group"]._group_maps()
        start_month = (on.replace(day=1) - relativedelta(months=months - 1))
        for end in month_ends(start_month, on + timedelta(days=31)):
            start = end.replace(day=1)
            if start > on:
                break
            stop = min(end, on)
            logs = self._logs(start, stop, product_group_id)
            per_group = defaultdict(float)
            for log in logs:
                if classify(log) in INSTALMENT_CATEGORIES:
                    g = log.contract_id and by_product.get(log.contract_id.product_product_id.id)
                    per_group[g.id if g else 0] += log.amount
            collected = sum(per_group.values())
            due = sum(self._due(start, end, contracts).mapped("amount"))
            out.append({"month": start.strftime("%b"), "collected": collected, "due": due, "pct": self._pct(collected, due),
                        "from": fields.Date.to_string(start), "to": fields.Date.to_string(stop),
                        "due_to": fields.Date.to_string(end),
                        "groups": [{"id": g.id, "amount": per_group.get(g.id, 0.0)} for g in groups]
                        + ([{"id": 0, "amount": per_group[0]}] if per_group.get(0) else [])})
        return out

    def _by_model(self, date_from, date_to):
        classify = self.env["gh.payment.category.rule"]._classifier()
        by_product, _m, groups = self.env["gh.product.group"]._group_maps()
        collected, due = defaultdict(float), defaultdict(float)
        for log in self._logs(date_from, date_to):
            if log.contract_id and classify(log) in INSTALMENT_CATEGORIES:
                g = by_product.get(log.contract_id.product_product_id.id)
                collected[g.id if g else 0] += log.amount
        for line in self._due(date_from, date_to, self.env["rider.contract"].sudo().search([])):
            g = by_product.get(line.contract_id.product_product_id.id)
            due[g.id if g else 0] += line.amount
        total = sum(collected.values())
        rows = [{"group_id": g.id, "label": g.name, "slot": g.color_slot, "collected": collected.get(g.id, 0.0),
                 "share": self._pct(collected.get(g.id, 0.0), total), "due": due.get(g.id, 0.0),
                 "performance": self._pct(collected.get(g.id, 0.0), due.get(g.id, 0.0))} for g in groups]
        if collected.get(0) or due.get(0):
            rows.append({"group_id": 0, "label": _("Not mapped"), "slot": False, "collected": collected.get(0, 0.0),
                         "share": self._pct(collected.get(0, 0.0), total), "due": due.get(0, 0.0),
                         "performance": self._pct(collected.get(0, 0.0), due.get(0, 0.0)), "warn": True})
        return {"rows": rows, "total": total, "total_due": sum(due.values()),
                "month": date_from.strftime("%B %Y"), "from": fields.Date.to_string(date_from),
                "to": fields.Date.to_string(date_to)}

    def _financing(self, period, instalment_cash):
        """C15/C16 from the general ledger (round2-collections, D14).

        Principal repaid = debits posted on the loan accounts picked in settings; interest/fees = debits on the
        lender interest accounts. The panel shows the selected period and the 12 months ending with it, per lender
        account, with the loan-currency amount for accounts kept in a foreign currency."""
        config = self.env["gh.dashboard.config"]._get_config()
        ds = fields.Date.to_string
        date_from, date_to = period["_start"], period["_on"]
        company_cur = self.env.company.currency_id
        months = []
        last = date_to.replace(day=1)
        for i in range(11, -1, -1):
            m_start = last - relativedelta(months=i)
            m_end = min(m_start + relativedelta(months=1, days=-1), date_to)
            months.append({"label": m_start.strftime("%b %Y"), "from": ds(m_start), "to": ds(m_end)})
        base = {"from": ds(date_from), "to": ds(date_to), "instalment_cash": instalment_cash,
                "loan_account_ids": config.loan_account_ids.ids,
                "interest_account_ids": config.loan_interest_account_ids.ids,
                "interest_set": bool(config.loan_interest_account_ids),
                "months": months, "months_from": months[0]["from"], "months_to": months[-1]["to"]}
        if not config.loan_account_ids:
            return dict(base, has_data=False)
        Line = self.env["account.move.line"].sudo()
        by_lender = []
        for account in config.loan_account_ids:
            foreign = account.currency_id if account.currency_id and account.currency_id != company_cur else False
            grouped = {}
            for month, debit, amount_cur in Line._read_group(
                    [("account_id", "=", account.id), ("parent_state", "=", "posted"), ("debit", ">", 0),
                     ("date", ">=", fields.Date.to_date(months[0]["from"])), ("date", "<=", date_to),
                     ("company_id", "=", self.env.company.id)], ["date:month"], ["debit:sum", "amount_currency:sum"]):
                grouped[fields.Date.to_date(month).replace(day=1)] = (debit or 0.0, amount_cur or 0.0)
            cells = []
            for m in months:
                debit, amount_cur = grouped.get(fields.Date.to_date(m["from"]), (0.0, 0.0))
                cells.append({"amount": debit, "in_currency": amount_cur if foreign else None})
            paid = self._ledger_sum(account, date_from, date_to, "debit") or 0.0
            by_lender.append({"lender": account.display_name, "account_id": account.id, "paid": paid,
                              "foreign_code": foreign.name if foreign else False, "cells": cells,
                              "total": sum(c["amount"] for c in cells),
                              "total_in_currency": sum(c["in_currency"] for c in cells) if foreign else None})
        principal = sum(l["paid"] for l in by_lender)
        interest = self._ledger_sum(config.loan_interest_account_ids, date_from, date_to, "debit") \
            if config.loan_interest_account_ids else None
        service = principal + (interest or 0.0)
        month_totals = [{"amount": sum(l["cells"][i]["amount"] for l in by_lender)} for i in range(len(months))]
        return dict(base, has_data=True, by_lender=by_lender, principal=principal, interest=interest,
                    month_totals=month_totals, total_12m=sum(m["amount"] for m in month_totals),
                    debt_service_paid=service, coverage=round(instalment_cash / service, 2) if service else None)

    def _odoo_payments(self, date_from, date_to):
        return self.env["account.payment"].sudo().search([
            ("payment_type", "=", "inbound"), ("partner_type", "=", "customer"),
            ("state", "not in", ("draft", "canceled", "rejected")), ("company_id", "=", self.env.company.id),
            ("date", ">=", date_from), ("date", "<=", date_to)])

    @staticmethod
    def _log_payment_key(log):
        return log.payment_reference or False

    def _match_logs_payments(self, logs, payments):
        """Pair GreenHub logs with Odoo payments: same payment_reference (how live links them: 1,918 of 1,918
        Oct-Nov logs), or the log's payment_id when the app fills it."""
        by_ref = {p.payment_reference: p for p in payments if p.payment_reference}
        pairs = {}
        for log in logs:
            pay = (log.payment_id if log.payment_id in payments else False) or by_ref.get(log.payment_reference)
            if pay:
                pairs[log.id] = pay.id
        return pairs

    def _payment_gross(self, payment):
        """round2-collections (D13): what the rider paid. The mobile-money charge is booked inside the Odoo payment
        (net to the bank, the charge to an expense), so the gross is the payment amount. Payments in another currency
        are taken at their company-currency value."""
        if payment.currency_id == self.env.company.currency_id:
            return payment.amount
        return abs(payment.amount_company_currency_signed)

    def _payment_charges(self, payments):
        """Charges booked in Odoo on these payments: gross minus the company-currency amount."""
        return payments.filtered(lambda p: p.currency_id == self.env.company.currency_id
                                 and abs(p.amount - abs(p.amount_company_currency_signed)) >= 0.005)

    def _logs_vs_payments(self, date_from, date_to):
        """GreenHub payment logs next to Odoo customer payments for the same dates, both GROSS (what riders paid).

        round2-collections (D13): Odoo payments carry the 1% mobile-money charge inside them; comparing gross
        amounts gives a zero difference on matched pairs, and the charge is its own explained line."""
        logs = self._logs(date_from, date_to)
        payments = self._odoo_payments(date_from, date_to)
        pairs = self._match_logs_payments(logs, payments)
        matched_logs = logs.filtered(lambda l: l.id in pairs)
        matched_pay = payments.browse(set(pairs.values()))
        amount = lambda ps: sum(self._payment_gross(p) for p in ps)
        logs_total = sum(logs.mapped("amount"))
        pay_total = amount(payments)
        charged = self._payment_charges(payments)
        charges = sum(p.amount - abs(p.amount_company_currency_signed) for p in charged)
        return {
            "from": fields.Date.to_string(date_from), "to": fields.Date.to_string(date_to),
            "logs": {"count": len(logs), "amount": logs_total, "domain": [("id", "in", logs.ids)]},
            "payments": {"count": len(payments), "amount": pay_total},
            "matched": {"logs": len(matched_logs), "logs_amount": sum(matched_logs.mapped("amount")),
                        "payments": len(matched_pay), "payments_amount": amount(matched_pay)},
            "logs_only": {"count": len(logs) - len(matched_logs), "amount": logs_total - sum(matched_logs.mapped("amount"))},
            "payments_only": {"count": len(payments) - len(matched_pay), "amount": pay_total - amount(matched_pay)},
            "difference": logs_total - pay_total,
            "matched_difference": sum(matched_logs.mapped("amount")) - amount(matched_pay),
            "charges": {"count": len(charged), "amount": charges,
                        "net": sum(abs(p.amount_company_currency_signed) for p in payments)},
            "match_key": "payment reference",
        }

    def _target_version(self, version_id=None):
        Version = self.env["gh.kpi.target.version"].sudo()
        if version_id:
            return Version.browse(version_id)
        today = self._today()
        return Version.search([("state", "=", "approved"), ("effective_from", "<=", today),
                               ("effective_to", ">=", today)], order="kind, approved_on desc", limit=1)

    def _target_version_for(self, date_from, date_to):
        """round2-collections: the approved version covering the selected period (else the one in force today)."""
        version = self.env["gh.kpi.target.version"].sudo().search(
            [("state", "=", "approved"), ("effective_from", "<=", date_to), ("effective_to", ">=", date_from)],
            order="kind, approved_on desc", limit=1)
        return version or self._target_version()

    # ------------------------------------------------------------ round2-collections: period, currency
    def _legacy_period(self, period, date_from, date_to):
        """Old Collections arguments (this_month / last_month / custom) as a shared period."""
        today = self._today()
        if period == "last_month":
            return "month", fields.Date.to_string(today.replace(day=1) - timedelta(days=1)), False, False
        if period == "custom" and date_from and date_to:
            return "custom", False, date_from, date_to
        return "month", False, False, False

    def _fx_info(self, currency_key, on):
        """Shared currency helper (Collections now; Portfolio/Budget can reuse it).

        currency_key: "company" or "usd" (= the lender currency in settings). Odoo's own rate at `on`
        (res.currency._convert). Returns {code, company, rate (company units per 1 unit), rate_date, available,
        convert}. `convert` is a callable and is never sent to the browser (see _fx_payload)."""
        company = self.env.company
        company_cur = company.currency_id
        fx = self.env["gh.dashboard.config"]._get_config().fx_currency_id
        info = {"code": company_cur.name, "company": company_cur.name, "rate": 1.0, "rate_date": False,
                "available": False, "lender": fx.name if fx else False, "convert": lambda v: v}
        if not fx or not fx.active or fx == company_cur:
            return info
        rate_rec = self.env["res.currency.rate"].sudo().search(
            [("currency_id", "=", fx.id), ("name", "<=", on), ("company_id", "in", [company.root_id.id, False])],
            order="name desc", limit=1)
        if not rate_rec:
            return info  # no Odoo rate: never convert 1:1
        one = company_cur._convert(1.0, fx, company, on, round=False)
        info.update(available=True, rate=(1.0 / one) if one else None, rate_date=fields.Date.to_string(rate_rec.name))
        if currency_key == "usd":
            info.update(code=fx.name, convert=lambda v: None if v is None else company_cur._convert(v, fx, company, on))
        return info

    @staticmethod
    def _fx_payload(info):
        return {k: v for k, v in info.items() if k != "convert"}

    # money keys converted by the currency toggle (counts, % and ids are never touched)
    MONEY_KEYS = frozenset({
        "total", "gross", "lease", "lease_gross", "late_in_lease", "late_fees", "deposits", "lease_due", "unmapped",
        "target_total", "target_pro_rata", "variance", "variance_pro", "actual", "target", "pro_rata", "var_target",
        "var_pro", "amount", "collected", "due", "available_due", "fleet_due", "total_due", "contractual",
        "risk_adjusted", "logs_amount", "payments_amount", "difference", "matched_difference", "net",
        "instalment_cash", "principal", "interest", "debt_service_paid", "paid", "total_12m",
        "arrears_in_default", "losses_ytd", "avg_monthly_loss", "loss", "revenue", "weekly_total", "opening",
        "closing", "recovered"})

    def _fx_apply(self, obj, convert, keys=None):
        keys = self.MONEY_KEYS if keys is None else keys
        if isinstance(obj, dict):
            for key, value in obj.items():
                if key in ("domain", "args", "of_domain", "drill"):
                    continue
                if key in keys and isinstance(value, (int, float)) and not isinstance(value, bool):
                    obj[key] = convert(value)
                elif isinstance(value, (dict, list)):
                    self._fx_apply(value, convert, keys)
        elif isinstance(obj, list):
            for item in obj:
                self._fx_apply(item, convert, keys)
        return obj

    def _rate_contract_ids(self, period, product_group_id):
        """Contracts in the period's collection rate: live active contracts while the period runs, else the
        contracts active in the latest snapshot recorded inside the period (None = nothing recorded)."""
        if period["running"]:
            return self._contracts_of_group(product_group_id, [("state", "in", ACTIVE_STATES)]).ids, None
        end = self._snapshot_end_in(period)
        if not end:
            return None, None
        snaps = self.env["gh.contract.snapshot"].sudo().search([
            ("period_end", "=", end), ("is_active", "=", True), ("company_id", "=", self.env.company.id)]
            + ([("product_group_id", "=", product_group_id)] if product_group_id else []))
        return sorted(set(snaps.mapped("contract_id").ids)), end

    def _rates_for_period(self, period, product_group_id):
        """C08/C09 for the selected period (round2-collections, C4/C5)."""
        start, on = period["_start"], period["_on"]
        contract_ids, snap_end = self._rate_contract_ids(period, product_group_id)
        if contract_ids is None:
            return None
        history = self.env["gh.history.service"]
        collected = sum(history._collected_by_contract(start, on, contract_ids).values())
        due = sum(history._due_by_contract(start, on, contract_ids).values())
        available_due, available_count, fleet_rate, fleet_source = 0.0, None, None, "live"
        if period["running"]:
            fleet = self._fleet(on, product_group_id)
            standard = history._group_standard_instalment()
            _p, by_model, _g = self.env["gh.product.group"]._group_maps()
            available = self.env["fleet.vehicle"].sudo().browse(fleet["unassigned"]["domain"][0][2])
            available_count = len(available)
            weeks = ((on - start).days + 1) / 7.0
            available_due = sum(standard.get(by_model[v.model_id.id].id, 0.0) for v in available
                                if by_model.get(v.model_id.id)) * weeks
            fleet_rate = self._pct(collected, due + available_due)
        elif not product_group_id:
            # vehicle lists are not snapshotted: past fleet rates come from the stored C09 values in the period
            grain = "week" if period["type"] == "week" else "month"
            snaps = self.env["gh.kpi.snapshot"].sudo().search([
                ("metric_code", "=", "C09"), ("period_type", "=", grain), ("company_id", "=", self.env.company.id),
                ("period_end", ">=", start), ("period_end", "<=", period["_end"])])
            f_due = sum(s.value_float for s in snaps if s.dim_key == "due")
            f_col = sum(s.value_float for s in snaps if s.dim_key == "collected")
            fleet_rate, fleet_source = (self._pct(f_col, f_due), "snapshots") if snaps else (None, "none")
        ds = fields.Date.to_string
        return {"month": period["label"], "label": period["label"], "collected": collected, "due": due,
                "from": ds(start), "to": ds(on), "snapshot_end": ds(snap_end) if snap_end else False,
                "contracts": len(contract_ids), "active_rate": self._pct(collected, due),
                "fleet_rate": fleet_rate, "fleet_source": fleet_source, "available": available_count,
                "available_due": available_due}

    def _rate_trend_by_group(self, grain, on):
        """C10 per product group: active-contract rate per group from the contract snapshots (round2, C9)."""
        since = on - (timedelta(weeks=26) if grain == "week" else relativedelta(months=12))
        rows = self.env["gh.contract.snapshot"].sudo()._read_group(
            [("period_type", "=", grain), ("period_end", ">=", since), ("period_end", "<=", on), ("is_active", "=", True),
             ("company_id", "=", self.env.company.id)],
            ["period_end:day", "product_group_id"], ["collected_in_period:sum", "due_in_period:sum"])
        per = defaultdict(dict)
        for end, group, collected, due in rows:
            per[group.id or 0][fields.Date.to_date(end)] = (collected or 0.0, due or 0.0)
        ends = sorted({e for g in per.values() for e in g})
        groups = []
        for g in self.env["gh.product.group"].sudo().search([]):
            if g.id in per:
                groups.append({"id": g.id, "name": g.name, "slot": g.color_slot,
                               "active": [self._pct(*per[g.id].get(e, (0.0, 0.0))) for e in ends]})
        if 0 in per:
            groups.append({"id": False, "name": _("Not mapped"), "slot": False,
                           "active": [self._pct(*per[0].get(e, (0.0, 0.0))) for e in ends]})
        return {"periods": [fields.Date.to_string(e) for e in ends], "groups": groups}

    @api.model
    def get_collections_dashboard(self, period="this_month", date_from=False, date_to=False, product_group_id=None,
                                  grain="week", currency="company", period_type=False, ref_date=False):
        """Collections & Payments. round2-collections (C4/C5, D18): one shared period drives every tile, table
        and chart except the trend charts (Week/Month toggle) and the forecast (always from today). The old
        arguments (this_month / last_month / custom) still work."""
        self._check_access("collections")
        if not period_type:
            period_type, ref_date, date_from, date_to = self._legacy_period(period, date_from, date_to)
        p = self._resolve_period(period_type, ref_date, date_from, date_to)
        start, full_end, on = p["_start"], p["_end"], p["_on"]
        today = self._today()
        product_group_id = product_group_id or None
        fx = self._fx_info(currency, on)
        ds = fields.Date.to_string

        def kpis():
            logs = self._logs(start, on, product_group_id)
            amounts, ids = self._by_category(logs)
            total = sum(amounts.values())
            # late fees settled inside instalment receipts (the app labels them LEASE / RENTAL), from Odoo's
            # reconciliations. round2-collections (D12): they leave their row and join the late-fee row.
            late_by_cat, late_drills = {}, {}
            for cat in INSTALMENT_CATEGORIES:
                cat_ids = set(ids.get(cat, []))
                late_by_cat[cat] = sum(self._late_fee_settlements(logs.filtered(lambda l: l.id in cat_ids)).mapped("amount"))
                late_drills[cat] = {"kind": "late_fees", "args": {
                    "date_from": ds(start), "date_to": ds(on), "product_group_id": product_group_id or False,
                    "categories": [cat], "label": _("Late fees settled inside %s receipts (Odoo reconciliations)", cat)}}
            late_inside = sum(late_by_cat.values())
            inside_drill = {"kind": "late_fees", "args": {
                "date_from": ds(start), "date_to": ds(on), "product_group_id": product_group_id or False,
                "categories": list(INSTALMENT_CATEGORIES), "label": _("Late fees settled inside instalment receipts")}}
            lease_gross = amounts.get("lease", 0.0)
            lease_net = lease_gross - late_by_cat.get("lease", 0.0)
            contracts = self._contracts_of_group(product_group_id, [])
            due_lines = self._due(start, on, contracts, lease_only=True)
            due_lease = sum(due_lines.mapped("amount"))
            paid_lines = due_lines.filtered(lambda l: l.state == "paid")
            version = self._target_version_for(start, full_end)
            Target = self.env["gh.kpi.target"]
            cats = []
            for key, label in PAYMENT_CATEGORIES:
                # full-period target = monthly targets spread by day over the period (a week gets 7/31 of its
                # month; a quarter or year adds its months); pro-rata = the same up to today
                target = Target._value(version, "C05", start, full_end, f"category:{key}") if version else None
                pro_rata = Target._value(version, "C05", start, on, f"category:{key}") if version else None
                if pro_rata is None and target is not None:
                    pro_rata = 0.0
                gross = amounts.get(key, 0.0)
                actual = gross - late_by_cat.get(key, 0.0) if key in INSTALMENT_CATEGORIES else gross
                if key == "late_fee":
                    actual = gross + late_inside
                if not actual and target is None and key == "other":
                    continue
                row = {"key": key, "label": label, "actual": actual, "gross": gross if key in INSTALMENT_CATEGORIES else None,
                       "target": target, "pro_rata": pro_rata,
                       "achieved": self._pct(actual, target) if target else None,
                       "var_target": actual - target if target is not None else None,
                       "var_target_pct": self._pct(actual - target, abs(target)) if target else None,
                       "var_pro": actual - pro_rata if pro_rata is not None else None,
                       "var_pro_pct": self._pct(actual - pro_rata, abs(pro_rata)) if pro_rata else None,
                       "domain": [("id", "in", ids.get(key, []))], "of_which": None}
                if key in INSTALMENT_CATEGORIES and late_by_cat.get(key):
                    row["of_which"] = {"label": _("late fees inside these receipts, moved to Late fees"),
                                       "amount": late_by_cat[key], "drill": late_drills[key], "minus": True}
                if key == "late_fee":
                    row["of_which"] = {"label": _("of which settled inside lease / rental receipts"),
                                       "amount": late_inside, "drill": inside_drill, "minus": False}
                cats.append(row)
            with_target = [c for c in cats if c["target"] is not None]
            total_target = sum(c["target"] for c in with_target) if with_target else None
            total_pro = sum(c["pro_rata"] or 0.0 for c in with_target) if with_target else None
            return {
                "period": {"from": ds(start), "to": ds(on), "elapsed": p["elapsed_days"], "days": p["days"],
                           "key": p["type"], "label": p["label"], "running": p["running"]},
                "total": total, "count": len(logs), "domain": [("id", "in", logs.ids)],
                "lease": lease_net, "lease_gross": lease_gross, "late_in_lease": late_by_cat.get("lease", 0.0),
                "lease_late_drill": late_drills["lease"] if "lease" in late_drills else None,
                "late_fees": amounts.get("late_fee", 0.0) + late_inside, "late_drill": inside_drill,
                "deposits": amounts.get("deposit", 0.0),
                "lease_due": due_lease, "due_domain": [("id", "in", due_lines.ids)],
                "progress": self._pct(lease_net, due_lease),
                "compliance": self._pct(len(paid_lines), len(due_lines)),
                "categories": cats, "unmapped": amounts.get("other", 0.0), "unmapped_count": len(ids.get("other", [])),
                "target_total": total_target, "target_pro_rata": total_pro,
                "vs_target": self._pct(total, total_target) if total_target else None,
                "variance": total - total_target if total_target is not None else None,
                "variance_pct": self._pct(total - total_target, abs(total_target)) if total_target else None,
                "variance_pro": total - total_pro if total_pro is not None else None,
                "variance_pro_pct": self._pct(total - total_pro, abs(total_pro)) if total_pro else None,
                "version": version.name if version else False, "version_id": version.id if version else False,
            }

        core = self._panel(kpis)
        rates = self._rates_for_period(p, product_group_id)
        rates = self._panel(lambda: rates) if rates is not None else self._no_data(p, _("active contracts"))
        # status rows for the defaults block: live while the period runs, else the snapshot recorded in it
        if p["running"]:
            status_on, rows = today, self.env["gh.history.service"]._live_contract_rows(today)
            if product_group_id:
                rows = [r for r in rows if r["product_group_id"] == product_group_id]
        else:
            recorded = [d for d in self._arrears_ends("week", full_end) if d >= start]
            snap_end = recorded[-1] if recorded else None
            status_on = snap_end or on
            rows = self._portfolio_rows(snap_end, True, product_group_id) if snap_end else None
        instalment_cash = sum(self.env["gh.history.service"]._collected_by_contract(start, on).values())
        payload = {
            "as_of": ds(on), "computed_at": fields.Datetime.to_string(fields.Datetime.now()),
            "period": self._period_payload(p),
            "company": self.env.company.name, "currency": fx["code"], "currency_key": currency if fx["available"] else "company",
            "fx_currency": fx["lender"] if fx["available"] else False, "fx": self._fx_payload(fx),
            "product_groups": self._group_payload(self.env["gh.product.group"].sudo().search([])),
            "is_manager": self.env.user.has_group("Greenhub_dashboards.group_gh_dashboard_manager"),
            "core": core,
            "rates": rates,
            "rate_trend": self._panel(lambda: dict(self._rate_trend(grain, on), **{"by_group": self._rate_trend_by_group(grain, on)})),
            "monthly": self._panel(lambda: {"rows": self._monthly_vs_due(on, product_group_id)}),
            "by_model": self._panel(self._by_model, start, on),
            "forecast": self._panel(self._forecast, today, product_group_id),
            "logs_vs_payments": self._panel(self._logs_vs_payments, start, on),
            "financing": self._panel(self._financing, p, instalment_cash),
            "defaults": self._panel(self._default_block, status_on, rows, on.year, p, product_group_id),
            "repossessions": self._panel(self._repossessions, on.year, product_group_id, on),
            "default_trend": self._panel(lambda: {"rows": self._default_trend("month", date(on.year, 1, 1), on)}),
            "recovery": self._panel(lambda: {"rows": self._recovery(on)}),
        }
        payload["checks"] = self._collections_checks(core)
        if fx["code"] != fx["company"]:
            for key in ("core", "rates", "monthly", "by_model", "forecast", "logs_vs_payments", "financing",
                        "defaults", "recovery"):
                self._fx_apply(payload[key], fx["convert"])
        return payload

    def _rate_trend(self, grain, on):
        snaps = self.env["gh.kpi.snapshot"].sudo().search([
            ("metric_code", "in", ["C08", "C09"]), ("period_type", "=", grain), ("company_id", "=", self.env.company.id),
            ("period_end", ">=", on - (timedelta(weeks=26) if grain == "week" else relativedelta(months=12)))],
            order="period_end")
        per = defaultdict(dict)
        for s in snaps:
            per[s.period_end][f"{s.metric_code}:{s.dim_key}"] = s.value_float
        ends = sorted(per)
        return {"periods": [fields.Date.to_string(e) for e in ends],
                "active": [self._pct(per[e].get("C08:collected", 0), per[e].get("C08:due", 0)) for e in ends],
                "fleet": [self._pct(per[e].get("C09:collected", 0), per[e].get("C09:due", 0)) for e in ends]}

    def _collections_checks(self, core):
        if not core.get("ok"):
            return []
        cat_sum = sum(c["actual"] or 0 for c in core["categories"])
        return [
            {"code": "C04", "ok": abs(cat_sum - (core["total"] or 0)) < 1 and not core["unmapped_count"],
             "message": _("Categories sum to the %(n)s successful receipts; %(u)s receipts matched no category rule",
                          n=core["count"], u=core["unmapped_count"])},
        ]

    # ------------------------------------------------------------ round2-collections: Set targets (C3/C7)
    @api.model
    def action_collection_targets(self, period_type="month", ref_date=False, date_from=False, date_to=False):
        """Editable grid of the C05 collection targets (one line per category and month of the selected period)
        in the working (draft) version, created when there is none. Dashboard Managers only. Approving the
        version (its form) makes the targets count on the dashboard."""
        self._check_access()
        if not self.env.user.has_group("Greenhub_dashboards.group_gh_dashboard_manager"):
            raise AccessError(_("Only a Dashboard Manager can set targets."))
        p = self._resolve_period(period_type, ref_date, date_from, date_to)
        start, end = p["_start"], p["_end"]
        Version = self.env["gh.kpi.target.version"]
        version = Version.search([("state", "=", "draft"), ("effective_from", "<=", start), ("effective_to", ">=", end),
                                  ("company_id", "=", self.env.company.id)], order="id desc", limit=1)
        if not version:
            year_start = start.replace(month=1, day=1)
            version = Version.create({
                "name": _("Collection targets %s (working)", start.year), "kind": "original",
                "effective_from": min(year_start, start), "effective_to": max(year_start.replace(month=12, day=31), end)})
        Target = self.env["gh.kpi.target"]
        months, m = [], start.replace(day=1)
        while m <= end:
            months.append(m)
            m += relativedelta(months=1)
        existing = {(t.period_start, t.dim_key) for t in Target.search([
            ("version_id", "=", version.id), ("metric_code", "=", "C05"), ("period_type", "=", "month"),
            ("period_start", "in", months)])}
        Target.create([{"version_id": version.id, "metric_code": "C05", "period_type": "month", "period_start": month,
                        "dim_key": f"category:{key}", "value": 0.0}
                       for month in months for key, _l in PAYMENT_CATEGORIES
                       if key != "other" and (month, f"category:{key}") not in existing])
        lines = Target.search([("version_id", "=", version.id), ("metric_code", "=", "C05"),
                               ("period_start", "in", months), ("dim_key", "=like", "category:%")])
        view = self.env.ref("Greenhub_dashboards.view_gh_kpi_target_edit_list", raise_if_not_found=False)
        return {"type": "ir.actions.act_window", "res_model": "gh.kpi.target",
                "name": _("Set collection targets · %(p)s · %(v)s", p=p["label"], v=version.name),
                "views": [[view.id if view else False, "list"]], "domain": [("id", "in", lines.ids)],
                "target": "current", "context": {"create": False, "delete": False, "group_by": ["period_start:month"],
                            "default_version_id": version.id}}

    @api.model
    def action_target_version(self, version_id):
        """Open a target version (approve it there). Managers only."""
        self._check_access()
        return {"type": "ir.actions.act_window", "res_model": "gh.kpi.target.version", "res_id": int(version_id),
                "views": [[False, "form"]], "target": "current"}

    @api.model
    def action_import_targets(self, version_id=False):
        """The existing Excel import, opened on the working version."""
        self._check_access()
        action = self.env["ir.actions.actions"]._for_xml_id("Greenhub_dashboards.action_gh_target_import_wizard")
        action["context"] = {"default_version_id": version_id} if version_id else {}
        action["views"] = [[False, "form"]]
        return action
