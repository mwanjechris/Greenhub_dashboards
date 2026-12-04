/** @odoo-module **/

import { registry } from "@web/core/registry";
import { GhDashboardBase } from "../components/gh_base";

/** Collections & Payments (spec 5.3, mockup tab 3). Cash received, not revenue. */
export class CollectionsDashboard extends GhDashboardBase {
    static template = "greenhub_dashboards.CollectionsDashboard";
    method = "get_collections_dashboard";
    guideKey = "collections";
    heroHelp = "C04";

    initialState() {
        return { currency: "company", rateView: "active" };
    }

    params() {
        // round2-collections (C4/C5): the shared period drives every panel
        return { ...this.periodParams(), product_group_id: this.state.productGroupId || false, grain: this.state.grain,
                 currency: this.state.currency };
    }

    get c() {
        return this.d.core;
    }

    get heroParts() {
        return this.moneyParts(this.c.total);
    }

    get periodTitle() {
        const p = this.d.period;
        return p.running ? `${p.label} to date (${p.elapsed_days} of ${p.days} days)` : p.label;
    }

    get proRataPct() {
        const p = this.d.period;
        return p.days ? Math.round((100 * p.elapsed_days) / p.days) : 100;
    }

    achievedWidth(cat) {
        return cat.target ? Math.max(2, Math.min(100, (100 * cat.actual) / cat.target)) : 0;
    }

    variance(v) {
        return v === null || v === undefined ? "—" : `${v >= 0 ? "▲" : "▼"} ${this.fmtInt(Math.abs(v))}`;
    }

    groupSlot(id) {
        const g = this.d.product_groups.find((x) => x.id === id);
        return g && g.slot ? (g.slot === "s4" ? "--s-4" : `--s-${g.slot}`) : "--gh-ink-soft";
    }

    groupName(id) {
        const g = this.d.product_groups.find((x) => x.id === id);
        return g ? g.name : "Not mapped";
    }

    get rateChart() {
        const t = this.d.rate_trend;
        const open = (i) => this.drill("snapshots", { period_type: this.state.grain, period_end: t.periods[i], is_active: true,
                                                      product_group_id: this.state.productGroupId || false,
                                                      label: "Due and collected per contract" });
        if (this.state.rateView === "active" && t.by_group && t.by_group.groups.length) {
            // round2-collections (C9): one line per product group, active-contract rate
            const g = t.by_group;
            return { labels: g.periods.map((p) => this.periodLabel(p)), h: 190, refLine: 100,
                     yFmt: (v) => v.toFixed(0) + "%", tipFmt: (v) => v.toFixed(1) + "%",
                     series: g.groups.map((x) => ({ name: x.name, values: x.active, color: this.groupSlot(x.id) })),
                     onClick: (i) => this.drill("snapshots", { period_type: this.state.grain, period_end: g.periods[i], is_active: true,
                                                               product_group_id: this.state.productGroupId || false,
                                                               label: "Due and collected per contract" }) };
        }
        return { labels: t.periods.map((p) => this.periodLabel(p)), h: 190, refLine: 100,
                 yFmt: (v) => v.toFixed(0) + "%", tipFmt: (v) => v.toFixed(1) + "%",
                 series: [{ name: "Active contracts", values: t.active, color: "--s-zembo" },
                          { name: "Entire fleet", values: t.fleet, color: "--s-niu", dash: true }],
                 onClick: open };
    }

    get rateLegend() {
        const t = this.d.rate_trend;
        if (this.state.rateView === "active" && t.by_group && t.by_group.groups.length) {
            return t.by_group.groups.map((x) => ({ name: x.name, color: `var(${this.groupSlot(x.id)})` }));
        }
        return [{ name: "Active contracts", color: "var(--s-zembo)" }, { name: "Entire fleet (dashed)", color: "var(--s-niu)" }];
    }

    get rateHasData() {
        const t = this.d.rate_trend;
        const n = this.state.rateView === "active" && t.by_group && t.by_group.groups.length ? t.by_group.periods.length : t.periods.length;
        return n >= 2;
    }

    get dueGroups() {
        const rows = this.d.monthly.rows;
        const ids = [];
        for (const r of rows) {
            for (const g of r.groups) {
                if (!ids.includes(g.id)) {
                    ids.push(g.id);
                }
            }
        }
        return ids;
    }

