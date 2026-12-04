# Odoo compatibility and quality audit

| | |
|---|---|
| Date | 4 December 2026 |
| Module version | 19.0.1.5.2 (audit fixes in commit `c4eabff`) |
| Odoo | 19.0 Community + Enterprise (`account_reports`, `account_budget`) |
| Scope | Every model, migration, security file, data file and dashboard script in this module, with the accounting code read in full and checked against the Odoo 19 source |
| Result | **No conflict with Odoo's accounting.** Two access gaps and one upgrade gap found and fixed. Recommendations listed at the end. |

The rule this module follows (see also [ACCOUNTING_ALIGNMENT.md](ACCOUNTING_ALIGNMENT.md)):
**Odoo computes every financial figure. The dashboards read and display them; they never replace,
override or re-post accounting.**

---

## 1. Does the module replace or override Odoo accounting logic?

**No.** Checked as follows.

| Check | Finding |
|---|---|
| Inherited Odoo models | Only one model the module does not own is extended: `rider` (from the client's `greenhub` module) gains one field, `gh_permit_type`. No `account.*` model is inherited. |
| Overridden methods | `create` / `write` / `unlink` are overridden only on the module's own models (`gh.dashboard.config`, `gh.kpi.target.version`, `gh.kpi.target`). No accounting method (`_post`, `action_post`, reconciliation, payment, tax, report engine) is overridden. |
| Inherited views | Only the rider form (one field) and the module's own settings and product-group forms. No accounting view is changed. |
| Journal entries, payments, reconciliations | Never created, edited, posted, cancelled or reconciled. They are only read: `account.move.line`, `account.payment`, `account.partial.reconcile`. |
| Raw SQL | One parameterised, read-only query on Odoo's change tracking (`mail_tracking_value`) to rebuild past contract states. No SQL writes. |
| Currency | Conversion only through Odoo's `res.currency._convert` and Odoo's own rates. No rate is stored or invented; with no Odoo rate the USD switch is hidden (never 1:1). |

### Where figures come from

| Figure | Odoo source | Method |
|---|---|---|
| P&L lines, Revenue, Gross profit, EBITDA, Net profit | Odoo's P&L report engine (`account.report._get_lines`) | `gh_accounting.py` `_pl_read` |
| Budget column, outlook | Odoo report budgets (`account.report.budget`) through the same report engine | `_pl_read` with `budgets` option |
| Budget lines: actual | Posted `account.move.line` per account, same filter as the General Ledger | `gh_budget_lines.py` `_ledger_by_account` |
| Default losses, lender repayments, interest | Posted `account.move.line` on accounts picked in settings | `_ledger_sum`, `_financing` |
| Late fees inside receipts | Odoo reconciliations (`account.partial.reconcile`) between the receipt's payment and penalty invoices | `_late_fee_settlements` |
| Odoo payments, MTN charges | `account.payment.amount` (gross) and `amount_company_currency_signed` (bank side) | `_logs_vs_payments` |
| Analytic budgets | Odoo Budgets app (`budget.analytic`), planned / achieved / theoretical as Odoo computes them | `analytic_budgets` |

Clicking an accounting figure opens Odoo's own report, journal items or audit, so finance can always
check the number in Odoo itself.

---

## 2. Where the module writes into Odoo's accounting setup

Only two places. Both use Odoo's own features and leave standard records untouched.

1. **"GreenHub P&L (EBITDA)" report variant.** Created once on install (`post_init_hook`) and by a
   settings button. It is a *copy* of Odoo's Profit and Loss with two extra lines (depreciation
   add-back and EBITDA), stored under its own xmlid with `noupdate`. **Odoo's standard P&L is not
   modified.** Finance sees it in Accounting › Reporting › Profit and Loss (variant selector) and can
   edit or delete it there.
2. **Budget upload (Excel).** Creates or replaces items in Odoo's own budget model
   (`account.report.budget` / `account.report.budget.item`). Dashboard Managers only.
   - Sign convention verified against Odoo 19 (`account_reports/models/account_report.py`, around line
     2289): Odoo reads a positive item amount as a debit and a negative one as a credit. The upload
     stores income as negative and costs as positive, exactly as Odoo's own budget editor does, so the
     uploaded budget shows correctly in Odoo's P&L budget column.
   - "Replace" removes only that budget's items for the chosen year, never other budgets.

Everything else the module saves lives in its own `gh.*` models (settings, snapshots, targets,
mapping rules).

---

## 3. Points to watch (not conflicts)

