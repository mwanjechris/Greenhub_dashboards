"""Every Green Hub KPI is defined once, here.

Rules this file keeps (see the rebuild brief, sections 0 and 5):
- all maths runs on the server; the browser only renders the JSON;
- one definition per KPI, reused by every dashboard that shows it;
- no matching on names or tags for business logic: products, vehicle
  models and vehicle categories come from the mapping models;
- every figure carries the domain that opens its records.
"""
import logging
from collections import Counter, defaultdict
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError

_logger = logging.getLogger(__name__)

ACTIVE_STATES = ("running", "pause")
# A vehicle "has had a contract" once a contract on it actually started.
STARTED_STATES = ("running", "pause", "expired", "closed", "terminated")
UNMAPPED = "unmapped"
NO_MODEL = "nomodel"


class GhKpiService(models.AbstractModel):
    _name = "gh.kpi.service"
    _description = "Green Hub KPI service"

    # ------------------------------------------------------------------ helpers
    DASHBOARD_GROUPS = {
        "riders": ("Greenhub_dashboards.group_gh_dash_riders", "Riders & Customers"),
        "portfolio": ("Greenhub_dashboards.group_gh_dash_portfolio", "Portfolio & Credit Risk"),
        "collections": ("Greenhub_dashboards.group_gh_dash_collections", "Collections & Payments"),
        "budget": ("Greenhub_dashboards.group_gh_dash_budget", "Budget & Performance"),
    }

    def _check_access(self, dashboard=None):
        """Dashboard User opens the app (guide, drills); each dashboard also needs its own group (decision D17)."""
        if not self.env.user.has_group("Greenhub_dashboards.group_gh_dashboard_user"):
            raise AccessError(_("You need the Green Hub Dashboard User group to open this dashboard."))
        if dashboard and not self.env.user.has_group(self.DASHBOARD_GROUPS[dashboard][0]):
            raise AccessError(_("You do not have access to the %s dashboard. Ask a Dashboard Manager to tick it on "
                                "your user.", self.DASHBOARD_GROUPS[dashboard][1]))

    def _today(self):
        return fields.Date.context_today(self)

    def _panel(self, func, *args):
        """Run one panel; a failure is reported on that panel only."""
        try:
            with self.env.cr.savepoint():
                return dict(func(*args), ok=True)
        except Exception as exc:  # noqa: BLE001 - surfaced to the user, never swallowed silently
            _logger.exception("Green Hub dashboard panel %s failed", func.__name__)
            return {"ok": False, "error": str(exc)}

    @staticmethod
    def _pct(part, whole):
        return round(100.0 * part / whole, 1) if whole else None

    @staticmethod
    def _age_at(dob, on):
        if not dob:
            return None
        return relativedelta(on, dob).years

    def _active_contracts(self, product_group_id=None):
        contracts = self.env["rider.contract"].sudo().search([("state", "in", ACTIVE_STATES)])
        if product_group_id:
            by_product, _by_model, _groups = self.env["gh.product.group"]._group_maps()
            contracts = contracts.filtered(
                lambda c: by_product.get(c.product_product_id.id)
                and by_product[c.product_product_id.id].id == product_group_id
            )
        return contracts

    def _rider_contract_map(self, contracts):
        """One contract per rider: the most recently started active contract."""
        best = {}
        for contract in contracts:
            if not contract.rider_id:
                continue
            current = best.get(contract.rider_id.id)
            key = (contract.contract_start_date or fields.Date.to_date("1900-01-01"), contract.id)
            if not current or key > current[0]:
                best[contract.rider_id.id] = (key, contract)
        return {rid: c for rid, (_k, c) in best.items()}

    def _group_payload(self, groups):
        return [{"id": g.id, "name": g.name, "slot": g.color_slot} for g in groups]

    # ---------------------------------------------------------- vehicle category
    def _vehicle_categories(self, vehicles, state_override=None, on_contract_override=None):
        """Map vehicle id -> category using the ordered rules (first match wins).

        The overrides let the history service categorise vehicles at a past date.
        """
        rules = self.env["gh.vehicle.category.rule"].sudo().search([])
        loaner_ids, contract_ids = set(), set()
        if on_contract_override is not None:
            contract_ids = set(on_contract_override)
        elif any(rule.on_active_contract for rule in rules):
            contract_ids = set(self.env["rider.contract"].sudo().search(
                [("state", "in", ACTIVE_STATES), ("bike_id", "!=", False)]).mapped("bike_id").ids)
        if any(rule.ongoing_loaner for rule in rules):
            loaner_ids = set(self.env["loaner.bike.tracking"].sudo().search(
                [("status", "=", "ongoing")]).mapped("loaner_bike").ids)
        result = {}
        for vehicle in vehicles:
            category = "other"
            vstate = state_override.get(vehicle.id) if state_override is not None else vehicle.state
            for rule in rules:
                states = rule._state_list()
                if states and vstate not in states:
                    continue
                if rule.tag_ids and not (rule.tag_ids & vehicle.tag_ids):
                    continue
                if rule.on_active_contract and vehicle.id not in contract_ids:
                    continue
                if rule.ongoing_loaner and vehicle.id not in loaner_ids:
                    continue
                category = rule.category
                break
            result[vehicle.id] = category
        return result

    def _ever_contracted_vehicle_ids(self):
        rows = self.env["rider.contract"].sudo()._read_group(
            [("state", "in", STARTED_STATES), ("bike_id", "!=", False)], ["bike_id"], ["__count"])
        return {bike.id for bike, _count in rows}

    # ------------------------------------------------------------------ R panels
    def _riders_core(self, on, product_group_id):
        """R01-R05 and R08."""
        config = self.env["gh.dashboard.config"]._get_config()
        contracts = self._active_contracts(product_group_id)
        per_rider = self._rider_contract_map(contracts)
        riders = self.env["rider"].sudo().browse(list(per_rider))
        total = len(riders)
        running = len(set(contracts.filtered(lambda c: c.state == "running").mapped("rider_id").ids))
        paused = total - running

        women = riders.filtered(lambda r: r.gender == "female")
        men = riders.filtered(lambda r: r.gender == "male")
        limit = config.youth_age_limit
        ages = {r.id: self._age_at(r.date_of_birth, on) for r in riders}
        youth = riders.filtered(lambda r: ages[r.id] is not None and ages[r.id] < limit)

        buckets = [
            ("m_u", _("Men under %s", limit), lambda r: r.gender == "male" and ages[r.id] is not None and ages[r.id] < limit),
            ("f_u", _("Women under %s", limit), lambda r: r.gender == "female" and ages[r.id] is not None and ages[r.id] < limit),
            ("m_o", _("Men %s+", limit), lambda r: r.gender == "male" and ages[r.id] is not None and ages[r.id] >= limit),
            ("f_o", _("Women %s+", limit), lambda r: r.gender == "female" and ages[r.id] is not None and ages[r.id] >= limit),
        ]
        rows, used = [], riders.browse()
        for key, label, test in buckets:
            members = riders.filtered(test)
            used |= members
            rows.append({"key": key, "label": label, "count": len(members), "pct": self._pct(len(members), total),
                         "domain": [("id", "in", members.ids)]})
        unknown = riders - used
        rows.append({"key": "unknown", "label": _("Unknown age or gender"), "count": len(unknown),
                     "pct": self._pct(len(unknown), total), "domain": [("id", "in", unknown.ids)]})

        by_product, _by_model, groups = self.env["gh.product.group"]._group_maps()
        product_counts = Counter()
        product_members = defaultdict(list)
        for rider_id, contract in per_rider.items():
            group = by_product.get(contract.product_product_id.id)
            key = group.id if group else UNMAPPED
            product_counts[key] += 1
            product_members[key].append(contract.id)
        product_rows = [
            {"group_id": g.id, "label": g.name, "slot": g.color_slot, "count": product_counts.get(g.id, 0),
             "pct": self._pct(product_counts.get(g.id, 0), total),
             "domain": [("id", "in", product_members.get(g.id, []))]}
            for g in groups
        ]
        if product_counts.get(UNMAPPED):
            product_rows.append({"group_id": False, "label": _("Product not mapped to a group"), "slot": False,
                                 "count": product_counts[UNMAPPED], "pct": self._pct(product_counts[UNMAPPED], total),
                                 "domain": [("id", "in", product_members[UNMAPPED])], "warn": True})

        rider_domain = [("id", "in", riders.ids)]
        return {
            "active_riders": {"value": total, "running": running, "paused": paused, "domain": rider_domain},
            "active_contracts": {"value": len(contracts), "domain": [("id", "in", contracts.ids)]},
            "women": {"value": len(women), "pct": self._pct(len(women), total), "domain": [("id", "in", women.ids)]},
            "men": {"value": len(men), "pct": self._pct(len(men), total), "domain": [("id", "in", men.ids)]},
            "youth": {"value": len(youth), "pct": self._pct(len(youth), total), "limit": limit,
                      "no_dob": sum(1 for a in ages.values() if a is None), "domain": [("id", "in", youth.ids)]},
            "gender_age": rows,
            "by_product": product_rows,
            "multi_contract_riders": sorted(
                rid for rid, n in Counter(c.rider_id.id for c in contracts if c.rider_id).items() if n > 1
            ),
        }

    def _fleet(self, on, product_group_id):
        """R06, R07, R09 and the unassigned-by-product table (D1)."""
        config = self.env["gh.dashboard.config"]._get_config()
        vehicles = self.env["fleet.vehicle"].sudo().search([])
        _by_product, by_model, groups = self.env["gh.product.group"]._group_maps()
        if product_group_id:
            vehicles = vehicles.filtered(
                lambda v: by_model.get(v.model_id.id) and by_model[v.model_id.id].id == product_group_id)
        categories = self._vehicle_categories(vehicles)
        ever = self._ever_contracted_vehicle_ids()
        test_ids = {vid for vid, cat in categories.items() if cat == "test"}
        fleet_ids = [v.id for v in vehicles if not (config.exclude_test_vehicles and v.id in test_ids)]
        fleet_total = len(fleet_ids)

        available = [vid for vid in fleet_ids if categories[vid] == "available"]
        available_new = [vid for vid in available if vid not in ever]
        available_refi = [vid for vid in available if vid in ever]

        cat_labels = dict(self.env["gh.vehicle.category.rule"]._fields["category"].selection)
        shown_cats = [c for c, _l in self.env["gh.vehicle.category.rule"]._fields["category"].selection
                      if c != "test" or not config.exclude_test_vehicles]
        group_keys = self._fleet_group_keys(groups)
        matrix = {gk[0]: defaultdict(list) for gk in group_keys}
        for vid in fleet_ids:
            matrix[self._fleet_row_key(vehicles.browse(vid), by_model)][categories[vid]].append(vid)
        matrix_rows = []
        for gid, name, slot in group_keys:
            cells = matrix[gid]
            row_total = sum(len(v) for v in cells.values())
            if gid in (UNMAPPED, NO_MODEL) and not row_total:
                continue
            matrix_rows.append({
                "group_id": gid if gid not in (UNMAPPED, NO_MODEL) else False, "key": gid, "label": name, "slot": slot,
                "total": row_total, "warn": gid in (UNMAPPED, NO_MODEL),
                "cells": [{"category": c, "count": len(cells.get(c, [])),
                           "domain": [("id", "in", cells.get(c, []))]} for c in shown_cats],
            })
        column_totals = [{"category": c, "label": cat_labels[c],
                          "count": sum(len(matrix[g[0]].get(c, [])) for g in group_keys),
                          "pct": self._pct(sum(len(matrix[g[0]].get(c, [])) for g in group_keys), fleet_total)}
                         for c in shown_cats]

        by_model_rows = Counter(vehicles.browse(available).mapped(lambda v: v.model_id.id))
        available_by_model = []
        for model_id, count in by_model_rows.items():
            model = self.env["fleet.vehicle.model"].sudo().browse(model_id) if model_id else None
            available_by_model.append({
                "label": model.display_name if model else _("No model set"), "count": count,
                "pct": self._pct(count, fleet_total), "warn": not model,
                "domain": [("id", "in", [vid for vid in available if vehicles.browse(vid).model_id.id == model_id])]})
        available_by_model.sort(key=lambda r: -r["count"])

        on_contract = [vid for vid in fleet_ids if categories[vid] == "on_contract"]
        # round2-riders (D1 / R5): unassigned bikes per product group, rows sum to the unassigned tile
        unassigned_rows = []
        for gid, name, slot in group_keys:
            avail = matrix[gid].get("available", [])
            if gid in (UNMAPPED, NO_MODEL) and not avail:
                continue
            new = [vid for vid in avail if vid not in ever]
            refi = [vid for vid in avail if vid in ever]
            unassigned_rows.append({
                "key": gid, "group_id": gid if gid not in (UNMAPPED, NO_MODEL) else False, "label": name, "slot": slot,
                "warn": gid in (UNMAPPED, NO_MODEL),
                "new": {"value": len(new), "domain": [("id", "in", new)]},
                "refinancing": {"value": len(refi), "domain": [("id", "in", refi)]},
                "total": {"value": len(avail), "domain": [("id", "in", avail)]},
                "pct": self._pct(len(avail), fleet_total),
            })
        no_model = [vid for vid in fleet_ids if not vehicles.browse(vid).model_id]
        return {
            "fleet_total": fleet_total,
            "test_excluded": len(test_ids) if config.exclude_test_vehicles else 0,
            "fleet_domain": [("id", "in", fleet_ids)],
            "unassigned": {"value": len(available), "pct": self._pct(len(available), fleet_total),
                           "new": len(available_new), "refinancing": len(available_refi),
                           "domain": [("id", "in", available)],
                           "new_domain": [("id", "in", available_new)],
                           "refi_domain": [("id", "in", available_refi)]},
            "unassigned_rows": unassigned_rows,
            "no_model": {"value": len(no_model), "domain": [("id", "in", no_model)]},
            "on_contract": {"value": len(on_contract), "pct": self._pct(len(on_contract), fleet_total),
                            "domain": [("id", "in", on_contract)]},
            "uncategorised": sum(1 for vid in fleet_ids if categories[vid] == "other"),
            "has_rules": bool(self.env["gh.vehicle.category.rule"].sudo().search_count([])),
            "matrix": {"columns": column_totals, "rows": matrix_rows},
            "category_help": self._category_help(shown_cats, cat_labels),
            "available_by_model": available_by_model,
            "live": True,
        }

    def _fleet_group_keys(self, groups):
        """Matrix / unassigned rows: each product group, then models in no group, then vehicles with no model."""
        return [(g.id, g.name, g.color_slot) for g in groups] + [
            (UNMAPPED, _("Model not in a product group"), False), (NO_MODEL, _("No model set"), False)]

    @staticmethod
    def _fleet_row_key(vehicle, by_model):
        if not vehicle.model_id:
            return NO_MODEL
        group = by_model.get(vehicle.model_id.id)
        return group.id if group else UNMAPPED

    def _state_labels(self):
        """Vehicle state labels, made distinct: fleet_operations labels both 'draft' and 'inspection' "Draft"."""
        state_field = self.env["fleet.vehicle"]._fields.get("state")
        if not state_field or state_field.type != "selection":
            return {}
        pairs = state_field._description_selection(self.env)
        seen = Counter((label or "").strip().lower() for _k, label in pairs)
        out = {}
        for key, label in pairs:
            if seen[(label or "").strip().lower()] > 1 and (label or "").strip().lower() != key.lower():
                label = "%s (%s)" % (label, key)
            out[key] = label
        return out

    def _category_help(self, shown_cats, cat_labels):
        """Plain-language meaning of each vehicle-distribution column, read from the live rules."""
        state_labels = self._state_labels()
        rules = self.env["gh.vehicle.category.rule"].sudo().search([])
        out = []
        for cat in shown_cats:
            parts = []
            for rule in rules.filtered(lambda r: r.category == cat):
                bits = []
                states = rule._state_list()
                if states:
                    bits.append(_("state %s", " / ".join(state_labels.get(st, st) for st in states)))
                if rule.tag_ids:
                    bits.append(_("tag %s", " / ".join(rule.tag_ids.mapped("name"))))
                if rule.on_active_contract:
                    bits.append(_("on a running or paused contract"))
                if rule.ongoing_loaner:
                    bits.append(_("out as a loaner"))
                parts.append(", ".join(bits) or _("any vehicle"))
            if cat == "other":
                text = _("Vehicles that match none of the rules. Usually a bike left in a state such as Active after its "
                         "contract ended: correct the vehicle's state in Fleet, or add a rule.")
            elif parts:
                text = "; or ".join(parts)
            else:
                text = _("No rule uses this category yet.")
            out.append({"category": cat, "label": cat_labels[cat], "text": text})
        out.append({"category": UNMAPPED, "label": _("Model not in a product group"),
                    "text": _("Row for vehicles whose model is not listed under any product group "
                              "(Configuration › Product groups › Vehicle models).")})
        out.append({"category": NO_MODEL, "label": _("No model set"),
                    "text": _("Row for vehicles with no model on the vehicle record. Set the model in Fleet.")})
        return out

    def _referrals(self, on, product_group_id):
        """R14: contracts started in the look-back window, by referral source."""
        config = self.env["gh.dashboard.config"]._get_config()
        since = on - timedelta(weeks=config.referral_window_weeks)
        domain = [("contract_start_date", ">", since), ("contract_start_date", "<=", on),
                  ("state", "in", STARTED_STATES)]
        contracts = self.env["rider.contract"].sudo().search(domain)
        if product_group_id:
            by_product, _m, _g = self.env["gh.product.group"]._group_maps()
            contracts = contracts.filtered(lambda c: by_product.get(c.product_product_id.id)
                                           and by_product[c.product_product_id.id].id == product_group_id)
        # Green Hub records the source on the rider's UTM source; the older
        # selection field is the fallback for riders captured before that.
        labels = dict(self.env["rider"]._fields["source_of_information"]._description_selection(self.env))
        buckets = defaultdict(list)
        for contract in contracts:
            rider = contract.rider_id
            if rider.source_id:
                label = rider.source_id.name
            elif rider.source_of_information:
                label = labels.get(rider.source_of_information, rider.source_of_information)
            else:
                label = _("Not recorded")
            buckets[label].append(contract.id)
        total = len(contracts)
        rows = sorted(
            [{"label": label, "count": len(ids), "pct": self._pct(len(ids), total),
              "domain": [("id", "in", ids)]} for label, ids in buckets.items()],
            key=lambda r: -r["count"])
        return {"weeks": config.referral_window_weeks, "total": total, "rows": rows}

    # ---------------------------------------------------------- round2-riders: accidents and incidents (D2 / R6)
    def _vehicles_of_group(self, product_group_id):
        _by_product, by_model, _groups = self.env["gh.product.group"]._group_maps()
        model_ids = [mid for mid, g in by_model.items() if g.id == product_group_id]
        return set(self.env["fleet.vehicle"].sudo().with_context(active_test=False).search(
            [("model_id", "in", model_ids)]).ids)

    def _safety_records(self, date_from, date_to, product_group_id):
        """(accidents, incident workshop logs) dated in [date_from, date_to]. Never added together (decision D7)."""
        config = self.env["gh.dashboard.config"]._get_config()
        Accident = self.env["fleet.vehicle.accident"].sudo()
        Log = self.env["fleet.vehicle.log.services"].sudo()
        dom = [("date", ">=", date_from), ("date", "<=", date_to)]
        accidents = Accident.search(dom)
        types = config.incident_service_type_ids
        logs = Log.search(dom + [("service_type_id", "in", types.ids)]) if types else Log.browse()
        if product_group_id:
            in_group = self._vehicles_of_group(product_group_id)
            accidents = accidents.filtered(lambda a: a.vehicle_id.id in in_group)
            logs = logs.filtered(lambda log: log.vehicle_id.id in in_group)
        return accidents, logs

    def _bucket_end(self, d, grain):
        if grain == "month":
            return d.replace(day=1) + relativedelta(months=1, days=-1)
        return d + timedelta(days=6 - d.weekday())

    def _safety(self, period, product_group_id, active_bikes, grain="week", range_key="26w"):
        """R17 accidents and incidents for the period's dates, rate per 100 bikes on contract, and a trend."""
        config = self.env["gh.dashboard.config"]._get_config()
        start, on = period["_start"], period["_on"]
        accidents, logs = self._safety_records(start, on, product_group_id)
        rate = (lambda n: round(100.0 * n / active_bikes, 1) if active_bikes else None)
        # trend: by record date, weekly or monthly as the Trend toggle, over the chart range
        since = self._range_start(range_key, grain, on)
        if since is None:
            first = [r.date for r in (self.env["fleet.vehicle.accident"].sudo().search([], order="date asc", limit=1),
                                      self.env["fleet.vehicle.log.services"].sudo().search(
                                          [("service_type_id", "in", config.incident_service_type_ids.ids)],
                                          order="date asc", limit=1)) if r and r.date]
            since = min(first) if first else on
        t_acc, t_inc = self._safety_records(since, on, product_group_id)
        ends, end = [], self._bucket_end(since, grain)
        while end <= self._bucket_end(on, grain):
            ends.append(end)
            end = self._bucket_end(end + timedelta(days=1), grain)
        acc_by, inc_by = defaultdict(list), defaultdict(list)
        for rec in t_acc:
            acc_by[self._bucket_end(rec.date, grain)].append(rec.id)
        for rec in t_inc:
            inc_by[self._bucket_end(rec.date, grain)].append(rec.id)
        ds = fields.Date.to_string
        return {
            "date_from": ds(start), "date_to": ds(on), "active_bikes": active_bikes,
            "accidents": {"value": len(accidents), "per_100": rate(len(accidents)),
                          "domain": [("id", "in", accidents.ids)]},
            "incidents": {"value": len(logs), "per_100": rate(len(logs)), "domain": [("id", "in", logs.ids)],
                          "configured": bool(config.incident_service_type_ids),
                          "types": ", ".join(config.incident_service_type_ids.mapped("name"))},
            "trend": {"grain": grain, "periods": [ds(e) for e in ends],
                      "accidents": [{"value": len(acc_by[e]), "domain": [("id", "in", acc_by[e])]} for e in ends],
                      "incidents": [{"value": len(inc_by[e]), "domain": [("id", "in", inc_by[e])]} for e in ends]},
        }

    # ---------------------------------------------------------- round2-riders: licences (D3 / R7, decision D8)
    LICENCE_GROUPS = ("valid", "expired", "learner", "none", "missing")

    def _licence_group(self, rider, on):
        """One group per rider; the five groups sum to active riders.

        Learner's permit (gh_permit_type) first. Green Hub's own licence status says "No License" whenever the
        end date is empty, so it cannot tell "has no licence" from "expiry not typed in"; "No licence" is
        therefore a rider with no number, no end date and "Valid driving permit" answered No. Any other rider
        without an end date is "Missing information". Then expired (end date before the as-of date), else valid.
        """
        if rider.gh_permit_type == "learner":
            return "learner"
        if not rider.license_end_date:
            if not rider.rider_license_number and rider.valid_driving_permit == "no":
                return "none"
            return "missing"
        return "expired" if rider.license_end_date < on else "valid"

    def _licences(self, on, product_group_id):
        """R18: five licence groups of the active riders, the expiry notice and the upcoming list."""
        config = self.env["gh.dashboard.config"]._get_config()
        contracts = self._active_contracts(product_group_id)
        per_rider = self._rider_contract_map(contracts)
        riders = self.env["rider"].sudo().browse(list(per_rider))
        notice = on + timedelta(days=config.licence_notice_days)
        groups = {k: [] for k in self.LICENCE_GROUPS}
        for rider in riders:
            groups[self._licence_group(rider, on)].append(rider.id)
        expiring = riders.browse(groups["valid"]).filtered(
            lambda r: r.license_end_date <= notice).sorted("license_end_date")
        by_product, _m, _g = self.env["gh.product.group"]._group_maps()
        expiring_rows = []
        for rider in expiring:
            contract = per_rider.get(rider.id)
            group = contract and by_product.get(contract.product_product_id.id)
            expiring_rows.append({
                "rider_id": rider.id, "name": rider.display_name, "product": group.name if group else "",
                "end": fields.Date.to_string(rider.license_end_date),
                "days_left": (rider.license_end_date - on).days,
            })
        total = len(riders)
        labels = {"valid": _("Valid"), "expired": _("Expired"), "learner": _("Learner's permit"),
                  "none": _("No licence"), "missing": _("Missing information")}
        return {
            "total": total, "notice_days": config.licence_notice_days,
            "rows": [{"key": k, "label": labels[k], "count": len(groups[k]), "pct": self._pct(len(groups[k]), total),
                      "domain": [("id", "in", groups[k])]} for k in self.LICENCE_GROUPS],
            "counts": {k: {"count": len(v), "pct": self._pct(len(v), total), "domain": [("id", "in", v)]}
                       for k, v in groups.items()},
            "expiring_count": {"count": len(expiring), "pct": self._pct(len(expiring), total),
                               "domain": [("id", "in", expiring.ids)]},
            "learner_supported": True,
            "expiring": expiring_rows,
        }

    def _history(self, metric_codes, period_type, limit_periods):
        """Trend series straight from the snapshot store."""
        snaps = self.env["gh.kpi.snapshot"].sudo().search(
            [("metric_code", "in", metric_codes), ("period_type", "=", period_type),
             ("company_id", "=", self.env.company.id)], order="period_end asc")
        ends = sorted(set(snaps.mapped("period_end")))
        if limit_periods:
            ends = ends[-limit_periods:]
        series = defaultdict(dict)
        for snap in snaps:
            if snap.period_end in ends:
                series[f"{snap.metric_code}|{snap.dim_key or ''}"][fields.Date.to_string(snap.period_end)] = \
                    snap.value_count or snap.value_float
        return {"periods": [fields.Date.to_string(d) for d in ends], "series": dict(series)}

    # ------------------------------------------------------------------ history
    def _range_start(self, range_key, grain, on):
        if range_key == "all":  # round2-riders: no 12-month limit; None = from the first record
            return None
        if range_key == "ytd":
            return on.replace(month=1, day=1)
        if range_key == "12m":
            return on - relativedelta(months=12)
        return on - timedelta(weeks=26) if grain == "week" else on - relativedelta(months=6)

    def _period_ends(self, grain, date_from=None, date_to=None):
        domain = [("period_type", "=", grain), ("company_id", "=", self.env.company.id)]
        if date_from:
            domain.append(("period_end", ">=", date_from))
        if date_to:
            domain.append(("period_end", "<=", date_to))
        rows = self.env["gh.contract.snapshot"].sudo()._read_group(domain, ["period_end:day"], ["__count"])
        return sorted(d for d, _n in rows)

    def _active_sets(self, grain, ends, product_group_id=None):
        domain = [("period_type", "=", grain), ("period_end", "in", ends), ("is_active", "=", True),
                  ("company_id", "=", self.env.company.id)]
        if product_group_id:
            domain.append(("product_group_id", "=", product_group_id))
        sets, contracts = defaultdict(set), defaultdict(dict)
        for snap in self.env["gh.contract.snapshot"].sudo().search_read(domain, ["period_end", "rider_id", "contract_id"]):
            if snap["rider_id"]:
                sets[snap["period_end"]].add(snap["rider_id"][0])
                contracts[snap["period_end"]][snap["rider_id"][0]] = snap["contract_id"][0]
        return sets, contracts

    def _onboarding_ids(self, date_from, date_to, product_group_id=None):
        """(first_time_rider_ids, returning_rider_ids) for contracts started in [date_from, date_to].

        First-time = the rider's first-ever started contract falls in the window; returning = a contract
        started in the window but the rider had an earlier one. Read from contract start dates, so it is exact
        for any window (the weekly snapshots only start at history_start and cut weeks across month ends)."""
        Contract = self.env["rider.contract"].sudo().with_context(active_test=False)
        started = Contract.search([("state", "in", STARTED_STATES), ("contract_start_date", "!=", False)])
        first_start = {}
        for c in started:
            rid = c.rider_id.id
            if rid and (rid not in first_start or c.contract_start_date < first_start[rid]):
                first_start[rid] = c.contract_start_date
        in_window = started.filtered(lambda c: c.rider_id and date_from <= c.contract_start_date <= date_to)
        if product_group_id:
            by_product, _m, _g = self.env["gh.product.group"]._group_maps()
            in_window = in_window.filtered(lambda c: by_product.get(c.product_product_id.id)
                                           and by_product[c.product_product_id.id].id == product_group_id)
        riders = set(in_window.mapped("rider_id").ids)
        first = {r for r in riders if date_from <= first_start[r] <= date_to}
        # an upgrade (new contract carrying upgraded_from) is the same rider staying on, not a return
        returning = set(in_window.filtered(lambda c: not c.upgraded_from_contract_id).mapped("rider_id").ids) - first
        return first, returning

    def _growth_rows(self, grain, product_group_id, limit, date_from=None, date_to=None):
        all_ends = self._period_ends(grain, None, date_to)
        if len(all_ends) < 2:
            return []
        sets, contracts = self._active_sets(grain, all_ends, product_group_id)
        Exit = self.env["gh.exit.type.rule"]
        Contract = self.env["rider.contract"].sudo()
        seen, rows = set(), []
        for i, end in enumerate(all_ends):
            cur = sets.get(end, set())
            if i == 0:
                seen |= cur
                continue
            prev = sets.get(all_ends[i - 1], set())
            additions, exits = cur - prev, prev - cur
            first = {r for r in additions if r not in seen}
            exit_types = Counter(Exit._exit_type(Contract.browse(contracts[all_ends[i - 1]][r])) for r in exits)
            seen |= cur
            if date_from and end < date_from:
                continue
            rows.append({
                "end": fields.Date.to_string(end), "opening": len(prev), "first_time": len(first),
                "returning": len(additions - first), "exits": len(exits), "closing": len(cur),
                "exits_planned": exit_types.get("completion", 0) + exit_types.get("upgrade", 0),
                "exits_default": exit_types.get("repossession_default", 0),
                "exits_other": exit_types.get("voluntary_return", 0) + exit_types.get("other", 0),
                "retention": self._pct(len(prev & cur), len(prev)),
                # net growth: (closing - opening) / opening, signed
                "net_growth_pct": round(100.0 * (len(cur) - len(prev)) / len(prev), 1) if prev else None,
                "ok": len(prev) + len(additions) - len(exits) == len(cur),
            })
        return rows[-limit:]

    def _riders_trends(self, on, product_group_id, grain, range_key):
        config = self.env["gh.dashboard.config"]._get_config()
        date_from = self._range_start(range_key, grain, on)
        growth = self._growth_rows(grain, product_group_id, 400, date_from, on)
        ends = [fields.Date.to_date(g["end"]) for g in growth]
        # lifetime retention: riders active at the first snapshot on/after history_start
        all_ends = self._period_ends("week", config.history_start, on)
        lifetime = None
        if len(all_ends) >= 2:
            sets, _c = self._active_sets("week", [all_ends[0], all_ends[-1]], product_group_id)
            base = sets.get(all_ends[0], set())
            lifetime = {"pct": self._pct(len(base & sets.get(all_ends[-1], set())), len(base)),
                        "since": fields.Date.to_string(all_ends[0]), "cohort": len(base),
                        "until": fields.Date.to_string(all_ends[-1])}
        month_ends = self._period_ends("month", None, on)
        monthly = None
        if len(month_ends) >= 2:
            sets, _c = self._active_sets("month", month_ends[-2:], product_group_id)
            prev, cur = sets.get(month_ends[-2], set()), sets.get(month_ends[-1], set())
            monthly = {"pct": self._pct(len(prev & cur), len(prev)), "retained": len(prev & cur),
                       "cohort": len(prev), "month": fields.Date.to_string(month_ends[-1])}
        weekly = [g["retention"] for g in growth if g["retention"] is not None]
        net_growth = None
        if growth:
            first_open, last_close = growth[0]["opening"], growth[-1]["closing"]
            net_growth = {"opening": first_open, "closing": last_close, "since": growth[0]["end"], "until": growth[-1]["end"],
                          "pct": round(100.0 * (last_close - first_open) / first_open, 1) if first_open else None}
        snaps = self.env["gh.kpi.snapshot"].sudo().search([
            ("period_type", "=", grain), ("period_end", "in", ends), ("company_id", "=", self.env.company.id),
            ("metric_code", "in", ["R05", "R06", "R07"])])
        demo, unassigned = defaultdict(dict), defaultdict(dict)
        prefix = f"group:{product_group_id}|" if product_group_id else ""
        for snap in snaps:
            key = fields.Date.to_string(snap.period_end)
            dim = snap.dim_key or ""
            if snap.metric_code == "R05":
                demo[key][dim.split(":", 1)[1]] = snap.value_count
                continue
            # round2-riders (D1): count and fleet size at each date; group dims when a product filter is on
            if prefix and not dim.startswith(prefix):
                continue
            if not prefix and dim.startswith("group:"):
                continue
            dim = dim[len(prefix):]
            if snap.metric_code == "R06":
                unassigned[key][dim.split(":", 1)[1] if dim else "total"] = snap.value_count
            elif dim == "kind:fleet":
                unassigned[key]["fleet"] = snap.value_count
        return {
            "grain": grain, "range": range_key, "periods": [g["end"] for g in growth],
            "active": [g["closing"] for g in growth], "growth": growth,
            "lifetime": lifetime, "monthly": monthly, "net_growth": net_growth,
            "weekly_avg": round(sum(weekly) / len(weekly), 1) if weekly else None,
            "demo": [demo.get(g["end"], {}) for g in growth],
            "unassigned": [unassigned.get(g["end"], {}) for g in growth],
            "product_filtered": bool(product_group_id),
            "assumptions": [
                _("Past status comes from Odoo's change history; before a contract's first change, its first old value."),
                _("Unassigned history uses the tracked vehicle state and today's tags."),
                _("Fleet size and product-group splits of past dates exist from the snapshots taken after 4 Dec 2026; "
                  "re-run the history backfill with Overwrite to fill earlier dates."),
            ],
        }

    def _snap_type_at(self, end):
        """Week snapshots when the end has them, else month (a month end that is not a Sunday)."""
        Snap = self.env["gh.contract.snapshot"].sudo()
        base = [("company_id", "=", self.env.company.id), ("period_end", "=", end)]
        return "week" if Snap.search_count(base + [("period_type", "=", "week")], limit=1) else "month"

    def _riders_core_hist(self, end, product_group_id):
        """R01-R05, R08 at a past period end, from contract snapshots."""
        config = self.env["gh.dashboard.config"]._get_config()
        domain = [("period_type", "=", self._snap_type_at(end)), ("period_end", "=", end), ("is_active", "=", True),
                  ("company_id", "=", self.env.company.id)]
        if product_group_id:
            domain.append(("product_group_id", "=", product_group_id))
        snaps = self.env["gh.contract.snapshot"].sudo().search(domain)
        per_rider = {}
        for snap in snaps.sorted("contract_id"):
            if snap.rider_id:
                per_rider[snap.rider_id.id] = snap
        riders = self.env["rider"].sudo().browse(list(per_rider))
        total, limit = len(riders), config.youth_age_limit
        ages = {r.id: self._age_at(r.date_of_birth, end) for r in riders}
        def pick(test):
            return riders.filtered(test)
        women, men = pick(lambda r: r.gender == "female"), pick(lambda r: r.gender == "male")
        youth = pick(lambda r: ages[r.id] is not None and ages[r.id] < limit)
        rows = []
        used = riders.browse()
        for key, label, g, young in (("m_u", _("Men under %s", limit), "male", True), ("f_u", _("Women under %s", limit), "female", True),
                                     ("m_o", _("Men %s+", limit), "male", False), ("f_o", _("Women %s+", limit), "female", False)):
            members = pick(lambda r: r.gender == g and ages[r.id] is not None and (ages[r.id] < limit) == young)
            used |= members
            rows.append({"key": key, "label": label, "count": len(members), "pct": self._pct(len(members), total),
                         "domain": [("id", "in", members.ids)]})
        unknown = riders - used
        rows.append({"key": "unknown", "label": _("Unknown age or gender"), "count": len(unknown),
                     "pct": self._pct(len(unknown), total), "domain": [("id", "in", unknown.ids)]})
        groups = self.env["gh.product.group"].sudo().search([])
        counts = Counter(s.product_group_id.id or UNMAPPED for s in per_rider.values())
        members = defaultdict(list)
        for s in per_rider.values():
            members[s.product_group_id.id or UNMAPPED].append(s.contract_id.id)
        by_product = [{"group_id": g.id, "label": g.name, "slot": g.color_slot, "count": counts.get(g.id, 0),
                       "pct": self._pct(counts.get(g.id, 0), total), "domain": [("id", "in", members.get(g.id, []))]}
                      for g in groups]
        if counts.get(UNMAPPED):
            by_product.append({"group_id": False, "label": _("Product not mapped to a group"), "slot": False,
                               "count": counts[UNMAPPED], "pct": self._pct(counts[UNMAPPED], total),
                               "domain": [("id", "in", members[UNMAPPED])], "warn": True})
        running = sum(1 for s in per_rider.values() if s.state == "running")
        return {
            "active_riders": {"value": total, "running": running, "paused": total - running,
                              "domain": [("id", "in", riders.ids)]},
            "active_contracts": {"value": len(snaps), "domain": [("id", "in", snaps.mapped("contract_id").ids)]},
            "women": {"value": len(women), "pct": self._pct(len(women), total), "domain": [("id", "in", women.ids)]},
            "men": {"value": len(men), "pct": self._pct(len(men), total), "domain": [("id", "in", men.ids)]},
            "youth": {"value": len(youth), "pct": self._pct(len(youth), total), "limit": limit,
                      "no_dob": sum(1 for a in ages.values() if a is None), "domain": [("id", "in", youth.ids)]},
            "gender_age": rows, "by_product": by_product,
            "multi_contract_riders": sorted(r for r, n in Counter(s.rider_id.id for s in snaps if s.rider_id).items() if n > 1),
        }

    # ------------------------------------------------------------------ periods (shared by all dashboards)
    PERIOD_TYPES = ("week", "month", "quarter", "year", "custom")

    def _resolve_period(self, period_type=False, ref_date=False, date_from=False, date_to=False):
        """One period contract for every dashboard (client feedback 28 Nov / 1 Dec).

        period_type: week | month | quarter | year | custom. ref_date: any day inside the wanted period
        (default today). custom uses date_from/date_to. Weeks run Monday-Sunday, like the snapshots.
        Returns dates and flags; `on` is the day point-in-time figures are read for (period end, or today
        when the period is still running) and `historic` is True when the whole period is in the past.
        No upper limit on how far back: snapshots are never deleted."""
        today = self._today()
        ptype = period_type if period_type in self.PERIOD_TYPES else "month"
        ref = fields.Date.to_date(ref_date) if ref_date else today
        if ref > today:
            ref = today
        if ptype == "custom" and date_from and date_to:
            start, end = fields.Date.to_date(date_from), fields.Date.to_date(date_to)
            if start > end:
                start, end = end, start
        elif ptype == "week":
            start = ref - timedelta(days=ref.weekday())
            end = start + timedelta(days=6)
        elif ptype == "quarter":
            start = ref.replace(month=3 * ((ref.month - 1) // 3) + 1, day=1)
            end = start + relativedelta(months=3, days=-1)
        elif ptype == "year":
            start, end = ref.replace(month=1, day=1), ref.replace(month=12, day=31)
        else:
            ptype = "month" if ptype == "custom" else ptype
            start = ref.replace(day=1)
            end = start + relativedelta(months=1, days=-1)
        on = min(end, today)
        step = {"week": relativedelta(weeks=1), "month": relativedelta(months=1),
                "quarter": relativedelta(months=3), "year": relativedelta(years=1)}.get(ptype)
        if ptype == "week":
            label = _("Week %(w)s · %(a)s – %(b)s", w=start.isocalendar()[1], a=start.strftime("%d %b"), b=end.strftime("%d %b %Y"))
        elif ptype == "month":
            label = start.strftime("%B %Y")
        elif ptype == "quarter":
            label = "Q%s %s" % ((start.month - 1) // 3 + 1, start.year)
        elif ptype == "year":
            label = str(start.year)
        else:
            label = "%s – %s" % (start.strftime("%d %b %Y"), end.strftime("%d %b %Y"))
        ds = fields.Date.to_string
        return {
            "type": ptype, "from": ds(start), "to": ds(end), "on": ds(on), "today": ds(today),
            "historic": end < today, "running": start <= today <= end, "future": start > today,
            "elapsed_days": max(0, (on - start).days + 1), "days": (end - start).days + 1,
            "label": label, "ref": ds(ref),
            "prev_ref": ds(start - step) if step else False,
            "next_ref": ds(start + step) if step and start + step <= today else False,
            "_start": start, "_end": end, "_on": on,
        }

    @staticmethod
    def _period_payload(period):
        """The period dict without its private date objects (JSON-safe)."""
        return {k: v for k, v in period.items() if not k.startswith("_")}

    def _snapshot_end_in(self, period, period_type=None):
        """Latest recorded snapshot end inside the period (week or month snapshots), or None.
        Point-in-time figures of a past period are read from it; None means nothing was recorded."""
        domain = [("company_id", "=", self.env.company.id), ("period_end", ">=", period["_start"]),
                  ("period_end", "<=", period["_end"])]
        if period_type:
            domain.append(("period_type", "=", period_type))
        snap = self.env["gh.contract.snapshot"].sudo().search(domain, order="period_end desc", limit=1)
        return snap.period_end if snap else None

    def _no_data(self, period, what=None):
        """Panel payload for a period with nothing recorded: never fall back to today's figures."""
        return {"ok": False, "error": "no_data",
                "message": _("No data recorded for %(p)s%(w)s.", p=period["label"], w=(" (%s)" % what) if what else "")}

    def _as_of(self, as_of):
        today = self._today()
        if not as_of:
            return today, False
        d = fields.Date.to_date(as_of)
        return (today, False) if d >= today else (d, True)

    def _as_of_options(self):
        ends = self._period_ends("week")
        return [fields.Date.to_string(d) for d in reversed(ends[-26:])]

    # ------------------------------------------------------------------ checks
    def _riders_checks(self, core, fleet):
        checks = []
        if core.get("ok"):
            total = core["active_riders"]["value"]
            s05 = sum(r["count"] for r in core["gender_age"])
            checks.append({"code": "R05", "ok": s05 == total,
                           "message": _("Gender and age categories sum to %(s)s of %(t)s active riders", s=s05, t=total)})
            s08 = sum(r["count"] for r in core["by_product"])
            unmapped = sum(r["count"] for r in core["by_product"] if r.get("warn"))
            checks.append({"code": "R08", "ok": s08 == total and not unmapped,
                           "message": _("Products sum to %(s)s of %(t)s; %(u)s not mapped to a group", s=s08, t=total, u=unmapped)})
            contracts = core["active_contracts"]["value"]
            checks.append({"code": "P01", "ok": contracts >= total,
                           "message": _("%(c)s active contracts for %(t)s riders; %(m)s riders hold more than one",
                                        c=contracts, t=total, m=len(core["multi_contract_riders"]))})
        if fleet.get("ok") and fleet.get("matrix"):
            s07 = sum(r["total"] for r in fleet["matrix"]["rows"])
            checks.append({"code": "R07", "ok": s07 == fleet["fleet_total"] and not fleet["uncategorised"],
                           "message": _("Vehicle categories sum to %(s)s of %(t)s; %(u)s match no category rule "
                                        "(see \"No rule matched\": usually a bike still Active after its contract ended)",
                                        s=s07, t=fleet["fleet_total"], u=fleet["uncategorised"])})
        return checks

    # ------------------------------------------------------------------ public
    @api.model
    def get_data_freshness(self):
        """When the last payment reached Odoo. Day-based figures (days past due, PAR, licence expiry) are worked
        out against today, so a database that stopped receiving payments (a copy, or a broken payment feed)
        shows instalments as overdue that were in fact paid. The banner makes that visible."""
        self._check_access()
        today = self._today()
        company = self.env.company.id
        pay = self.env["account.payment"].sudo().search(
            [("payment_type", "=", "inbound"), ("state", "not in", ("draft", "canceled")), ("company_id", "=", company)],
            order="date desc", limit=1)
        last = pay.date if pay else None
        receipt_at = None
        if "api.payment" in self.env:
            receipt = self.env["api.payment"].sudo().search([], order="create_date desc", limit=1)
            receipt_at = receipt.create_date if receipt else None
            if receipt_at and (not last or receipt_at.date() > last):
                last = receipt_at.date()
        return {"today": fields.Date.to_string(today), "last_payment": fields.Date.to_string(last) if last else False,
                "last_receipt_at": fields.Datetime.to_string(receipt_at) if receipt_at else False,
                "days_since": (today - last).days if last else None}

    @api.model
    def get_riders_dashboard(self, product_group_id=None, grain="week", as_of=False, range_key="26w",
                             period_type=False, ref_date=False, date_from=False, date_to=False):
        """Riders & Customers payload for one period (shared period control, C1).

        Running period = live status today. Past period = status read from the latest snapshot inside it;
        nothing recorded = "no data" on those panels, never today's numbers. Flows (new customers, exits,
        accidents, incidents) are counted over the period's dates. The old ``as_of`` (a week end) still works."""
        self._check_access("riders")
        if as_of and not period_type:
            period_type, ref_date = "week", as_of
        period = self._resolve_period(period_type, ref_date, date_from, date_to)
        historic, on = period["historic"], period["_on"]
        product_group_id = product_group_id or None
        snap_end = self._snapshot_end_in(period) if historic else None
        if not historic:
            core = self._panel(self._riders_core, on, product_group_id)
            fleet = self._panel(self._fleet, on, product_group_id)
            matrix = {"ok": True} if fleet.get("ok") else fleet
            licences = self._panel(self._licences, on, product_group_id)
        else:
            what_status = _("rider status")
            core = self._panel(self._riders_core_hist, snap_end, product_group_id) if snap_end \
                else self._no_data(period, what_status)
            hist = self._fleet_hist(snap_end, product_group_id) if snap_end else None
            fleet = dict(hist, ok=True) if hist else self._no_data(period, _("fleet status"))
            matrix = self._no_data(period, _("the vehicle distribution is kept live only"))
            licences = self._no_data(period, _("licences are kept live only"))
        active_bikes = fleet["on_contract"]["value"] if fleet.get("ok") else None
        groups = self.env["gh.product.group"].sudo().search([])
        last_snapshot = self.env["gh.kpi.snapshot"].sudo().search(
            [("company_id", "=", self.env.company.id)], order="period_end desc", limit=1)
        return {
            "as_of": fields.Date.to_string(snap_end or on),
            "period": self._period_payload(period),
            "snapshot_end": fields.Date.to_string(snap_end) if snap_end else False,
            "computed_at": fields.Datetime.to_string(fields.Datetime.now()),
            "company": self.env.company.name,
            "product_groups": self._group_payload(groups),
            "product_group_id": product_group_id,
            "last_snapshot": fields.Date.to_string(last_snapshot.period_end) if last_snapshot else False,
            "core": core,
            "fleet": fleet,
            "fleet_matrix": matrix,
            "historic": historic,
            "flows": self._panel(self._riders_flows, period, product_group_id, core),
            "referrals": self._panel(self._referrals, on, product_group_id),
            "safety": self._panel(self._safety, period, product_group_id, active_bikes, grain, range_key),
            "licences": licences,
            "history": self._panel(lambda: self._history(["R01", "R05", "R06"], grain, None)),
            "trends": self._panel(self._riders_trends, on, product_group_id, grain, range_key),
            "checks": self._riders_checks(core, fleet),
            "is_manager": self.env.user.has_group("Greenhub_dashboards.group_gh_dashboard_manager"),
        }

    def _riders_flows(self, period, product_group_id, core):
        """New customers (first-time, returning) and exits over the period's dates (round2-riders, C1).

        First-time / returning come from contract start dates (exact for any dates). Exits = riders active at the
        opening (the snapshot on the day before the period starts, else the latest one before it) who are not
        active at the period's status date (live while it runs, else the snapshot used for the status figures)."""
        start, on = period["_start"], period["_on"]
        first, returning = self._onboarding_ids(start, on, product_group_id)
        Snap = self.env["gh.contract.snapshot"].sudo()
        opening = Snap.search([("company_id", "=", self.env.company.id), ("period_end", "<", start)],
                              order="period_end desc", limit=1)
        exits = None
        if opening and core.get("ok"):
            ptype = self._snap_type_at(opening.period_end)
            sets, _c = self._active_sets(ptype, [opening.period_end], product_group_id)
            closing = set(core["active_riders"]["domain"][0][2])
            ids = sorted(sets.get(opening.period_end, set()) - closing)
            exits = {"value": len(ids), "domain": [("id", "in", ids)],
                     "opening": len(sets.get(opening.period_end, set())),
                     "since": fields.Date.to_string(opening.period_end)}
        return {
            "date_from": fields.Date.to_string(start), "date_to": fields.Date.to_string(on),
            "first_time": {"value": len(first), "domain": [("id", "in", sorted(first))]},
            "returning": {"value": len(returning), "domain": [("id", "in", sorted(returning))]},
            "exits": exits,
        }

    @api.model
    def _riders_snapshot_rows(self, on):
        core = self._riders_core(on, None)
        fleet = self._fleet(on, None)
        rows = [
            ("R01", "", 0.0, core["active_riders"]["value"]),
            ("R02", "", core["women"]["pct"] or 0.0, core["women"]["value"]),
            ("R03", "", core["men"]["pct"] or 0.0, core["men"]["value"]),
            ("R04", "", core["youth"]["pct"] or 0.0, core["youth"]["value"]),
            ("P01", "", 0.0, core["active_contracts"]["value"]),
        ]
        rows += [("R05", f"bucket:{r['key']}", r["pct"] or 0.0, r["count"]) for r in core["gender_age"]]
        rows += [("R08", f"product:{r['group_id'] or UNMAPPED}", r["pct"] or 0.0, r["count"]) for r in core["by_product"]]
        rows += [
            ("R06", "", fleet["unassigned"]["pct"] or 0.0, fleet["unassigned"]["value"]),
            ("R06", "kind:new", 0.0, fleet["unassigned"]["new"]),
            ("R06", "kind:refinancing", 0.0, fleet["unassigned"]["refinancing"]),
        ]
        return rows

    # ---------------------------------------------------------- round2-riders: vehicle snapshot dimensions (D1)
    def _fleet_snapshot_rows(self, categories, ever, row_key):
        """Snapshot rows for fleet size, on contract and unassigned per product group at one date.

        categories: {vehicle_id: category} (vehicles that existed at the date); ever: ids that had a started
        contract by then; row_key: {vehicle_id: group id | 'unmapped' | 'nomodel'}. Same rules as _fleet."""
        config = self.env["gh.dashboard.config"]._get_config()
        fleet = [vid for vid, cat in categories.items() if not (config.exclude_test_vehicles and cat == "test")]
        total = len(fleet)
        per = defaultdict(Counter)
        for vid in fleet:
            key = row_key.get(vid, UNMAPPED)
            cat = categories[vid]
            per[key]["fleet"] += 1
            if cat == "on_contract":
                per[key]["on_contract"] += 1
            elif cat == "available":
                per[key]["new" if vid not in ever else "refinancing"] += 1
        available = sum(c["new"] + c["refinancing"] for c in per.values())
        on_contract = sum(c["on_contract"] for c in per.values())
        rows = [("R06", "", self._pct(available, total) or 0.0, available),
                ("R07", "kind:fleet", 0.0, total),
                ("R07", "kind:on_contract", self._pct(on_contract, total) or 0.0, on_contract)]
        for key, c in per.items():
            rows += [("R06", f"group:{key}|kind:new", 0.0, c["new"]),
                     ("R06", f"group:{key}|kind:refinancing", 0.0, c["refinancing"]),
                     ("R07", f"group:{key}|kind:fleet", 0.0, c["fleet"]),
                     ("R07", f"group:{key}|kind:on_contract", 0.0, c["on_contract"])]
        return rows

    def _fleet_hist(self, end, product_group_id):
        """R06/R07 tiles and the unassigned-by-product table at a past date, from stored KPI snapshots.
        Vehicle lists are not snapshotted, so the figures drill to the stored values."""
        snaps = self.env["gh.kpi.snapshot"].sudo().search([
            ("company_id", "=", self.env.company.id), ("period_end", "=", end),
            ("metric_code", "in", ["R06", "R07"])])
        if not snaps.filtered(lambda x: x.metric_code == "R06"):
            return None
        ptype = "week" if snaps.filtered(lambda x: x.period_type == "week") else "month"
        vals = {(x.metric_code, x.dim_key or ""): x.value_count for x in snaps if x.period_type == ptype}
        ds = fields.Date.to_string(end)

        def drill(label, dims):
            return {"kind": "kpi_snapshots", "args": {"metric_codes": ["R06", "R07"], "period_type": ptype,
                                                      "period_end": ds, "dim_keys": dims, "label": label}}

        groups = self.env["gh.product.group"].sudo().search([])
        keys = [(g.id, g.name, g.color_slot) for g in groups] + [
            (UNMAPPED, _("Model not in a product group"), False), (NO_MODEL, _("No model set"), False)]
        if product_group_id:
            keys = [k for k in keys if k[0] == product_group_id]
        has_groups = any(k[1].startswith("group:") for k in vals)
        if product_group_id and not has_groups:
            return None
        get = lambda dim: vals.get(("R07" if "fleet" in dim or "on_contract" in dim else "R06", dim), 0)
        if product_group_id:
            p = f"group:{product_group_id}|"
            new, refi = get(p + "kind:new"), get(p + "kind:refinancing")
            total, on_contract = vals.get(("R07", p + "kind:fleet")), get(p + "kind:on_contract")
            dims = [p + "kind:new", p + "kind:refinancing", p + "kind:fleet", p + "kind:on_contract"]
        else:
            new, refi = vals.get(("R06", "kind:new"), 0), vals.get(("R06", "kind:refinancing"), 0)
            total, on_contract = vals.get(("R07", "kind:fleet")), vals.get(("R07", "kind:on_contract"))
            dims = ["", "kind:new", "kind:refinancing", "kind:fleet", "kind:on_contract"]
        value = new + refi
        rows = []
        if has_groups:
            for gid, name, slot in keys:
                p = f"group:{gid}|"
                n, r = get(p + "kind:new"), get(p + "kind:refinancing")
                if gid in (UNMAPPED, NO_MODEL) and not n + r:
                    continue
                rows.append({"key": gid, "group_id": gid if gid not in (UNMAPPED, NO_MODEL) else False, "label": name,
                             "slot": slot, "warn": gid in (UNMAPPED, NO_MODEL),
                             "new": {"value": n, "drill": drill(_("Unassigned new · %s", name), [p + "kind:new"])},
                             "refinancing": {"value": r, "drill": drill(_("Unassigned re-financing · %s", name),
                                                                         [p + "kind:refinancing"])},
                             "total": {"value": n + r, "drill": drill(_("Unassigned · %s", name),
                                                                      [p + "kind:new", p + "kind:refinancing"])},
                             "pct": self._pct(n + r, total) if total else None})
        return {
            "live": False, "snapshot_end": ds, "fleet_total": total,
            "test_excluded": 0, "fleet_drill": drill(_("Fleet"), dims),
            "unassigned": {"value": value, "pct": self._pct(value, total) if total else None, "new": new,
                           "refinancing": refi, "drill": drill(_("Unassigned e-bodas"), dims[:3] if not product_group_id else dims[:2])},
            "unassigned_rows": rows,
            "on_contract": {"value": on_contract, "pct": self._pct(on_contract, total) if total and on_contract is not None else None,
                            "drill": drill(_("Vehicles on contract"), [d for d in dims if "on_contract" in d])},
        }


class GhLicenceReminder(models.AbstractModel):
    _name = "gh.licence.reminder"
    _description = "Green Hub licence expiry reminders (R18)"

    @api.model
    def _cron_licence_reminders(self):
        """One to-do per rider whose licence ends within the notice window (spec R18).

        Only riders on a running/paused contract; assigned to the rider's responsible
        user; never duplicated while an open reminder exists.
        """
        config = self.env["gh.dashboard.config"]._get_config()
        today = fields.Date.context_today(self)
        limit = today + timedelta(days=config.licence_notice_days)
        contracts = self.env["rider.contract"].sudo().search([("state", "in", ACTIVE_STATES)])
        riders = contracts.mapped("rider_id").filtered(
            lambda r: r.license_end_date and today <= r.license_end_date <= limit and r.license_status != "no_license")
        todo = self.env.ref("mail.mail_activity_data_todo")
        model_id = self.env["ir.model"]._get_id("rider")
        Activity = self.env["mail.activity"].sudo()
        existing = set(Activity.search([("res_model", "=", "rider"), ("res_id", "in", riders.ids),
                                        ("summary", "=like", "Licence expires%")]).mapped("res_id"))
        created = Activity.browse()
        for rider in riders:
            if rider.id in existing:
                continue
            created |= Activity.create({
                "res_model_id": model_id, "res_id": rider.id, "activity_type_id": todo.id,
                "summary": _("Licence expires on %s", rider.license_end_date),
                "date_deadline": rider.license_end_date,
                "user_id": (rider.responsible_user or self.env.user).id,
            })
        return created
