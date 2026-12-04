# Drill-through map

Rule: every figure on the four dashboards opens the records it was computed
from, so the list adds up to the number clicked. Figures taken from the general
ledger also offer the matching Odoo accounting report for the same dates
(Enterprise `account_reports`; without it the link falls back to posted journal
items).

Mechanics: `gh.kpi.service.get_drill(kind, args)` (models/gh_drill.py) rebuilds
the record set and returns a window action. Budget payloads carry ready-made
`{kind, args}` specs; the other dashboards build them in JS. Charts take an
`onClick(index, series)` in their config; the tooltip says "Click to open the
records". Dotted underline = a sub-figure with its own drill. `↗` chips = Odoo
accounting reports.

| Drill kind | Opens | Used by |
|---|---|---|
| `report` | Odoo P&L, General Ledger, Balance Sheet, Aged Receivable with the figure's dates (`ignore_session`, custom range) | Budget hero, P&L panel, financial tiles, revenue chart, outlook; Portfolio/Collections default losses |
| `pl_cell` | Odoo's own audit of a P&L report cell: exactly what clicking that figure in Accounting › Reporting › Profit and Loss opens | Every P&L actual (month and period), financial tiles, hero, revenue bars, EBITDA YTD |
| `report` + budget | Odoo P&L (the configured variant) with the dashboard's Odoo budget switched on | Every P&L budget figure, outlook forecast + approved budget, budgets table |
| `ledger` | Posted journal items on ledger accounts picked in settings, grouped by account | Default losses (YTD, monthly bars, average, B10), lender principal and interest |
| `payments` / `logs_unmatched` | Odoo customer payments (all, matched, unmatched) and GreenHub logs with or without an Odoo payment (matched on payment reference) | Logs-vs-payments panel |
| `budget` / `budget_entries` / `budget_report` | Odoo analytic budget form, Odoo's own achieved entries of a budget line, Odoo's budget analysis | Analytic budgets panel |
| `targets` | Operational target lines (riders, fleet, collections, default-loss limit) | Ops plans (B06–B10), C06 and category targets |
| `snapshots` | Contract snapshot rows for one period end (arrears, risk, PAR, due, collected per contract) | Arrears and average-arrears trends, risk trend (per category), default trend, recovery table, collection-rate trend |
| `kpi_snapshots` | Stored KPI values for one period, optionally only some dimensions (`dim_keys`) | Unassigned e-bodas over time; Riders fleet tiles and unassigned-by-product cells for a past period (vehicle lists are not snapshotted) |
| `growth` | Riders in opening / first-time / returning / exits / closing / retained for a period | Growth table cells and bars, retention chart and tiles, gender-age trend |
| `first_time_range` | First-time riders across the budget period | B08 |
| `receipts` | Successful inbound payment logs, filterable by category, product group, instalment-only | C01 sub-figures (late fees, deposits), C03, C07, C08 numerator, by-model collected, monthly bars, financing cash |
| `dues` | Payment schedule lines due, filterable (lease-only, active, open, paid, product group) | C02, compliance %, C08 denominator, by-model due, forecast bars |
| `month_contracts` | Contracts in a month's collection rate | C08, C09 |
| `available_vehicles` | Bikes counted as available | C09 sub-figure |
| `fleet_cell` | Vehicles in a vehicle-distribution row, column or cell (`row_key` for the "Model not in a product group" and "No model set" rows) | Matrix rows, totals, B09 |
| `contracts` | Live portfolio rows matching flags | B07, late-fee sub-figure on P02 |
| `rate` (part = contracts / receipts / dues) | The contracts in the selected period's collection rate, their instalment receipts and instalments due (round 2) | C08, C09 |
| `charges` | Odoo customer payments carrying a mobile-money charge, with gross, net and charge columns (round 2) | Logs vs payments: "MTN / mobile-money charges" |
| `new_defaults` | Contracts that entered default (default-tracking log) in the dates (round 2) | Default rate trend (new), shared defaults block |

Round 2 (Collections): the lease figure (C01 and the Lease row) is net of late fees. Its drill opens the
lease receipts (gross); the lines under it open the gross receipts and the late-fee reconciliations
(`late_fees`), and gross − late fees = the figure. The lender table opens journal items per account and
month (`ledger`, side debit).

Figures that stay non-clickable on purpose: percentages that are pure ratios of
two clickable figures shown next to them (shares, Var %, performance %), and
the weekly-average retention (an average of the retention column; each point
of that chart is clickable).

Riders round 2 (Dec 2026): live unassigned-by-product cells, licence groups, accidents, incidents (tiles and
every trend bar), new customers, returning riders and exits open the record ids they were counted from
(window action on a domain). "Download contract list" builds its rows with the same code as the Portfolio
tiles, so its totals equal them (tests/test_riders_round2.py).
