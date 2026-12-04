"""Portfolio Health & Credit Risk KPIs (spec 5.2, P01-P22)."""
from collections import Counter, defaultdict
from datetime import date, timedelta
from statistics import median

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models

from .gh_history import ACTIVE_STATES, PAR_ORDER, RISK_ORDER, month_ends, week_ends
from .gh_kpi_service import STARTED_STATES

RISK_LABELS = {
    "ahead": "Ahead", "ontrack": "On track", "norisk": "No risk", "low": "Low risk",
    "atrisk": "At risk", "high": "High risk", "critical": "Critical", "default": "Default",
}
PAR_LABELS = {"par0": "PAR0", "par7": "PAR7", "par14": "PAR14", "par21": "PAR21", "par28": "PAR28"}


class GhKpiServicePortfolio(models.AbstractModel):
    _inherit = "gh.kpi.service"

    # ------------------------------------------------------------ arrears history
    # Past arrears cannot be rebuilt exactly from Odoo: schedule states are today's, and some payments are entered
    # in Odoo without an app receipt (24 Nov 2026 check on live: receipts-based rebuild 3.74M vs 4.65M today).
    # So arrears-based history (trends, recovery, past "as of" weeks, forecast rates) uses ONLY snapshots that
    # were recorded at the time (weekly cron or manual), never the backfill.
    ARREARS_RELIABLE = [("source", "!=", "backfill")]

    def _arrears_ends(self, period_type, date_to=None):
        domain = [("period_type", "=", period_type), ("company_id", "=", self.env.company.id)] + self.ARREARS_RELIABLE
        if date_to:
            domain.append(("period_end", "<=", date_to))
        rows = self.env["gh.contract.snapshot"].sudo()._read_group(domain, ["period_end:day"], ["__count"])
        return sorted(d for d, _n in rows)

    # ------------------------------------------------------------ rows
    def _portfolio_rows(self, on, historic, product_group_id):
        if historic:
            fields_ = ["contract_id", "rider_id", "bike_id", "product_group_id", "state", "payment_state", "is_active",
                       "in_default", "arrears", "penalties", "credit", "instalment", "dpd", "risk_category",
                       "par_bucket", "due_in_period", "collected_in_period"]
            rows = self.env["gh.contract.snapshot"].sudo().search_read(
                [("period_type", "=", "week"), ("period_end", "=", on), ("company_id", "=", self.env.company.id)]
                + self.ARREARS_RELIABLE, fields_)
            for r in rows:
                for key in ("contract_id", "rider_id", "bike_id", "product_group_id"):
                    r[key] = r[key][0] if r[key] else False
        else:
            rows = self.env["gh.history.service"]._live_contract_rows(on, "week")
        if product_group_id:
            rows = [r for r in rows if r["product_group_id"] == product_group_id]
        return rows

    def _band_descriptions(self):
        config = self.env["gh.dashboard.config"]._get_config()
        lim = config._band_limits()
        unit = "×" if config.risk_band_basis == "instalments" else " UGX"
        fmt = (lambda v: f"{v:g}{unit}") if unit == "×" else (lambda v: f"{v:,.0f}{unit}")
        first = (lambda v: "0.0001×") if unit == "×" else (lambda v: "1 UGX")
        return {
            "ahead": _("Zero arrears, payment status Ahead"), "ontrack": _("Zero arrears"),
            "norisk": f"{first(0)} – {fmt(lim[1])}", "low": f"{fmt(lim[1])} – {fmt(lim[2])}",
            "atrisk": f"{fmt(lim[2])} – {fmt(lim[3])}", "high": f"{fmt(lim[3])} – {fmt(lim[4])}",
            "critical": _("> %s, not in default", fmt(lim[4])), "default": _("In default (see definition)"),
        }, {
            "par0": _("0 days"), "par7": _("1–%s", config.par_1), "par14": f"{config.par_1 + 1}–{config.par_2}",
            "par21": f"{config.par_2 + 1}–{config.par_3}", "par28": _("≥ %s", config.par_3 + 1),
        }

    def _portfolio_core(self, rows):
        active = [r for r in rows if r["is_active"]]
        n = len(active)
        ids = [r["contract_id"] for r in active]
        arrears = sum(r["arrears"] for r in active)
        fees = sum(r["penalties"] for r in active)
        credit_rows = [r for r in active if r["credit"] > 0]
        risk = Counter(r["risk_category"] for r in active)
        par = Counter(r["par_bucket"] for r in active)
        par_arrears = defaultdict(float)
        for r in active:
            par_arrears[r["par_bucket"]] += r["arrears"]
        risk_desc, par_desc = self._band_descriptions()
        by = lambda key, values: [r["contract_id"] for r in active if r[key] in values]
        late = self._ever_late_fee_ids(ids)
        perfect = [cid for cid in ids if cid not in late]
        running = sum(1 for r in active if r["state"] == "running")
        default_rows = [r for r in rows if r["in_default"]]
        return {
            "band_ugx": self._band_ugx(active),
            "active_contracts": {"value": n, "running": running, "paused": n - running, "domain": [("id", "in", ids)]},
            "total_arrears": {"value": arrears, "late_fees": fees,
                              "domain": [("id", "in", [r["contract_id"] for r in active if r["arrears"] > 0])]},
            "avg_arrears": {"value": arrears / n if n else None},
            "credit": {"value": sum(r["credit"] for r in credit_rows), "count": len(credit_rows),
                       "domain": [("id", "in", [r["contract_id"] for r in credit_rows])]},
            "perfect": {"value": len(perfect), "pct": self._pct(len(perfect), n), "domain": [("id", "in", perfect)]},
            "zero_arrears": {"value": sum(1 for r in active if r["arrears"] <= 0.005),
                             "domain": [("id", "in", [r["contract_id"] for r in active if r["arrears"] <= 0.005])]},
            "ahead_ontrack": {"value": risk["ahead"] + risk["ontrack"], "pct": self._pct(risk["ahead"] + risk["ontrack"], n),
                              "domain": [("id", "in", by("risk_category", ("ahead", "ontrack")))]},
            "behind": {"value": sum(risk[k] for k in ("norisk", "low", "atrisk", "high")),
                       "pct": self._pct(sum(risk[k] for k in ("norisk", "low", "atrisk", "high")), n),
                       "domain": [("id", "in", by("risk_category", ("norisk", "low", "atrisk", "high")))]},
            "in_default": {"value": risk["default"], "pct": self._pct(risk["default"], n),
                           "domain": [("id", "in", by("risk_category", ("default",)))]},
            "critical_default": {"value": risk["critical"] + risk["default"], "pct": self._pct(risk["critical"] + risk["default"], n),
                                 "domain": [("id", "in", by("risk_category", ("critical", "default")))]},
            "risk": [{"key": k, "label": RISK_LABELS[k], "rule": risk_desc[k], "count": risk.get(k, 0),
                      "pct": self._pct(risk.get(k, 0), n), "domain": [("id", "in", by("risk_category", (k,)))]}
                     for k in RISK_ORDER],
            "par": [{"key": k, "label": PAR_LABELS[k], "rule": par_desc[k], "count": par.get(k, 0),
                     "pct": self._pct(par.get(k, 0), n), "arrears": par_arrears.get(k, 0.0),
                     "domain": [("id", "in", by("par_bucket", (k,)))]} for k in PAR_ORDER],
            "default_ids": [r["contract_id"] for r in default_rows],
        }

    def _band_ugx(self, active):
        """When bands are instalment multiples, the same limits in money for each product's usual instalment."""
        config = self.env["gh.dashboard.config"]._get_config()
        if config.risk_band_basis != "instalments":
            return []
        lim = config._band_limits()
        out = []
        for group in self.env["gh.product.group"].sudo().search([]):
            inst = [r["instalment"] for r in active if r["product_group_id"] == group.id and r["instalment"]]
            ref = group.weekly_instalment_ref or (median(inst) if inst else 0.0)
            if not ref:
                continue
            out.append({"group": group.name, "slot": group.color_slot, "instalment": ref,
                        "from_setting": bool(group.weekly_instalment_ref), "contracts": len(inst),
                        "limits": [round(v * ref, -2) for v in lim]})
        return out

    def _ever_late_fee_ids(self, contract_ids):
        Schedule = self.env["payment.schedule"].sudo()
        late = set()
        for contract, _n in Schedule._read_group(
                [("contract_id", "in", contract_ids), "|", ("last_penalty_date", "!=", False),
                 ("penalties_invoice_id", "!=", False)], ["contract_id"], ["__count"]):
            late.add(contract.id)
        for c in self.env["rider.contract"].sudo().browse(contract_ids):
            if (c.total_penalties or 0) > 0 or (c.total_paid_late_payment or 0) > 0:
                late.add(c.id)
        return late

    # ------------------------------------------------------------ default block (shared with Collections)
    def _revenue(self, date_from, date_to):
        """Revenue as Odoo's P&L reports it (the Revenue line), for loss / revenue %."""
        lines, _r, _o = self._pl_read(date_from, date_to)
        return lines["REV"]["actual"] if "REV" in lines else None

    def _active_during_ids(self, date_from, date_to, product_group_id=None):
        """round2-collections (D5): contracts active at any time in [date_from, date_to]: started on or before the end,
        and still running/paused or ended (terminated / closed / expired) on or after the start."""
        contracts = self._contracts_of_group(product_group_id, [("state", "in", STARTED_STATES),
                                                                ("contract_start_date", "<=", date_to)])
        out = []
        for c in contracts:
            end = c.termination_date or c.contract_end_date
            if c.state in ACTIVE_STATES or (end and end >= date_from):
                out.append(c.id)
        return out

    def _default_block(self, on, rows, year, period=None, product_group_id=None):
        """Shared default block (Portfolio and Collections). rows=None: no status recorded for the period (D18).

        round2-collections (D4, D5): the rate is in-default ÷ active contracts at that date; new defaults are a
        share of the contracts active at any time in the window; balances left on terminated defaulted contracts
        that were never written off are their own line, never mixed into the rate."""
        config = self.env["gh.dashboard.config"]._get_config()
        history = self.env["gh.history.service"]
        year_start = date(year, 1, 1)
        through = min(on, date(year, 12, 31))
        loss_accounts = config.default_loss_account_ids
        losses_ytd = self._ledger_sum(loss_accounts, year_start, through)
        months_elapsed = (through - year_start).days / 30.4375 if through >= year_start else 0
        monthly = []
        for end in month_ends(year_start, through + timedelta(days=31)):
            start = end.replace(day=1)
            if start > through:
                break
            loss = self._ledger_sum(loss_accounts, start, min(end, through))
            revenue = self._revenue(start, min(end, through))
            monthly.append({"month": start.strftime("%b"), "loss": loss, "revenue": revenue,
                            "from": fields.Date.to_string(start), "to": fields.Date.to_string(min(end, through)),
                            "loss_pct": self._pct(loss, revenue) if loss is not None and revenue else None})
        weekly = []
        if loss_accounts and through >= year_start:
            per_day = self.env["account.move.line"].sudo()._read_group(
                [("account_id", "in", loss_accounts.ids), ("parent_state", "=", "posted"), ("date", ">=", year_start),
                 ("date", "<=", through), ("company_id", "=", self.env.company.id)], ["date:day"], ["balance:sum"])
            per_day = [(fields.Date.to_date(d), b or 0.0) for d, b in per_day]
            for end in week_ends(year_start, through + timedelta(days=6)):
                start = max(end - timedelta(days=6), year_start)
                if start > through:
                    break
                stop = min(end, through)
                weekly.append({"label": end.strftime("%d %b"), "end": fields.Date.to_string(end),
                               "from": fields.Date.to_string(start), "to": fields.Date.to_string(stop),
                               "loss": sum(b for d, b in per_day if start <= d <= stop)})

        def new_defaults(date_from, date_to):
            ids = set(self.env["default.tracking"].sudo().search(
                [("date", ">=", date_from), ("date", "<=", date_to)]).mapped("contract_id").ids)
            during = self._active_during_ids(date_from, date_to, product_group_id)
            if product_group_id:
                ids &= set(self._contracts_of_group(product_group_id, [("id", "in", list(ids))]).ids)
            return {"value": len(ids), "pct": self._pct(len(ids), len(during)), "of": len(during),
                    "from": fields.Date.to_string(date_from), "to": fields.Date.to_string(date_to),
                    "domain": [("id", "in", sorted(ids))], "of_domain": [("id", "in", during)]}

        out = {
            "year": year,
            "scope": config.default_scope,
            "scope_label": dict(config._fields["default_scope"].selection)[config.default_scope],
            "losses_ytd": losses_ytd,
            "avg_monthly_loss": losses_ytd / months_elapsed if losses_ytd is not None and months_elapsed else None,
            "ytd_from": fields.Date.to_string(year_start), "ytd_to": fields.Date.to_string(through),
            "months_elapsed": round(months_elapsed, 1),
            "monthly": monthly,
            "weekly": weekly[-26:], "weekly_total": sum(w["loss"] for w in weekly),
            "new_this_year": new_defaults(year_start, through),
            "loss_accounts_mapped": bool(loss_accounts), "loss_account_ids": loss_accounts.ids,
            "loss_accounts": ", ".join(loss_accounts.mapped("display_name")),
            "status_on": fields.Date.to_string(on), "status_no_data": False,
        }
        if period:
            p_from, p_on = period["_start"], period["_on"]
            out["period"] = {"label": period["label"], "from": fields.Date.to_string(p_from),
                             "to": fields.Date.to_string(p_on),
                             "loss": self._ledger_sum(loss_accounts, p_from, p_on),
                             "new": new_defaults(p_from, p_on)}
        if rows is None:
            out.update(status_no_data=self._no_data(period, _("default status"))["message"] if period else True,
                       rate={"value": None, "count": None, "of": None, "domain": False},
                       arrears_in_default=None, residual={"count": None, "amount": None, "domain": False})
            return out
        defaults = [r for r in rows if r["in_default"]]
        active_n = sum(1 for r in rows if r["is_active"])
        defaulted = history._defaulted_contract_ids(on)
        written_off = history._written_off_contract_ids()
        residual = [r for r in rows if r["state"] == "terminated" and not r["in_default"]
                    and r["contract_id"] in defaulted and r["contract_id"] not in written_off]
        out.update(
            rate={"value": self._pct(len(defaults), active_n), "count": len(defaults), "of": active_n,
                  "domain": [("id", "in", [r["contract_id"] for r in defaults])]},
            arrears_in_default=sum(r["arrears"] for r in defaults),
            residual={"count": len(residual), "amount": sum(r["arrears"] for r in residual),
                      "domain": [("id", "in", [r["contract_id"] for r in residual])]},
        )
        return out

    def _repossessions(self, year, product_group_id, on=None):
        Exit = self.env["gh.exit.type.rule"]
        Contract = self.env["rider.contract"].sudo()
        ended = Contract.search([("state", "in", ("closed", "terminated")), ("bike_id", "!=", False)])
        by_product, _m, _g = self.env["gh.product.group"]._group_maps()
        on = on or self._today()
        rows, waiting, days, refinanced, waiting_rows = [], [], [], [], []
        for c in ended:
            end_date = c.termination_date or c.contract_end_date
            if not end_date or end_date.year != year or Exit._exit_type(c) != "repossession_default":
                continue
            if product_group_id and not (by_product.get(c.product_product_id.id)
                                         and by_product[c.product_product_id.id].id == product_group_id):
                continue
            nxt = Contract.search([("bike_id", "=", c.bike_id.id), ("id", "!=", c.id),
                                   ("contract_start_date", ">=", end_date)], order="contract_start_date", limit=1)
            if nxt:
                days.append((nxt.contract_start_date - end_date).days)
                refinanced.append(nxt.id)
            else:
                waiting.append(c.bike_id.id)
                waiting_rows.append({"bike_id": c.bike_id.id, "bike": c.bike_id.display_name, "contract": c.display_name,
                                     "contract_id": c.id, "since": fields.Date.to_string(end_date),
                                     "days": (on - end_date).days})
            rows.append(c.id)
        waiting_rows.sort(key=lambda r: -r["days"])
        # Riders & Customers counts every available bike that was ever on a contract as "re-financing";
        # show how this year's default repossessions fit inside that number.
        fleet = self._fleet(on, product_group_id)
        refi = set(fleet["unassigned"]["refi_domain"][0][2])
        waiting_set = set(waiting)
        reconcile = {"riders_refinancing": len(refi), "waiting_available": len(waiting_set & refi),
                     "waiting_not_available": len(waiting_set - refi), "other_available": len(refi - waiting_set),
                     "other_domain": [("id", "in", sorted(refi - waiting_set))],
                     "not_available_domain": [("id", "in", sorted(waiting_set - refi))]}
        return {"repossessed": len(rows), "refinanced": len(days), "waiting": len(waiting),
                "waiting_rows": waiting_rows, "reconcile": reconcile,
                "avg_waiting_days": round(sum(r["days"] for r in waiting_rows) / len(waiting_rows), 1) if waiting_rows else None,
                "avg_days": round(sum(days) / len(days), 1) if days else None,
                "median_days": median(days) if days else None,
                "waiting_domain": [("id", "in", waiting)], "domain": [("id", "in", rows)],
                "refinanced_ids": refinanced, "refinanced_domain": [("id", "in", refinanced)],
                "exit_rules": bool(self.env["gh.exit.type.rule"].sudo().search_count([]))}

    def _default_trend(self, grain, date_from, on):
        events = self.env["default.tracking"].sudo().search([("date", ">=", date_from), ("date", "<=", on)])
        snaps = self.env["gh.kpi.snapshot"].sudo().search(
            [("metric_code", "=", "P13"), ("period_type", "=", grain), ("period_end", ">=", date_from),
             ("company_id", "=", self.env.company.id)], order="period_end")
        actives = {s.period_end: s.value_count for s in self.env["gh.kpi.snapshot"].sudo().search(
            [("metric_code", "=", "P01"), ("period_type", "=", grain), ("period_end", "in", snaps.mapped("period_end")),
             ("company_id", "=", self.env.company.id), ("dim_key", "in", [False, ""])])}
        out = []
        for snap in snaps:
            start = snap.period_start
            new = {e.contract_id.id for e in events if start <= e.date <= snap.period_end}
            active = actives.get(snap.period_end)
            # round2-collections (D5): new defaults as a share of contracts active at any time in the period
            during = len(self._active_during_ids(start, snap.period_end))
            out.append({"end": fields.Date.to_string(snap.period_end), "start": fields.Date.to_string(start),
                        "new": len(new), "outstanding": snap.value_count,
                        "active": active, "active_during": during, "new_pct": self._pct(len(new), during),
                        "outstanding_pct": self._pct(snap.value_count, active) if active else None})
        return out

    def _recovery(self, on, months=6):
        Snap = self.env["gh.contract.snapshot"].sudo()
        ends = self._arrears_ends("month", on)
        out = []
        for prev, end in zip(ends, ends[1:]):
            opening_rows = Snap.search([("period_type", "=", "month"), ("period_end", "=", prev), ("is_active", "=", True)]
                                       + self.ARREARS_RELIABLE)
            closing = sum(Snap.search([("period_type", "=", "month"), ("period_end", "=", end),
                                       ("is_active", "=", True)] + self.ARREARS_RELIABLE).mapped("arrears"))
            opening = sum(opening_rows.mapped("arrears"))
            with_arrears = {s.contract_id.id: s.arrears for s in opening_rows if s.arrears > 0}
            collected = self.env["gh.history.service"]._collected_by_contract(prev + timedelta(days=1), end, list(with_arrears))
            recovered = sum(min(collected.get(cid, 0.0), amount) for cid, amount in with_arrears.items())
            out.append({"month": end.strftime("%b %Y"), "opening": opening, "closing": closing,
                        "prev_end": fields.Date.to_string(prev), "end": fields.Date.to_string(end),
                        "recovered": recovered, "pct": self._pct(recovered, opening)})
        return out[-months:]

    def _portfolio_trends(self, grain, date_from, on, product_group_id):
        domain = [("period_type", "=", grain), ("period_end", ">=", date_from), ("period_end", "<=", on),
                  ("company_id", "=", self.env.company.id)] + self.ARREARS_RELIABLE
        if product_group_id:
            # per-group trends straight from contract snapshots
            snaps = self.env["gh.contract.snapshot"].sudo().search(domain + [("is_active", "=", True),
                                                                            ("product_group_id", "=", product_group_id)])
            per = defaultdict(list)
            for s in snaps:
                per[s.period_end].append(s)
            ends = sorted(per)
            return {"periods": [fields.Date.to_string(e) for e in ends],
                    "arrears": [sum(x.arrears for x in per[e]) for e in ends],
                    "avg_arrears": [sum(x.arrears for x in per[e]) / len(per[e]) for e in ends],
                    "risk": [{k: sum(1 for x in per[e] if x.risk_category == k) for k in RISK_ORDER} for e in ends]}
        snaps = self.env["gh.kpi.snapshot"].sudo().search(domain + [("metric_code", "in", ["P01", "P02", "P03", "P11"])])
        per = defaultdict(dict)
        risk = defaultdict(dict)
        for s in snaps:
            if s.metric_code == "P11":
                risk[s.period_end][s.dim_key.split(":", 1)[1]] = s.value_count
            else:
                per[s.period_end][s.metric_code] = s.value_float or s.value_count
        ends = sorted(per)
        return {"periods": [fields.Date.to_string(e) for e in ends],
                "arrears": [per[e].get("P02", 0.0) for e in ends],
                "avg_arrears": [per[e].get("P03", 0.0) for e in ends],
                "risk": [{k: risk[e].get(k, 0) for k in RISK_ORDER} for e in ends]}

    def _portfolio_checks(self, core, riders_total):
        n = core["active_contracts"]["value"]
        return [
            {"code": "P11", "ok": sum(r["count"] for r in core["risk"]) == n,
             "message": _("Risk categories sum to %(s)s of %(n)s active contracts", s=sum(r["count"] for r in core["risk"]), n=n)},
            {"code": "P12", "ok": sum(r["count"] for r in core["par"]) == n,
             "message": _("PAR buckets sum to %(s)s of %(n)s active contracts", s=sum(r["count"] for r in core["par"]), n=n)},
            {"code": "PAR0", "ok": next(r["count"] for r in core["par"] if r["key"] == "par0") == core["zero_arrears"]["value"],
             "message": _("PAR0 (%(p)s contracts with nothing overdue) equals contracts with zero arrears (%(z)s)",
                          p=next(r["count"] for r in core["par"] if r["key"] == "par0"), z=core["zero_arrears"]["value"])},
            {"code": "AO", "ok": core["ahead_ontrack"]["value"] == core["zero_arrears"]["value"],
             "message": _("Ahead + On track (%(a)s) equals contracts with zero arrears (%(z)s)",
                          a=core["ahead_ontrack"]["value"], z=core["zero_arrears"]["value"])},
            {"code": "P01", "ok": riders_total is None or n >= riders_total,
             "message": _("%(n)s contracts vs %(r)s active riders on Riders & Customers", n=n, r=riders_total)},
        ]

    @api.model
    def get_portfolio_dashboard(self, product_group_id=None, grain="week", as_of=False, year=None, range_key="26w",
                                period_type=False, ref_date=False, date_from=False, date_to=False, currency="company"):
        """Portfolio payload for the selected period (decision D18): status figures at the period end, read live
        while the period is running and from a recorded snapshot for a past period; a past period with nothing
        recorded says so instead of showing today's figures. `as_of` (old week picker) still works."""
        self._check_access("portfolio")
        if as_of and not period_type:
            period_type, ref_date = "week", as_of
        period = self._resolve_period(period_type, ref_date, date_from, date_to)
        recorded = self._arrears_ends("week")
        on, historic = period["_on"], period["historic"]
        snap_end = None
        if historic:
            inside = [d for d in recorded if period["_start"] <= d <= period["_end"]]
            snap_end = inside[-1] if inside else None
            on = snap_end or period["_end"]
        product_group_id = product_group_id or None
        year = int(year or period["_end"].year)
        no_status = historic and not snap_end
        rows = [] if no_status else self._portfolio_rows(on, historic, product_group_id)
        if no_status:
            core = self._no_data(period, _("arrears and risk are recorded weekly from %s",
                                         recorded[0].strftime("%d %b %Y")) if recorded else _("no arrears recorded yet"))
        else:
            core = self._panel(self._portfolio_core, rows)
        riders = len({r["rider_id"] for r in rows if r["is_active"] and r["rider_id"]})
        trend_from = self._range_start(range_key, grain, period["_on"]) if not historic else min(
            period["_start"], self._range_start(range_key, grain, period["_end"]))
        last_snapshot = self.env["gh.kpi.snapshot"].sudo().search(
            [("company_id", "=", self.env.company.id)], order="period_end desc", limit=1)
        fx = self._fx_info(currency, on)
        payload = {
            "as_of": fields.Date.to_string(on), "historic": historic, "period": self._period_payload(period),
            "status_date": fields.Date.to_string(on) if not no_status else False,
            "as_of_options": [fields.Date.to_string(d) for d in reversed(recorded)],
            "arrears_history_from": recorded[0].strftime("%d %b %Y") if recorded else False,
            "computed_at": fields.Datetime.to_string(fields.Datetime.now()), "company": self.env.company.name,
            "currency": fx["code"], "currency_key": currency if fx["available"] else "company",
            "fx_currency": fx["lender"] if fx["available"] else False, "fx": self._fx_payload(fx),
            "product_groups": self._group_payload(self.env["gh.product.group"].sudo().search([])),
            "years": list(range(self._today().year, self.env["gh.dashboard.config"]._get_config().history_start.year - 2, -1)),
            "year": year,
            "last_snapshot": fields.Date.to_string(last_snapshot.period_end) if last_snapshot else False,
            "band_basis": self.env["gh.dashboard.config"]._get_config().risk_band_basis,
            "core": core,
            "defaults": self._panel(self._default_block, on, rows, year) if not no_status else self._no_data(period),
            "repossessions": self._panel(self._repossessions, year, product_group_id, on),
            "default_trend": self._panel(lambda: {"rows": self._default_trend("month", date(year, 1, 1), on)}),
            "recovery": self._panel(lambda: {"rows": self._recovery(on)}),
            "trends": self._panel(self._portfolio_trends, grain, trend_from, period["_on"] if not historic else period["_end"],
                                  product_group_id),
            "checks": self._portfolio_checks(core, riders) if core.get("ok") else [],
            "is_manager": self.env.user.has_group("Greenhub_dashboards.group_gh_dashboard_manager"),
        }
        if fx["code"] != fx["company"]:
            self._portfolio_fx(payload, fx["convert"])
        return payload

    def _portfolio_fx(self, payload, convert):
        """Currency switch (D11): every money figure at Odoo's rate on the status date. Counts and % untouched; the
        risk-band limits stay in UGX because the bands are defined in UGX."""
        core = payload["core"]
        if core.get("ok"):
            for key in ("total_arrears", "avg_arrears", "credit"):
                core[key]["value"] = convert(core[key]["value"])
            core["total_arrears"]["late_fees"] = convert(core["total_arrears"]["late_fees"])
            for row in core["par"]:
                row["arrears"] = convert(row["arrears"])
        trends = payload["trends"]
        if trends.get("ok"):
            for key in ("arrears", "avg_arrears"):
                trends[key] = [convert(v) for v in trends.get(key, [])]
        for key in ("defaults", "recovery"):
            self._fx_apply(payload[key], convert)
