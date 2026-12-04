/** @odoo-module **/

import { useService } from "@web/core/utils/hooks";
import { Component, onWillStart, onWillUnmount, useExternalListener, useState } from "@odoo/owl";
import { GhHelp, loadGuide } from "./gh_help";
import { fmtDate, fmtInt, fmtMoney, fmtPct, moneyParts, shortDate, signedPct, slotColor } from "./gh_common";
import { GhChart } from "./gh_chart";

/**
 * Shared behaviour for the four dashboards. A bare root div with
 * height:100% / overflow-y:auto (never Odoo's Layout, which broke scrolling
 * on the sister Nexus module); every number comes from gh.kpi.service and
 * every figure opens its records.
 */
export class GhDashboardBase extends Component {
    static props = ["*"];
    static components = { GhChart };
    method = "";
    /** Key of this dashboard in the guide, and the explainer for its hero figure. */
    guideKey = "";
    heroHelp = "";

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        Object.assign(this, { fmtDate, fmtInt, fmtMoney, fmtPct, moneyParts, shortDate, signedPct, slotColor });
        this.state = useState(Object.assign({
            data: null, loading: true, loadError: null, productGroupId: false, grain: "week",
            showCodes: false, showChecks: false, hints: this.hintsPref(), fresh: null,
            periodType: "month", refDate: false, dateFrom: false, dateTo: false,
            lossGrain: "month",  // round2-collections: GhDefaultsBlock loss chart toggle
        }, this.initialState()));
        onWillStart(() => Promise.all([this.load(), this.loadFreshness()]));
        this.setupHelp();
    }

    // ---- hover explainers (text from gh.kpi.service.get_guide, shared with the Guide page)
    hintsPref() {
        try {
            return window.localStorage.getItem("gh_dashboards.hints") !== "off";
        } catch {
            return true;
        }
    }

    setupHelp() {
        this.help = new GhHelp({}, () => (this.heroHelp ? [this.heroHelp] : []));
        this.help.enabled = this.state.hints;
        // never block the dashboard on its documentation
        loadGuide(this.orm).then((guide) => {
            for (const entry of guide.entries) {
                this.help.byKey[entry.key] = entry;
            }
        }).catch((err) => console.error("Green Hub guide failed to load", err));
        useExternalListener(document, "mouseover", this.help.onOver);
        useExternalListener(document, "mousedown", this.help.hide, { capture: true });
        useExternalListener(document, "scroll", this.help.hide, { capture: true });
        onWillUnmount(() => this.help.destroy());
    }

    toggleHints() {
        this.state.hints = !this.state.hints;
        this.help.enabled = this.state.hints;
        this.help.hide();
        try {
            window.localStorage.setItem("gh_dashboards.hints", this.state.hints ? "on" : "off");
        } catch {
            // private browsing: the choice lasts for this page only
        }
    }

    openGuide(key) {
        this.action.doAction({ type: "ir.actions.client", tag: "gh_dashboards.guide", name: "Guide",
                               params: { dashboard: this.guideKey, key: key || false } });
    }

    initialState() {
        return {};
    }

    params() {
        return {};
    }

    async load() {
        this.state.loading = true;
        this.state.loadError = null;
        try {
            this.state.data = await this.orm.call("gh.kpi.service", this.method, [], this.params());
        } catch (err) {
            console.error(`Green Hub dashboard ${this.method} failed`, err);
            this.state.loadError = err?.data?.message || err?.message?.data?.message || err?.message || "Unknown error";
        } finally {
            this.state.loading = false;
        }
    }

    /** Date of the last payment in Odoo; never blocks or breaks the dashboard. */
    async loadFreshness() {
        try {
            this.state.fresh = await this.orm.call("gh.kpi.service", "get_data_freshness", []);
        } catch (err) {
            console.error("Green Hub data freshness failed", err);
        }
    }

    set(key, value) {
        this.state[key] = value;
        this.load();
    }

    get d() {
        return this.state.data;
    }

    ok(key) {
        return Boolean(this.d && this.d[key] && this.d[key].ok);
    }

    panelError(key) {
        const p = this.d && this.d[key];
        return p && p.ok === false && !["live_only", "no_data"].includes(p.error) ? p.error : false;
    }

    /** Message when the selected period has nothing recorded for this panel (render GhNoData). */
    noData(key) {
        const p = this.d && this.d[key];
        return p && p.ok === false && p.error === "no_data" ? p.message || "No data recorded for this period." : false;
    }

    // ---- shared period control (template greenhub_dashboards.GhPeriodBar)
    /** Spread into params(): the period every dashboard method accepts. */
    periodParams() {
        return { period_type: this.state.periodType, ref_date: this.state.refDate || false,
                 date_from: this.state.dateFrom || false, date_to: this.state.dateTo || false };
    }

    setPeriodType(type) {
        this.state.periodType = type;
        if (type !== "custom") {
            this.load();
        } else if (this.state.dateFrom && this.state.dateTo) {
            this.load();
        }
    }

    stepPeriod(ref) {
        if (ref) {
            this.state.refDate = ref;
            this.load();
        }
    }

    pickPeriodRef(ev) {
        this.state.refDate = ev.target.value || false;
        this.load();
    }

    pickPeriodRange(key, ev) {
        this.state[key] = ev.target.value || false;
        if (this.state.dateFrom && this.state.dateTo) {
            this.load();
        }
    }

    get checksFailed() {
        return (this.d?.checks || []).filter((c) => !c.ok);
    }

    check(code) {
        return (this.d?.checks || []).find((c) => c.code === code);
    }

    get readAt() {
        if (!this.d) {
            return "";
        }
        const t = new Date(`${this.d.computed_at.replace(" ", "T")}Z`);
        return t.toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
    }

    open(resModel, domain, name) {
        if (!domain) {
            return;
        }
        this.action.doAction({
            type: "ir.actions.act_window", name: name || resModel, res_model: resModel,
            views: [[false, "list"], [false, "form"]], domain, target: "current",
        });
    }

    /** Open the exact records behind a figure; see gh_drill.py for the kinds. */
    async drill(kind, args = {}) {
        const action = await this.orm.call("gh.kpi.service", "get_drill", [kind, args]);
        return this.action.doAction(action);
    }

    /** Run a drill spec sent by the server: { kind, args }. */
    go(spec) {
        if (spec && spec.kind) {
            return this.drill(spec.kind, spec.args || {});
        }
    }

    /** Odoo accounting report (P&L, General Ledger, ...) for the same dates as the figure. */
    report(key, dateFrom, dateTo, label) {
        return this.drill("report", { report: key, date_from: dateFrom || false, date_to: dateTo || false, label });
    }

    /** Download the active-contract list (xlsx) for the product filter; shared by Riders and Portfolio. */
    async downloadContractList(productGroupId) {
        const file = await this.orm.call("gh.kpi.service", "get_contract_list_xlsx", [],
                                         { product_group_id: productGroupId || false });
        const bytes = Uint8Array.from(atob(file.content), (c) => c.charCodeAt(0));
        const url = URL.createObjectURL(new Blob([bytes], { type: file.mimetype }));
        const link = Object.assign(document.createElement("a"), { href: url, download: file.filename });
        document.body.appendChild(link);
        link.click();
        link.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
        return file;
    }

    openAction(xmlid) {
        this.action.doAction(xmlid);
    }

    periodLabel(iso) {
        if (!iso) {
            return "";
        }
        const d = new Date(`${iso}T00:00:00`);
        return this.state.grain === "month"
            ? d.toLocaleDateString("en-GB", { month: "short" })
            : d.toLocaleDateString("en-GB", { day: "numeric", month: "short" });
    }

    variancePill(v, budget, actual) {
        if (!v || v.favourable === null || v.favourable === undefined) {
            if (budget !== null && budget !== undefined && (actual === null || actual === undefined)) {
                return { cls: "neu", text: "no actuals" };
            }
            return { cls: "neu", text: "no plan" };
        }
        const pct = v.pct === null || v.pct === undefined ? "n/a" : `${Math.abs(v.pct).toFixed(1)}%`;
        return v.favourable ? { cls: "fav", text: `▲ Fav ${pct}` } : { cls: "unf", text: `▼ Unfav ${pct}` };
    }

    // ---- round2-collections: shared defaults block (template greenhub_dashboards.GhDefaultsBlock)
    // Needs d.defaults, d.repossessions, d.default_trend, d.recovery from gh.kpi.service._default_block & co.
    dbLossItems(dateFrom, dateTo, label) {
        return this.drill("ledger", { account_ids: this.d.defaults.loss_account_ids, date_from: dateFrom, date_to: dateTo, label });
    }

    dbArrearsAt(grain, end, label) {
        return this.drill("snapshots", { period_type: grain, period_end: end, is_active: true, arrears: true,
                                         product_group_id: this.state.productGroupId || false, label });
    }

    get dbLossChart() {
        const m = this.d.defaults.monthly;
        return { labels: m.map((r) => r.month), h: 200, yFmt: (v) => this.fmtMoney(v), tipFmt: (v) => this.fmtInt(v),
                 topLabels: m.map((r) => (r.loss_pct !== null ? r.loss_pct.toFixed(1) + "%" : "")),
                 series: [{ name: "Default loss", values: m.map((r) => r.loss || 0), color: "--gh-red" }],
                 onClick: (i) => this.dbLossItems(m[i].from, m[i].to, `Default losses · ${m[i].month}`) };
    }

    get dbWeeklyLossChart() {
        const w = this.d.defaults.weekly;
        return { labels: w.map((r) => r.label), h: 200, yFmt: (v) => this.fmtMoney(v), tipFmt: (v) => this.fmtInt(v),
                 series: [{ name: "Default loss", values: w.map((r) => r.loss || 0), color: "--gh-red" }],
                 onClick: (i) => this.dbLossItems(w[i].from, w[i].to, `Default losses · week ending ${w[i].label}`) };
    }

    get dbTrendRows() {
        return this.d.default_trend.rows.slice(-6).reverse();
    }

    dbTrendChart(part) {
        const rows = this.d.default_trend.rows;
        const isNew = part === "new";
        return { labels: rows.map((r) => this.shortDate(r.end)), h: 160, yFmt: (v) => v.toFixed(0), tipFmt: (v) => v,
                 series: [{ name: isNew ? "New defaults in the month" : "In default at month end",
                            values: rows.map((r) => (isNew ? r.new : r.outstanding)), color: isNew ? "--gh-red" : "--gh-slate" }],
                 onClick: (i) => (isNew
                     ? this.drill("new_defaults", { date_from: rows[i].start, date_to: rows[i].end, label: "New defaults in the month" })
                     : this.drill("snapshots", { period_type: "month", period_end: rows[i].end, in_default: true,
                                                 label: "In default at month end" })) };
    }

    // ---- round2-collections: currency line (template greenhub_dashboards.GhFxLine)
    fmtRate(v) {
        return v === null || v === undefined ? "—" : v.toLocaleString("en-US", { maximumFractionDigits: 2 });
    }
}
