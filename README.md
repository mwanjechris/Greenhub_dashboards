<p align="center">
  <img src="static/description/icon.png" alt="Green Hub Dashboards" width="88"/>
</p>

<h1 align="center">Green Hub Dashboards</h1>

<p align="center">
  Directors' dashboards for Green Hub's e-boda lease-to-own business, built on Odoo 19.<br/>
  <b>Odoo computes the figures. The dashboards read them, explain them, and let you click through to the records.</b>
</p>

<p align="center">
  <img alt="Odoo 19" src="https://img.shields.io/badge/Odoo-19.0-714B67"/>
  <img alt="Version" src="https://img.shields.io/badge/module-19.0.1.5.2-1f4d3a"/>
  <img alt="Tests" src="https://img.shields.io/badge/tests-86%20passing-2e7d32"/>
  <img alt="License" src="https://img.shields.io/badge/license-LGPL--3-blue"/>
</p>

---

## Contents

- [What it is](#what-it-is)
- [The four dashboards](#the-four-dashboards)
- [How it works](#how-it-works)
- [Built on Odoo accounting, never instead of it](#built-on-odoo-accounting-never-instead-of-it)
- [Installation](#installation)
- [Configuration](#configuration)
- [Access control](#access-control)
- [Scheduled jobs](#scheduled-jobs)
- [Development and tests](#development-and-tests)
- [Upgrading](#upgrading)
- [Repository layout](#repository-layout)
- [Further documentation](#further-documentation)

---

## What it is

An Odoo 19 add-on that turns Green Hub's riders, contracts, instalment schedules, fleet, payments
and accounting into four management dashboards. Every figure:

- is **computed on the server** from Odoo records, never typed in;
- **opens the records behind it** when clicked (contracts, receipts, journal items, Odoo's own reports);
- has a **Guide entry** saying what it means, how it is calculated and where the data comes from;
- follows **one shared period control**: week, month, quarter, year or a custom range, any period in the
  past. A past period with nothing recorded says *"No data recorded for this period"* instead of
  showing today's numbers.

## The four dashboards

| Dashboard | For | Highlights |
|---|---|---|
| **Riders & Customers** | Growth and the fleet | Active riders, gender and age, referral sources, customer growth with net %, vehicle distribution by product group, unassigned e-bodas (new vs re-financing, % of fleet), licence groups (valid, expired, learner's permit, no licence, missing), accidents and incidents, contract list download |
| **Portfolio & Credit Risk** | Credit quality | Total arrears, rider credit, risk categories in UGX bands, PAR by days past due, defaults and losses (rate, new vs outstanding, residual balances), repossession to refinancing, arrears recovery, weekly history from snapshots |
| **Collections & Payments** | Cash | Cash collected by category against targets (period and pro-rata), lease collections net of late fees, active-contract and entire-fleet collection rates per product, GreenHub payment logs reconciled with Odoo payments (with MTN charges), lender repayments over 12 months, 8-week cash forecast |
| **Budget & Performance** | Finance and the board | Odoo's Profit and Loss against Odoo budgets, EBITDA, budget against actual per budget line (with Excel upload), operational KPIs against approved targets, analytic budgets, year-end outlook |

Money figures on Portfolio, Collections and Budget can be shown in the lender currency (USD) at
Odoo's own exchange rate for the last day of the period; the rate and its date are printed beside the
switch.

## How it works

```mermaid
flowchart LR
    subgraph Odoo["Odoo 19 (source of truth)"]
        A[greenhub app<br/>riders, contracts,<br/>schedules, payment logs]
        B[Fleet]
        C[Accounting<br/>P&L engine, budgets,<br/>journal items, payments]
    end
    subgraph Module["Greenhub_dashboards"]
        S[gh.kpi.service<br/>server-side KPIs]
        H[(Weekly and month-end<br/>snapshots)]
        G[Guide entries]
    end
    UI[OWL dashboards<br/>in the browser]

    A --> S
    B --> S
    C --> S
    S --> H
    H --> S
    S -- JSON payload --> UI
    G --> UI
    UI -- click a figure --> D[Odoo list, form<br/>or report]
```

- **`gh.kpi.service`** (an abstract model) computes each dashboard in one call. Each panel runs in its
  own savepoint, so a failing panel shows its own error while the rest of the page loads.
- **Snapshots** (`gh.kpi.snapshot`, `gh.contract.snapshot`) store point-in-time figures every week and
  month end: arrears, risk, active contracts, fleet. Odoo keeps only today's state of an instalment, so
  history comes from these recordings and is never deleted.
- **The browser only displays.** Dashboards are OWL components; all calculation and all access checks
  are in Python.

## Built on Odoo accounting, never instead of it

> **Rule:** the dashboards must never disagree with finance's reports. No accounting model, view or
> method is overridden; no journal entry, payment or reconciliation is created or changed.

| Figure | Read from |
|---|---|
| P&L, Revenue, EBITDA, Net profit | Odoo's P&L report engine (standard report, or the "GreenHub P&L (EBITDA)" variant) |
| Budget | Odoo report budgets (`account.report.budget`) |
| Budget lines: actual | Posted journal items per account |
| Default losses, lender repayments | Posted journal items on accounts picked in settings |
| Late fees inside receipts | Odoo reconciliations with penalty invoices |
| USD figures | Odoo exchange rates (`res.currency._convert`) |

The only things written into Odoo's accounting setup are a **copy** of the P&L report with an EBITDA
line (the standard P&L is untouched) and **budget items uploaded by a Dashboard Manager** into Odoo's
own budget model, with Odoo's sign convention.

The full, source-checked audit is in **[docs/ODOO_COMPATIBILITY_AUDIT.md](docs/ODOO_COMPATIBILITY_AUDIT.md)**.

## Installation

**Requires** Odoo 19 with Enterprise (`account_reports`, `account_budget`), plus the client's
`greenhub` module. Python: `openpyxl` and `xlsxwriter` (both ship with Odoo's requirements).

```text
depends: greenhub, fleet, account, account_reports, account_budget, mail
```

1. Put the `Greenhub_dashboards` folder on the addons path.
2. Install it explicitly (it never auto-installs, because the Green Hub server hosts several tenants):

   ```bash
   odoo-bin -c <config> -d <database> -i Greenhub_dashboards --stop-after-init
   ```

3. Restart the Odoo service so the new assets are served, then hard-refresh the browser.

On install the module creates its default settings and mapping rules, and the "GreenHub P&L (EBITDA)"
report variant for each company.

## Configuration

Green Hub Dashboards › **Configuration** (Dashboard Managers):

| Menu | Purpose |
|---|---|
| Dashboard settings | Risk bands (UGX), PAR limits, default scope, licence notice days, lender currency, P&L report and budgets, ledger accounts (write-off, loans, interest, depreciation add-back, lease principal), incident service types |
| Product groups | Which vehicle models form Zembo, iQube, NIU, etc., with the standard weekly instalment |
| Vehicle category rules / Payment category rules / Exit types | How fleet states, receipts and contract closures are grouped on the dashboards |
| Operational target versions / Import targets | Monthly targets, approved before they count (also via **Set targets** on Collections) |
| Upload budget (Excel) | Template download and upload of an Odoo budget, one row per account, one column per month |
| KPI snapshots / History backfill | Recorded history and the backfill tool |

> Before go-live, have finance review **Dashboard settings › Ledgers**. The suggestion buttons pick
> accounts by name, which needs a human check on each chart of accounts.

## Access control

| Group | Gives |
|---|---|
| Riders & Customers: *Can open the dashboard* | Riders dashboard, contract list download |
| Portfolio & Credit Risk: *Can open the dashboard* | Portfolio dashboard, contract list download |
| Collections & Payments: *Can open the dashboard* | Collections dashboard |
| Budget & Performance: *Can open the dashboard* | Budget dashboard |
| **Dashboard Manager** | All four, plus configuration, target approval, budget upload, backfill |

Menus are hidden by group, and **every dashboard's server method checks the group again**, so a direct
link does not get round it. Figures are computed with superuser rights, so a dashboard group is what
grants visibility of that dashboard's figures (including P&L on Budget). Clicking through to records
applies the user's own Odoo rights.

## Scheduled jobs

| Job | Does |
|---|---|
| Green Hub Dashboards: weekly KPI snapshot | Records the week (and month end) of KPIs and contract states |
| Green Hub Dashboards: licence expiry reminders | One to-do per rider whose licence ends within the notice window, for the rider's responsible user |

Both are `noupdate`: once an administrator switches a job off, module upgrades leave it off.
On test databases keep them off.

## Development and tests

86 tests: server tests (KPIs, accounting equality with Odoo's reports, drill-through, migrations,
access) and browser tests (each dashboard renders, controls work, full width at 1920 px).

```bash
# Clear cached asset bundles first, so browser tests load the current JS
psql -d <test_db> -c "delete from ir_attachment where url like '/web/assets/%'"

odoo-bin --addons-path=<odoo>/addons,<enterprise>,<parent of this repo>,<greenhub module path> \
  -d <test_db> -u Greenhub_dashboards \
  --test-enable --test-tags=/Greenhub_dashboards \
  --stop-after-init --log-level=test
```

Conventions:

- Every KPI shown on a dashboard has a Guide entry in `models/gh_guide.py`; `tests/test_guide.py`
  enforces it (no missing or duplicate keys).
- New money figures that should follow the USD switch must be added to the converter of their
  dashboard (`MONEY_KEYS`, `BUDGET_MONEY_KEYS`, or `_portfolio_fx`).
- Never compute a financial figure yourself when Odoo's report engine or ledger can give it.

## Upgrading

```bash
odoo-bin -c <config> -d <database> -u Greenhub_dashboards --stop-after-init --max-cron-threads=0
```

Then restart the service and hard-refresh browsers. Data migrations run **only when the version in
`__manifest__.py` changes**; each release puts its scripts in `migrations/<version>/`.

| Version | Main changes |
|---|---|
| 19.0.1.5.2 | Collections round 2 (period bar, net lease, gross payments + MTN charges, 12-month lender panel, Set targets, rates per product), USD on Portfolio and Budget, full-width layout, access hardening |
| 19.0.1.5.1 | Riders round 2 (vehicle groups, unassigned by product, licence groups, accidents vs incidents, contract list) |
| 19.0.1.5.0 | Portfolio risk rules in UGX, shared period control, access per dashboard, budget lines with Excel upload |
| 19.0.1.4.0 | Client feedback batch 1 |

## Repository layout

```text
Greenhub_dashboards/
├── __manifest__.py           module definition, asset list
├── models/                   KPI services, snapshots, settings, targets, budget upload, guide
├── views/                    menus, settings and wizard forms, rider form extension
├── security/                 groups per dashboard, access rights, company rules
├── data/                     default settings and rules, scheduled jobs
├── migrations/<version>/     data migrations per release
├── static/src/dashboards/    one OWL dashboard per file (+ shared CSS)
├── static/src/components/    shared base class, charts, period bar, defaults block, help
├── tests/                    server and browser tests
├── tools/                    local test data helpers
└── docs/                     accounting alignment, compatibility audit, drill-through, build vs spec
```

## Further documentation

| Document | What it covers |
|---|---|
| [docs/ODOO_COMPATIBILITY_AUDIT.md](docs/ODOO_COMPATIBILITY_AUDIT.md) | Audit of compatibility with Odoo's accounting, access control and JS risks |
| [docs/ACCOUNTING_ALIGNMENT.md](docs/ACCOUNTING_ALIGNMENT.md) | Where every financial figure comes from in Odoo |
| [docs/DRILL_THROUGH.md](docs/DRILL_THROUGH.md) | What each click opens |
| [docs/BUILD_VS_SPEC.md](docs/BUILD_VS_SPEC.md) | Specification items against what is built |

---

<p align="center"><sub>Built by <a href="https://www.techthings.it">Tech Things</a> for Green Hub · LGPL-3</sub></p>
