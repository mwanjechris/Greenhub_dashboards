/** @odoo-module **/

import { registry } from "@web/core/registry";
import { GhDashboardBase } from "../components/gh_base";
import { PAR_COLORS, RISK_COLORS, RISK_INK } from "../components/gh_common";

/** Portfolio Health & Credit Risk (spec 5.2, mockup tab 2). */
export class PortfolioDashboard extends GhDashboardBase {
    static template = "greenhub_dashboards.PortfolioDashboard";
    method = "get_portfolio_dashboard";
    guideKey = "portfolio";
    heroHelp = "P02";

    initialState() {
        return { asOf: false, year: false, range: "26w", lossGrain: "month" };
    }

    params() {
        return { product_group_id: this.state.productGroupId || false, grain: this.state.grain,
                 as_of: this.state.asOf || false, year: this.state.year || false, range_key: this.state.range };
    }

    onAsOf(ev) {
        this.set("asOf", ev.target.value || false);
    }

    riskColor(key) {
        return `var(${RISK_COLORS[key]})`;
    }

    parColor(key) {
        return `var(${PAR_COLORS[key]})`;
    }

    get riskBar() {
        return { cats: this.d.core.risk.map((r) => ({ name: r.label, value: r.count, color: RISK_COLORS[r.key], def: r.rule, ink: RISK_INK[r.key] })),
                 onClick: (i) => this.open("rider.contract", this.d.core.risk[i].domain, this.d.core.risk[i].label) };
    }

    get parBar() {
        return { cats: this.d.core.par.map((r) => ({ name: r.label, value: r.count, color: PAR_COLORS[r.key], def: r.rule,
                                                     ink: ["par7", "par14"].includes(r.key) ? "#16242B" : undefined })),
                 onClick: (i) => this.open("rider.contract", this.d.core.par[i].domain, this.d.core.par[i].label) };
    }

    get tr() {
        return this.ok("trends") ? this.d.trends : null;
    }

    get hasTrend() {
        return Boolean(this.tr && this.tr.periods.length >= 2);
    }

    get labels() {
        return this.tr.periods.map((p) => this.periodLabel(p));
    }

    get arrearsChart() {
        return { labels: this.labels, h: 180, yFmt: (v) => this.fmtMoney(v), tipFmt: (v) => this.fmtInt(v),
                 series: [{ name: "Total arrears", values: this.tr.arrears, color: "--gh-red" }],
                 onClick: (i) => this.arrearsAt(this.state.grain, this.tr.periods[i], "Contracts in arrears") };
    }

    get avgArrearsChart() {
        return { labels: this.labels, h: 180, yFmt: (v) => (v / 1000).toFixed(0) + "k", tipFmt: (v) => this.fmtInt(v),
                 series: [{ name: "Avg arrears / contract", values: this.tr.avg_arrears, color: "--gh-slate" }],
                 onClick: (i) => this.drill("snapshots", { period_type: this.state.grain, period_end: this.tr.periods[i], is_active: true,
                                                           product_group_id: this.state.productGroupId || false, label: "Active contracts" }) };
    }

    get riskTrend() {
        const keys = Object.keys(RISK_COLORS);
        return { labels: this.labels, h: 210,
                 cats: this.d.core.risk.map((r) => ({ name: r.label, color: RISK_COLORS[r.key] })),
                 data: this.tr.risk.map((row) => keys.map((k) => row[k] || 0)),
                 onClick: (i, j) => this.drill("snapshots", { period_type: this.state.grain, period_end: this.tr.periods[i], is_active: true,
                                                              risk_category: j === null ? false : keys[j],
                                                              product_group_id: this.state.productGroupId || false,
                                                              label: j === null ? "Active contracts" : this.d.core.risk[j].label }) };
    }

    arrearsAt(grain, end, label) {
        return this.drill("snapshots", { period_type: grain, period_end: end, is_active: true, arrears: true,
                                         product_group_id: this.state.productGroupId || false, label });
    }

    contracts(keys, label) {
        return this.drill("contracts", { keys, label, on: this.d.as_of, product_group_id: this.state.productGroupId || false });
    }

    get heroParts() {
        return this.moneyParts(this.d.core.total_arrears.value);
    }
}

registry.category("actions").add("gh_dashboards.portfolio", PortfolioDashboard);