| # | Point | Why it matters | What to do |
|---|---|---|---|
| W1 | **MTN charges line** relies on the charge being booked inside the payment (bank side net, charge to an expense). Odoo 19 computes `amount_company_currency_signed` from the payment's bank (liquidity) line (`account/models/account_payment.py`, `_compute_amount_company_currency_signed`). | If finance or a payment integration books the charge as a separate entry, the line shows 0. | Re-check the line after live moves to Odoo 19. |
| W2 | **Principal repaid** = all debits on the loan accounts in the period. | A correcting entry posted to a loan account counts as a repayment. | Finance keeps corrections off loan accounts, or tells us to exclude a journal. |
| W3 | **Settings filled by account name** (loan, depreciation, write-off). The 19.0.1.5.2 migration adds sibling loan accounts only when their name contains "loan" or "financ" (an earlier, wider rule pulled VAT, PAYE and NSSF accounts into the lender panel on the test site; fixed and cleaned). | A name-based guess can be wrong on a different chart of accounts. | Finance reviews Dashboard settings › Ledgers before go-live. |
| W4 | The Budget dashboard uses internal functions of Odoo's report engine (`_get_lines`, `_get_model_info_from_id`, `_parse_line_id`). | These can change between Odoo versions. | `tests/test_accounting.py` compares the dashboard with Odoo's report line by line; run the suite on every Odoo upgrade. |
| W5 | The **"Excl. principal"** revenue view is a dashboard-only view (off by default, labelled). | It is the one figure that is not exactly Odoo's P&L. | Keep the default "As Odoo P&L" for anything shown to finance or the board. |

---

## 4. Access control

### Groups

| Group | Opens |
|---|---|
| Riders & Customers › Can open the dashboard | Riders dashboard, contract list download |
| Portfolio & Credit Risk › Can open the dashboard | Portfolio dashboard, contract list download |
| Collections & Payments › Can open the dashboard | Collections dashboard |
| Budget & Performance › Can open the dashboard | Budget dashboard |
| Dashboard Manager | All four, plus settings, target approval, budget upload, history backfill |

Each dashboard group implies the base "Dashboard User" group (Guide, drill-through). Menus are hidden
by group, **and every dashboard's server method refuses a user without that dashboard's group**
(`gh.kpi.service._check_access`), so opening the URL directly does not get round it. Portal and public
users have none of these groups and are refused.

Wizards (target import, budget upload, backfill) are Manager-only in `ir.model.access.csv`. Users have
read-only access to the module's settings and rules.

### Fixed in this audit (commit `c4eabff`)

| Issue | Fix | Test |
|---|---|---|
| `gh.history.service.comparison_csv` was a public method on an abstract model: any logged-in user, portal included, could call it over RPC and receive KPI figures read with superuser rights. | Made private (`_comparison_csv`); only the Manager-only backfill wizard calls it. | `test_access_per_dashboard` |
| The contract list download (per-contract arrears, late fees, credit) only needed the base group. | Needs the Riders or Portfolio group. | `test_access_per_dashboard` |
| Scheduled jobs were not `noupdate`: every module upgrade switched them back on, even after an admin turned them off. That is how a test upgrade created 15 licence to-dos. | `data/cron.xml` is `noupdate="1"`. Verified on the test site: jobs stayed off through an upgrade. | Deploy check |

### Known, accepted

- **Figures are computed with superuser rights.** A member of a dashboard group sees that dashboard's
  figures (including P&L on Budget) even without accounting rights. This is intended: the dashboard
  groups are what grant that visibility, so assign them deliberately.
- **Drill-through is checked against the base group only.** A user of one dashboard can request the
  drill links behind another dashboard's figures. Opening the records still uses the user's own Odoo
  rights, so someone without accounting rights cannot see journal items. Locking each drill kind to its
  dashboard is a possible hardening step.

---

## 5. Dashboards built in JavaScript (OWL): risks and mitigations

All figures are computed in Python on the server; the browser only displays them. Security therefore
rests on the server-side checks above, not on what the screen hides.

| Risk | Mitigation in place | Further option |
|---|---|---|
| An Odoo upgrade changes web-client internals and breaks a screen | Browser tests (`test_dashboards_ui`, `test_riders_ui`, wide-screen tests) in the 86-test suite | Run the suite before every Odoo upgrade |
| Browsers keep old asset files after an update (seen once as "Unknown field") | Assets regenerated on deploy | Hard refresh after each release; mention in release notes |
| One error blanks a whole dashboard | Each panel is computed in its own savepoint and fails alone, with its error shown on that panel | — |
| Every page load recomputes all figures, on a server shared with other tenants | Point-in-time history is read from stored weekly snapshots | Cache payloads for a few minutes, or load panels on demand |
| Payloads carry record ids for drill-through | Ids only; opening records applies the user's Odoo rights | — |
| User-entered names (products, accounts) rendered in chart tooltips | All tooltip text is HTML-escaped (`gh_chart.js` `esc`) | — |

---

## 6. Other quality notes

- **Licence reminders** (scheduled job): a to-do per rider whose licence ends within the notice
  window, assigned to the rider's responsible user. Riders with no responsible user fall back to the
  job's own user (Administrator), and each to-do sends an assignment email. Decide before go-live
  whether those riders are skipped or go to a named person.
- **Tests:** 86 tests (server and browser) pass on 19.0.1.5.2. Accounting tests post real journal
  entries and report budgets and assert the dashboard equals Odoo's report.
- **Migrations** run only when the version changes; each round of changes ships in its own version
  folder under `migrations/`.