    get dueChart() {
        // round2-collections (C10): bars stacked by product group, due tick, % label
        const rows = this.d.monthly.rows;
        const ids = this.dueGroups;
        return { labels: rows.map((r) => r.month), h: 200, yFmt: (v) => this.fmtMoney(v), tipFmt: (v) => this.fmtInt(v),
                 targets: rows.map((r) => r.due), targetStyle: { name: "Due" }, stacked: true,
                 topLabels: rows.map((r) => (r.pct !== null ? r.pct.toFixed(0) + "%" : "")),
                 series: ids.map((id) => ({ name: this.groupName(id), color: this.groupSlot(id),
                                            values: rows.map((r) => (r.groups.find((g) => g.id === id) || { amount: 0 }).amount) })),
                 onClick: (i, j) => this.drill("receipts", { date_from: rows[i].from, date_to: rows[i].to, instalment_only: true,
                                                             product_group_id: this.state.productGroupId || false,
                                                             ...(j === null || j === undefined ? {} : { group_id: ids[j] }),
                                                             label: `Instalment receipts · ${rows[i].month}` +
                                                                 (j === null || j === undefined ? "" : ` · ${this.groupName(ids[j])}`) }) };
    }

    get forecastChart() {
        const w = this.d.forecast.weeks;
        return { labels: w.map((r) => r.week), h: 190, yFmt: (v) => this.fmtMoney(v), tipFmt: (v) => this.fmtInt(v),
                 series: [{ name: "Contractual", values: w.map((r) => r.contractual), color: "--s-zembo" },
                          { name: "Risk-adjusted", values: w.map((r) => r.risk_adjusted), color: "--s-niu" }],
                 onClick: (i) => this.drill("dues", { date_from: w[i].from, date_to: w[i].to, active_only: true, open_only: true,
                                                      product_group_id: this.state.productGroupId || false,
                                                      label: `Instalments due · week of ${w[i].week}` }) };
    }

    receipts(categories, label) {
        const p = this.c.period;
        return this.drill("receipts", { date_from: p.from, date_to: p.to, categories,
                                        product_group_id: this.state.productGroupId || false, label });
    }

    targets(dimKey, label) {
        const p = this.d.period;
        return this.drill("targets", { version_id: this.c.version_id || false, metrics: ["C05"], date_from: p.from,
                                       date_to: p.to, label, ...(dimKey ? { dim_keys: [dimKey] } : { dim_prefix: "category:" }) });
    }

    rate(part, label) {
        return this.drill("rate", { part, ...this.periodParams(), product_group_id: this.state.productGroupId || false, label });
    }

    async setTargets() {
        const action = await this.orm.call("gh.kpi.service", "action_collection_targets", [], this.periodParams());
        return this.action.doAction(action);
    }

    async importTargets() {
        const action = await this.orm.call("gh.kpi.service", "action_import_targets", [], { version_id: false });
        return this.action.doAction(action);
    }

    async openVersion() {
        if (this.c.version_id) {
            const action = await this.orm.call("gh.kpi.service", "action_target_version", [this.c.version_id]);
            return this.action.doAction(action);
        }
    }

    modelReceipts(groupId, label) {
        const m = this.d.by_model;
        return this.drill("receipts", { date_from: m.from, date_to: m.to, instalment_only: true,
                                        ...(groupId === null ? {} : { group_id: groupId }), label: `Instalment receipts · ${label}` });
    }

    modelDues(groupId, label) {
        const m = this.d.by_model;
        return this.drill("dues", { date_from: m.from, date_to: m.to, ...(groupId === null ? {} : { group_id: groupId }),
                                    label: `Due · ${label}` });
    }

    lenderCell(accountIds, month, label) {
        return this.drill("ledger", { account_ids: accountIds, date_from: month.from, date_to: month.to, side: "debit",
                                      label: `${label} · ${month.label}` });
    }

    goPortfolio() {
        this.action.doAction("Greenhub_dashboards.action_gh_portfolio_dashboard");
    }
}

registry.category("actions").add("gh_dashboards.collections", CollectionsDashboard);
