"""The dashboards' own documentation: one explainer per card, plus the guide page.

One source for both uses. The hover explainer on a card and the Guide menu read
the same entries from ``get_guide``, so they can never disagree. Thresholds are
read from the live settings, so the text always states the rule in force.

Keys: a KPI code (R01, P11, C08, B05 ...), or a named key for a card or control
that has no code in the specification (P22A, LOGS, B_PL, "F:as of" ...).
tests/test_guide.py fails when a card on a dashboard has no entry here.
"""
from odoo import _, api, fields, models


class GhKpiServiceGuide(models.AbstractModel):
    _inherit = "gh.kpi.service"

    # ------------------------------------------------------------------ live settings
    def _guide_settings(self):
        config = self.env["gh.dashboard.config"]._get_config()
        lim = config._band_limits()
        if config.risk_band_basis == "instalments":
            basis = _("multiples of the contract's own weekly instalment")
            bands = [f"{v:g}×" for v in lim]
        else:
            basis = _("fixed amounts in the company currency")
            bands = [f"{v:,.0f}" for v in lim]
        return {
            "youth": config.youth_age_limit,
            "notice": config.licence_notice_days,
            "accident_days": config.accident_window_days,
            "referral_weeks": config.referral_window_weeks,
            "exclude_test": config.exclude_test_vehicles,
            "history_start": fields.Date.to_string(config.history_start),
            "basis": basis,
            "bands": bands,
            "par_1": config.par_1, "par_1n": config.par_1 + 1,
            "par_2": config.par_2, "par_2n": config.par_2 + 1,
            "par_3": config.par_3, "par_3n": config.par_3 + 1,
            "default_scope": dict(config._fields["default_scope"]._description_selection(self.env))[config.default_scope],
            "forecast_weeks": config.forecast_weeks,
            "rate_weeks": config.rate_window_weeks,
            "loss_accounts": ", ".join(config.default_loss_account_ids.mapped("display_name")) or _("not chosen yet"),
            "loan_accounts": ", ".join(config.loan_account_ids.mapped("display_name")) or _("not chosen yet"),
            "interest_accounts": ", ".join(config.loan_interest_account_ids.mapped("display_name")) or _("not chosen yet"),
            "pl_report": config._pl_report().display_name if config._pl_report() else _("Odoo's standard Profit and Loss"),
        }

    # ------------------------------------------------------------------ entries
    def _guide_entries(self, s):
        """Every explainer. ``s`` = the live settings from _guide_settings."""
        E = []

        def add(key, dash, title, what, how, source, click="", note="", code=None):
            E.append({"key": key, "code": code if code is not None else key, "dash": dash, "title": title,
                      "what": what, "how": how, "source": source, "click": click, "note": note})

        # ---------------------------------------------------------- Riders & Customers
        add("R01", "riders", _("Active riders"),
            _("How many different people are riding a Green Hub bike under a live contract."),
            _("Distinct riders who have at least one contract in the state Running or Paused. A rider with two live "
              "contracts is counted once. The line under the figure splits Running and Paused."),
            _("Contracts and their state, in the Green Hub app."),
            _("Opens the list of those riders."),
            _("Paused contracts count as active. The small line in the tile is the trend over the last 12 periods."))
        add("R02", "riders", _("Women"),
            _("How many active riders are women, and their share of all active riders."),
            _("Active riders (R01) whose gender on the rider record is Female. Share = women ÷ active riders."),
            _("Gender on the rider record."),
            _("Opens the women riders."),
            _("A rider with no gender recorded is in neither the Women nor the Men tile. They show as "
              "\"Unknown age or gender\" in the Gender and age table."))
        add("R03", "riders", _("Men"),
            _("How many active riders are men, and their share of all active riders."),
            _("Active riders (R01) whose gender on the rider record is Male. Share = men ÷ active riders."),
            _("Gender on the rider record."),
            _("Opens the men riders."))
        add("R04", "riders", _("Youth"),
            _("How many active riders are young people, the group most funders ask about."),
            _("Active riders younger than %(youth)s on the as-of date. Age is worked out from the date of birth, "
              "so it is right for past dates too.", youth=s["youth"]),
            _("Date of birth on the rider record. The age limit is in Dashboard settings."),
            _("Opens the youth riders."),
            _("A rider with no date of birth cannot be counted as youth. The tile says how many have none."))
        add("R05", "riders", _("Gender and age"),
            _("The active riders split into four groups: men and women, under and over the youth age."),
            _("Each active rider goes into exactly one row. Riders with no gender or no date of birth go into "
              "\"Unknown age or gender\". The rows must add up to Active riders; the tick under the table confirms it."),
            _("Gender and date of birth on the rider record."),
            _("Click a row to open the riders in it."))
        add("R06", "riders", _("Unassigned e-bodas"),
            _("Bikes that are ready but earning nothing because no rider has them."),
            _("Vehicles in the category Available, as a share of the whole fleet. \"New\" = the bike has never had a "
              "contract that started. \"Re-financing\" = it had a contract before and is waiting for the next rider."),
            _("Vehicle state and tags, sorted into categories by Configuration › Vehicle category rules."),
            _("Opens the available vehicles. The two links open the new and the re-financing ones."),
            _("Test bikes are left out of the fleet total when that option is on in Dashboard settings."))
        add("R07", "riders", _("On contract and vehicle distribution"),
            _("Where every bike in the fleet is: with a rider, available, in repair, sold, decommissioned and so on."),
            _("Each vehicle is placed in exactly one category by the vehicle category rules, read in order; the first "
              "rule that matches wins. The table shows product group by category. Every row and column adds up to "
              "the fleet, and the tick under the table confirms it. \"What each column means\" under the table lists "
              "the rules behind every column. \"No rule matched\" holds bikes no rule fits; the row \"Model not in a "
              "product group\" holds bikes whose model is not listed under any product group, and the row "
              "\"No model set\" holds bikes with no model on the vehicle record."),
            _("Vehicle state, vehicle tags, active contracts and the loaner-bike log."),
            _("Click a cell to open those vehicles, a row total for the product group, a column total for the category."),
            _("A warning here usually means a bike matches no rule, or a bike was left in the state Active after its "
              "contract was terminated. Fix the bike's state, or add a rule."))
        add("R08", "riders", _("Active riders by product"),
            _("Which product the active riders are on: Zembo, iQube, NIU and any group added later."),
            _("Each active rider is counted under the product group of their most recently started live contract. "
              "Share = riders in the group ÷ active riders. The rows must add up to Active riders."),
            _("The product on the contract, mapped to a group in Configuration › Product groups."),
            _("Click a row to open the contracts."),
            _("A row \"Product not mapped to a group\" means a contract uses a product that no group lists. "
              "Add the product to a group."))
        add("R09", "riders", _("Available by model"),
            _("Which bike models are sitting available."),
            _("The Available vehicles (R06) counted by vehicle model. Share = that model's available bikes ÷ whole fleet."),
            _("Vehicle model on the vehicle record."),
            _("Click a row to open those vehicles."))
        add("R10", "riders", _("Lifetime retention"),
            _("Of the riders Green Hub had at the start of its records, how many are still riding."),
            _("Take the riders who were active at the first week end on or after %(start)s. Lifetime retention = "
              "those still active at the latest week end ÷ that starting group. A rider who upgraded to a new contract "
              "is still retained.", start=s["history_start"]),
            _("Weekly contract snapshots. The start date is \"History start\" in Dashboard settings."),
            _("Opens the retained riders."))
        add("R11", "riders", _("Monthly retention"),
            _("Of the riders active at the end of last month, how many are still active at the end of this one."),
            _("Riders active at both month ends ÷ riders active at the earlier month end. Riders who joined during "
              "the month are not in the starting group, so new sign-ups cannot push the figure up."),
            _("Month-end contract snapshots."),
            _("Opens the retained riders."))
        add("R12", "riders", _("Weekly retention and its trend"),
            _("How well Green Hub keeps its riders from one period to the next, over time."),
            _("For each period: riders active at both ends ÷ riders active at the start. The tile is the plain "
              "average over the selected range; the chart shows each period."),
            _("Weekly or monthly contract snapshots, following the Trend filter."),
            _("Click a point on the chart to open the riders retained in that period."))
        add("R13", "riders", _("Customer growth"),
            _("How the number of active riders moved in each period, and why."),
            _("Opening riders + first-time riders + returning riders − exits = closing riders. First-time = never "
              "active in any earlier period. Returning = was active before, left, and came back. Exits are split into "
              "planned (completed or upgraded), default (repossessed) and other (voluntary return or no reason recorded). "
              "The Check column confirms the sum for every period. Net growth = (closing − opening) ÷ opening, "
              "shown for each period and, above the chart, for the whole selected range; it is negative when "
              "more riders left than joined."),
            _("Contract snapshots at each period end. Exit reasons come from Configuration › Exit types."),
            _("Click a bar or a number to open exactly those riders."),
            _("If many exits fall under \"other\", closure reasons are not being recorded on contracts or terminations."))
        add("R14", "riders", _("Referral sources"),
            _("How new riders heard about Green Hub."),
            _("Contracts that started in the last %(weeks)s weeks, grouped by the source on the rider record. "
              "Share = contracts from that source ÷ all contracts started in the window.", weeks=s["referral_weeks"]),
            _("The rider's Source (the same sources as Odoo marketing). The older \"How did you hear about us\" field "
              "is used when Source is empty. The window is in Dashboard settings."),
            _("Click a row to open the contracts."),
            _("\"Not recorded\" means neither field was filled when the rider was registered."))
        add("R15", "riders", _("Gender and age over time"),
            _("Whether the mix of men, women, youth and older riders is changing."),
            _("The Gender and age split (R05) at each period end, as shares of the active riders at that date. "
              "Riders with no gender or no date of birth are shown as \"Unknown age or gender\", so the shares use "
              "the same base as the current split. Age is taken at each date, so a rider moves group on their birthday."),
            _("Stored weekly and monthly snapshots."),
            _("Click a column to open the riders active at that date."),
            _("Kept for the whole portfolio only, so it is hidden when a product filter is on."))
        # round2-riders: R16-R18 rewritten for the period control, incidents (D7) and the licence groups (D8)
        add("R16", "riders", _("Unassigned e-bodas over time"),
            _("Whether the pile of idle bikes is growing or shrinking."),
            _("The Unassigned count (R06) at each period end, split into new and re-financing. The label on each bar "
              "and the tooltip give the count and its share of the fleet at that date."),
            _("Stored snapshots. Past dates use the vehicle's tracked state and today's tags, because Odoo does not "
              "keep a history of tags."),
            _("Click a bar to open the stored figures for that period."),
            _("With a product filter the bars use the per-group figures, stored from 4 Dec 2026 on; re-run the "
              "history backfill with Overwrite to fill earlier dates."))
        add("R17", "riders", _("Accidents"),
            _("How many accidents happened in the period, and how that compares with the bikes on the road."),
            _("Accident records dated inside the selected period. Rate = accidents ÷ bikes on contract × 100 "
              "(bikes on contract at the period's status date). Accidents and incidents are never added together, "
              "because the same event may be recorded in both places."),
            _("Accident records in Fleet."),
            _("Opens the accident records."),
            _("There is no split by type of accident because the accident record has no type field."))
        # round2-riders
        add("R17I", "riders", _("Incidents"),
            _("How many incidents the workshop logged in the period."),
            _("Workshop (service) logs dated inside the selected period whose service type is one of the incident "
              "types picked in Dashboard settings. Rate = incidents ÷ bikes on contract × 100. Shown next to "
              "accidents, never added to them."),
            _("Fleet workshop logs. Incident types are chosen in Dashboard settings; \"Suggest incident types\" "
              "proposes the types whose name contains \"incident\" or \"accident\". With no types chosen no "
              "incidents are counted."),
            _("Opens the workshop logs."), code="R17")
        # round2-riders
        add("R17T", "riders", _("Accidents and incidents over time"),
            _("Whether accidents and incidents are becoming more or less frequent."),
            _("Accident records and incident workshop logs counted by their date, per week or per month following "
              "the Trend filter, over the chart range. Two separate bars, never added."),
            _("Accident records and incident workshop logs."),
            _("Click a bar to open the records of that week or month."), code="R17")
        add("R18", "riders", _("Licences expiring"),
            _("Which active riders are about to ride without a valid licence."),
            _("Active riders with a valid licence whose end date falls within the next %(notice)s days. The line "
              "under the figure counts expired licences and riders with missing licence information. The table "
              "lists who is expiring, soonest first.", notice=s["notice"]),
            _("Licence end date on the rider record. The notice period is in Dashboard settings."),
            _("Opens the riders. Click a row in the table to open that rider."),
            _("Every day Odoo creates one to-do for the rider's responsible user when a licence enters the notice "
              "period. Licences are kept live only, so a past period shows \"No data recorded\"."))
        # round2-riders
        add("R18L", "riders", _("Licence status of active riders"),
            _("Whether every active rider can legally ride."),
            _("Each active rider is in exactly one group, checked in this order: Learner's permit = Permit type on "
              "the rider is Learner's permit. No licence = no licence number, no end date and \"Valid driving "
              "permit\" answered No. Missing information = no licence end date (Green Hub's own status says "
              "\"No License\" whenever the end date is empty, so it cannot tell a missing licence from a missing "
              "date). Expired = end date before the status date. Valid = all others. The groups add up to Active "
              "riders."),
            _("Permit type, licence number, licence end date and \"Valid driving permit\" on the rider record."),
            _("Click a row to open those riders."),
            _("Learner's permits show 0 until Green Hub fills in Permit type on the rider form."), code="R18")
        # round2-riders
        add("R06B", "riders", _("Unassigned e-bodas by product"),
            _("Which products the idle bikes belong to, and whether they are new or waiting to be re-financed."),
            _("The Unassigned vehicles (R06) per product group of their model. New = the bike never had a contract "
              "that started; re-financing = it had one before. Share = the row's unassigned bikes ÷ the whole "
              "fleet. The rows add up to the Unassigned tile. Bikes whose model is in no product group, and bikes "
              "with no model, have their own rows."),
            _("Vehicle state, tags and model; contracts on the bike."),
            _("Click a number to open those vehicles (for a past period, the stored figures)."), code="R06")
        # round2-riders
        add("R13P", "riders", _("New customers and exits in the period"),
            _("How many riders joined and left during the selected period."),
            _("First-time = riders whose first-ever contract started in the period. Returning = riders with an "
              "earlier contract who started a new one in the period (upgrades excluded). Exits = riders active at "
              "the last snapshot before the period who are not active at its status date."),
            _("Contract start dates; contract snapshots for exits."),
            _("Click a figure to open the riders."),
            _("Exits need a snapshot before the period starts; without one the tile shows a dash."), code="R13")
        # round2-riders
        add("F:download", "controls", _("Download contract list"),
            _("A spreadsheet of every active contract with its arrears, late fees, credit, days past due, risk "
              "category and PAR bucket."),
            _("One row per Running or Paused contract, from the same figures as the Portfolio tiles, so its totals "
              "equal the dashboard. Follows the Product filter."),
            _("Contracts, payment schedules and the risk settings."), code="")

        # ---------------------------------------------------------- Portfolio & Credit Risk
        add("P01", "portfolio", _("Active contracts"),
            _("The size of the live lending book: how many contracts Green Hub is collecting on."),
            _("Contracts in the state Running or Paused. This is contracts, not people, so it can be higher than "
              "Active riders when a rider holds two contracts."),
            _("Contracts and their state."),
            _("Opens the active contracts."))
        add("P02", "portfolio", _("Total arrears"),
            _("How much money riders owe that is already late."),
            _("For each active contract: instalments whose due date has passed and that are unpaid or part-paid, plus "
              "unpaid late fees. Added up across all active contracts. Instalments not yet due are left out, and a "
              "rider's credit is never used to reduce another rider's arrears. Late fees are shown separately "
              "under the figure."),
            _("\"Total outstanding\" on each contract, which the Green Hub app keeps up to date from the payment schedule "
              "and the late-fee invoices."),
            _("Opens the contracts that have arrears."))
        add("P03", "portfolio", _("Average arrears per contract"),
            _("How late the typical contract is, in money."),
            _("Total arrears (P02) ÷ Active contracts (P01). Contracts with no arrears are included in the count."),
            _("Same as Total arrears."))
        add("P04", "portfolio", _("Arrears in default"),
            _("How much of the late money sits on contracts that are already in default."),
            _("Total arrears restricted to the contracts counted as in default (see Current default rate)."),
            _("Same as Total arrears."),
            _("Opens the contracts in default."),
            _("Shown inside the Default position block, not as its own tile."))
        add("P05", "portfolio", _("Total rider credit"),
            _("Money riders have paid ahead of their schedule."),
            _("For each active contract, the payments received and not yet matched to an instalment, when positive. "
              "Added up. It is not subtracted from arrears: one rider being ahead does not cancel another being behind."),
            _("\"Unreconciled payment\" on each contract."),
            _("Opens the contracts holding credit."))
        add("P06", "portfolio", _("Ahead and on track"),
            _("Contracts with nothing to worry about."),
            _("Active contracts in the risk categories Ahead and On track, and their share of all active contracts. "
              "Both hold only contracts with zero arrears, so this equals \"zero arrears\" shown under the figure "
              "(a check in the filter bar confirms it)."),
            _("The risk category of each contract. See Portfolio risk distribution (P11) for the rules."),
            _("Opens those contracts."))
        add("P07", "portfolio", _("Behind"),
            _("Contracts that are late but not yet critical."),
            _("Active contracts in the risk categories No risk, Low risk, At risk and High risk."),
            _("The risk category of each contract (P11)."),
            _("Opens those contracts."))
        add("P08", "portfolio", _("In default"),
            _("Contracts that have crossed the default line."),
            _("Active contracts in the risk category Default. In the Green Hub app a contract goes into default when "
              "its arrears reach three times its instalment."),
            _("Payment status on the contract, and the definition of \"in default\" chosen in Dashboard settings."),
            _("Opens those contracts."))
        add("P09", "portfolio", _("Critical and default"),
            _("The contracts most likely to be lost: the ones to act on first."),
            _("Active contracts in the risk categories Critical and Default together."),
            _("The risk category of each contract (P11)."),
            _("Opens those contracts."))
        add("P10", "portfolio", _("Perfect payment history"),
            _("How many live contracts have never been charged a late fee."),
            _("Active contracts with no late fee ever: no penalty on any instalment and no late fees charged or paid. "
              "Share = those ÷ active contracts."),
            _("Penalty dates and penalty invoices on the payment schedule, and the late-fee totals on the contract."),
            _("Opens those contracts."))
        add("P11", "portfolio", _("Portfolio risk distribution"),
            _("Every active contract sorted into eight levels of risk, from Ahead to Default."),
            _("Read in this order. Default: the contract is in default. Ahead: zero arrears and payment status Ahead. "
              "On track: zero arrears. Any arrears at all, however small, is at least No risk; the size of the "
              "arrears decides, measured in %(basis)s: No risk up to %(b1)s, Low risk up to %(b2)s, At risk up to "
              "%(b3)s, High risk up to %(b4)s, Critical above that. The bar and table must add up to Active "
              "contracts.",
              basis=s["basis"], b1=s["bands"][1], b2=s["bands"][2], b3=s["bands"][3], b4=s["bands"][4]),
            _("Payment status and arrears on each contract. The limits are in Dashboard settings."),
            _("Click a segment or a row to open the contracts in that category."))
        add("P12", "portfolio", _("Portfolio at risk (PAR)"),
            _("How long contracts have been late, which is the standard way lenders measure a loan book."),
            _("Days past due = days since the due date of the oldest instalment that is still unpaid. "
              "PAR0 = not late. PAR7 = 1 to %(p1)s days. PAR14 = %(p1n)s to %(p2)s. PAR21 = %(p2n)s to %(p3)s. "
              "PAR28 = %(p3n)s days or more. The table also shows the arrears held in each bucket. The buckets "
              "must add up to Active contracts, and PAR0 must equal the contracts with zero arrears (a check in the "
              "filter bar confirms both). PAR counts days to today, so on a copy of the database that no longer "
              "receives payments PAR0 shrinks every day.",
              p1=s["par_1"], p1n=s["par_1n"], p2=s["par_2"], p2n=s["par_2n"], p3=s["par_3"], p3n=s["par_3n"]),
            _("Due dates and states on the payment schedule. The day limits are in Dashboard settings."),
            _("Click a segment or a row to open the contracts in that bucket."),
            _("PAR looks at time; the risk distribution looks at amount. A contract can be a few days late on a "
              "large amount, or long overdue on a small one."))
        add("P14", "portfolio", _("Default losses, year to date"),
            _("Money actually written off this year because riders defaulted. A loss, not arrears."),
            _("The posted journal entries on the write-off account(s) from 1 January to the as-of date. "
              "Account(s) in use: %(accounts)s.", accounts=s["loss_accounts"]),
            _("Odoo Accounting. The account is chosen in Dashboard settings, so the figure always equals the "
              "General Ledger."),
            _("Opens the journal items. \"GL\" opens Odoo's General Ledger for the same dates."))
        add("P16", "portfolio", _("Monthly and weekly default losses"),
            _("How much was written off in each month, or each week, of the year."),
            _("Posted journal entries on the write-off account(s), month by month; switch to Week for weeks ending "
              "Sunday (the latest 26 weeks of the year)."),
            _("Odoo Accounting."),
            _("Click a bar to open that period's journal items."),
            _("This panel is also the default-loss trend (P19 in the specification)."))
        add("P20", "portfolio", _("Repossession to refinancing"),
            _("How fast a repossessed bike gets back on the road with a new rider."),
            _("Contracts that ended in the selected year because of repossession or default. For each bike, the days "
              "from the end of that contract to the start of the next contract on the same bike. The panel shows the "
              "average, the median and the bikes still waiting, with the days each one has waited so far (to the "
              "as-of date) and their average. The note at the bottom reconciles the bikes waiting with the "
              "re-financing count on Riders & Customers, which includes every available bike that was ever on a "
              "contract, whatever the reason it came back."),
            _("Contract end and termination dates, and Configuration › Exit types (which decides what counts as a "
              "repossession)."),
            _("Opens the contracts, the refinanced ones, or the bikes still waiting."),
            _("Empty until exit types are set up and closure reasons are recorded on contracts or terminations."))
        add("P21", "portfolio", _("Arrears recovery"),
            _("How much of the money that was late at the start of the month was collected during it."),
            _("Opening arrears = arrears at the previous month end. Recovered = instalment money received in the month "
              "from the contracts that had arrears at the opening, never more than each contract's opening arrears. "
              "Recovery rate = recovered ÷ opening arrears."),
            _("Month-end contract snapshots recorded at the time, and the payment logs."),
            _("Click a cell to open the contracts or receipts behind it."),
            _("Needs two recorded month ends. Earlier months are not rebuilt (see Total arrears over time)."))
        add("P22A", "portfolio", _("Total arrears over time"),
            _("Whether the late money is growing or shrinking."),
            _("Total arrears (P02) at each period end."),
            _("Stored snapshots."),
            _("Click a point to open the contracts at that date."),
            _("Only snapshots recorded at the time (the weekly snapshot, or Snapshot now) are shown, so the chart "
              "starts at the first recorded week. Earlier weeks are not rebuilt: Odoo keeps only today's instalment "
              "states, and some payments are entered in Odoo without an app receipt, so past arrears cannot be "
              "rebuilt exactly."), code="P22")
        add("P22B", "portfolio", _("Average arrears per active contract over time"),
            _("Whether the typical contract is getting later or catching up."),
            _("Average arrears per contract (P03) at each period end. A separate chart from total arrears on purpose: "
              "the two are in very different sizes and would mislead on one axis."),
            _("Stored snapshots."),
            _("Click a point to open the contracts at that date."), code="P22")
        add("P22C", "portfolio", _("Risk distribution over time"),
            _("Whether the book is drifting towards safer or riskier categories."),
            _("The eight risk categories (P11) as shares of the active contracts at each period end."),
            _("Stored contract snapshots."),
            _("Click a column to open the contracts at that date."), code="P22")

        # ---------------------------------------------------------- Collections & Payments
        add("C02", "collections", _("Lease instalments due"),
            _("What riders were supposed to pay on lease contracts in the period."),
            _("The instalment amounts on lease-to-own contracts whose due date falls in the period. Cancelled "
              "instalments are left out."),
            _("The payment schedule on each contract."),
            _("Opens the instalments."))

        # ---------------------------------------------------------- Budget & Performance
        add("B01", "budget", _("Importing targets"),
            _("How the operational targets get into Odoo."),
            _("A manager imports a spreadsheet of targets into a target version. The import refuses unknown KPI codes, "
              "bad periods and duplicate rows, and warns about missing months."),
            _("Configuration › Import targets. The wizard offers a template to download."),
            _("\"Import targets\" opens the wizard (managers only)."))
        add("B02", "budget", _("Budgets and target versions"),
            _("Which budget and which set of targets the dashboard is comparing against."),
            _("Two kinds of plan. P&L budgets are Odoo's own report budgets, kept by finance in Accounting. "
              "Operational targets (riders, fleet, collections, default loss) are kept in target versions here. "
              "An approved version is locked: it cannot be edited or deleted, only replaced by a revision."),
            _("Accounting › Reporting › Profit and Loss › Budget, and Configuration › Operational target versions."),
            _("Click a budget to open Odoo's P&L with it; click a version to open it."))
        add("B03", "budget", _("Revenue"),
            _("What the business earned in the period, against budget."),
            _("The Revenue line of the profit and loss report, exactly as Odoo computes it, next to the same line of "
              "the selected budget. Variance = (actual − budget) ÷ budget. The filter Revenue › Excl. principal takes "
              "the lease-principal accounts (Dashboard settings) out of Revenue and of every line built on it; an "
              "amber label then says the figures differ from Odoo's P&L by design. The default is exactly Odoo's."),
            _("Odoo Accounting: %(report)s.", report=s["pl_report"]),
            _("Opens Odoo's own audit of the figure (without the principal accounts in the Excl. principal view). "
              "\"P&L\" opens the report for the same dates."),
            _("Revenue is whatever Accounting books to income accounts: lease principal and deposits are included when "
              "they are booked as income. Use Excl. principal to see revenue without the principal."))
        add("B04", "budget", _("Gross profit"),
            _("What is left of revenue after the direct costs of earning it."),
            _("The Gross Profit line of the profit and loss report (revenue less cost of revenue), against the same "
              "line of the selected budget."),
            _("Odoo Accounting: %(report)s.", report=s["pl_report"]),
            _("Opens Odoo's own audit of the figure."))
        add("B05", "budget", _("EBITDA"),
            _("Operating result before interest, tax, depreciation and amortisation: the usual measure of whether the "
              "operation itself makes money."),
            _("Operating income plus the depreciation accounts added back, as a line of the report "
              "\"GreenHub P&L (EBITDA)\". If that report is not set up, the tile shows Odoo's Operating Income instead "
              "and says so."),
            _("Odoo Accounting. The report and the add-back accounts are in Dashboard settings."),
            _("Opens Odoo's own audit of the figure."))
        add("B11", "budget", _("Net profit"),
            _("The bottom line for the period, against budget."),
            _("The Net Profit line of the profit and loss report against the same line of the selected budget."),
            _("Odoo Accounting: %(report)s.", report=s["pl_report"]),
            _("Opens Odoo's own audit of the figure."),
            _("The specification asked for financing costs here. Odoo's P&L has no financing line (interest sits in "
              "other expenses), so Net profit is shown instead."))
        add("B_PL", "budget", _("Profit and loss: actual against budget"),
            _("The full profit and loss, line by line, for the month and the selected period."),
            _("Every line, sign and total is read from Odoo's report engine; the dashboard does no accounting of its "
              "own. Variance = actual − budget; variance share = that ÷ budget. For costs, spending less than budget "
              "is favourable. \"no plan\" = no budget on that line; \"no actuals\" = a budget but nothing posted."),
            _("Odoo Accounting: %(report)s, with the budget picked in the filter bar.", report=s["pl_report"]),
            _("An actual opens Odoo's audit of that cell. A budget opens Odoo's P&L with the budget column."),
            _("In the default view this table and Accounting › Reporting must match; if they ever differ, treat it as a "
              "bug and report it. In the Excl. principal view they differ by the principal, by design."), code="B03–B05")
        add("B03M", "budget", _("Revenue: actual against budget by month"),
            _("How revenue has tracked the budget through the year."),
            _("The Revenue line for each month (bar) with that month's budget (dashed mark)."),
            _("Odoo's profit and loss, run once per month."),
            _("Click a bar to open Odoo's audit of that month's revenue."), code="B03")
        add("B06", "budget", _("Cash collections against target"),
            _("Cash received from riders in the period, against the plan."),
            _("All successful receipts in the period, next to the collections targets (all categories) for the same "
              "period."),
            _("Payment logs and the selected target version."),
            _("Opens the receipts; the plan figure opens the target lines."))
        add("B07", "budget", _("Active rider portfolio against plan"),
            _("The size of the live book at the end of the period shown, against where the plan said it would be."),
            _("Active contracts at the end of the period (today when the period runs to today, else the recorded "
              "month-end snapshot), next to the target in force on that date. A point-in-time figure: it is never "
              "added up across months."),
            _("Contracts, month-end contract snapshots and the selected target version."),
            _("Opens the active contracts."))
        add("B08", "budget", _("New rider onboarding against plan"),
            _("How many brand-new riders joined in the period, against the plan."),
            _("Riders whose first-ever contract started in the period (from contract start dates, so it is exact for "
              "any period). Returning riders are shown in the note, with the count from Customer growth (R13), and "
              "are not counted against the plan."),
            _("Contract start dates, weekly contract snapshots and the selected target version."),
            _("Opens the first-time riders."))
        add("B09", "budget", _("Fleet deployment against plan"),
            _("How many bikes are out with riders, against the plan."),
            _("Bikes on an active contract at the end of the period (today: the vehicle distribution's On contract; a "
              "past month: the recorded month-end snapshot), in total on the tile and by product group in the table, "
              "next to the target in force on that date."),
            _("The vehicle distribution (R07), month-end contract snapshots and the selected target version."),
            _("Opens the vehicles on contract."))
        add("B10", "budget", _("Default loss against budget"),
            _("Money written off in the period, against what was allowed for."),
            _("Posted journal entries on the write-off account(s) in the period, next to the target. Lower than plan "
              "is favourable. This is the loss, not the arrears at the time of default."),
            _("Odoo Accounting and the selected target version."),
            _("Opens the journal items. \"GL\" opens the General Ledger."))
        add("B_OPS", "budget", _("Operational KPIs against plan"),
            _("The non-financial targets in one table."),
            _("Each row is one operational KPI with its actual, its plan and whether it is favourable. \"End-date\" rows "
              "are a count on the day; \"sum\" rows add up over the period."),
            _("See B06 to B10."),
            _("Actuals open their records; plans open the target lines."), code="B06–B10")
        add("B12", "budget", _("Year-end outlook"),
            _("Where the year is likely to finish."),
            _("Actual year to date + the forecast budget for the remaining months. Shown next to the approved budget "
              "for the full year, and deliberately drawn differently so a forecast is never mistaken for the budget."),
            _("Odoo's profit and loss. The forecast budget is an Odoo report budget picked in Dashboard settings."),
            _("Each figure opens Odoo's P&L for its dates."),
            _("Uses the EBITDA line, or Operating Income when the EBITDA report is not set up."))
        add("B_AN", "budget", _("Analytic budgets"),
            _("Finance's project and cost-centre budgets, as kept in Odoo's Budgets app."),
            _("Every analytic budget overlapping the period, with planned, theoretical (what should have been used by "
              "now) and achieved amounts exactly as Odoo computes them."),
            _("Accounting › Budgets."),
            _("A budget opens in Odoo; a line opens the entries behind its achieved amount; \"Report\" opens Odoo's "
              "budget analysis."), code="Odoo")

        add("B_LINES", "budget", _("Budget lines: actual vs budget"),
            _("Every budget line with its budget, actual and variance, for the period and the year to date."),
            _("A budget line is one Odoo account in the Odoo budget picked in the Budget selector. Budget = that "
              "budget's monthly amounts in the period. Actual = posted journal items on the account in the period. "
              "Variance = actual − budget, and % = variance ÷ budget. For income a positive variance is favourable; "
              "for costs a negative one is. Income and costs are both shown positive, as on the Profit and Loss. "
              "\"+ unbudgeted\" adds accounts with postings but no budget. Full-year budget = all twelve months."),
            _("Odoo report budgets (Accounting › Reporting › Profit and Loss › Budget) and posted journal items."),
            _("Click an actual to open its journal items, a budget to open its monthly amounts."),
            _("How to upload a budget: 1. Click \"Upload budget (Excel)\" (Dashboard Managers), choose the year, "
              "2. Download template: it lists every profit-and-loss account (and the picked budget's amounts), "
              "3. Fill one row per budget line with the twelve months, income and costs as positive numbers, "
              "4. Upload as a new budget, or replace that year's lines in an existing one. Wrong account codes, "
              "text in amount cells and duplicate rows are refused with the row numbers; nothing is saved until the "
              "file is clean."), code="Odoo")

        # ---------------------------------------------------------- round2-collections (client feedback 1 Dec 2026)
        # Entries below are new or rewritten for the Collections round (C1-C10, B1, P3; decisions D4, D5, D11-D15).
        # round2-collections
        add("P13", "portfolio", _("Default rate"),
            _("The share of live contracts that are in default."),
            _("Contracts in default ÷ active contracts (Running or Paused) at the same date. In default: %(scope)s.",
              scope=s["default_scope"]),
            _("Payment status on the contracts, or the weekly snapshot for a past period."),
            _("Opens the contracts in default."),
            _("Balances still owed on terminated contracts that defaulted are not in the rate: they are on their own "
              "line, \"Residual balances on terminated contracts, not written off\"."))
        # round2-collections
        add("P13R", "portfolio", _("Residual balances on terminated contracts, not written off"),
            _("Money still owed on contracts that were terminated after a default and never written off."),
            _("Terminated contracts that have a default-tracking record and no written-off instalment: their count "
              "and their outstanding balance at the date."),
            _("Contract state, the default-tracking log and the payment schedule."),
            _("Opens those contracts."),
            _("Writing these balances off in Accounting moves them to Default losses and removes them from this line."))
        # round2-collections
        add("P15", "portfolio", _("Average monthly default loss"),
            _("The typical loss per month so far this year."),
            _("Default losses year to date (P14) ÷ months elapsed in the year, counted in days so a part month "
              "counts as a part. New defaults are shown as a share of the contracts active at any time in the "
              "period (or year), so terminated contracts are in both the count and the base."),
            _("Same as Default losses."),
            _("Opens the journal items."))
        # round2-collections
        add("P17", "portfolio", _("Default loss against revenue"),
            _("How big the losses are compared with what the business earned in the same month."),
            _("For each month of the year: that month's default loss ÷ that month's revenue."),
            _("Loss from the write-off account(s); revenue is the recognised revenue from Odoo's Profit and Loss "
              "(the Revenue line), not cash collected."),
            _("A loss opens its journal items; a revenue figure opens Odoo's Profit and Loss for that month."))
        # round2-collections
        add("P18", "portfolio", _("Default rate trend"),
            _("Whether defaults are speeding up or easing."),
            _("Two separate series per month. New: contracts that entered default during the month, as a share of "
              "the contracts active at any time in that month. Outstanding: contracts in default at the month end, "
              "as a share of the active contracts at that month end."),
            _("New defaults from the default-tracking log; contracts in default from stored month-end snapshots."),
            _("Click a point or a count to open the contracts."))
        # round2-collections
        add("C01", "collections", _("Lease collections"),
            _("Cash received from riders for lease instalments in the period, without late fees."),
            _("Successful incoming mobile-money receipts in the category Lease, minus the late fees settled inside "
              "them. The app labels every instalment payment LEASE, so Odoo tells the late fee apart: the part of "
              "each receipt's Odoo payment reconciled with a penalty (late-fee) invoice. Those late fees are counted "
              "in the Late fees row instead. Deposits are their own category."),
            _("Payment logs from the Green Hub app (Configuration › Payment category rules) and Odoo's "
              "reconciliations of penalty invoices with those receipts' payments."),
            _("The figure opens the lease receipts (gross). The line under it shows receipts − late fees inside = "
              "the figure; each part opens its records, so the lists add up to it."),
            _("This is cash received. It is not revenue: revenue is on Budget & Performance and comes from Accounting."))
        # round2-collections
        add("C03", "collections", _("Collection progress"),
            _("How the cash coming in compares with what fell due."),
            _("Lease collections without late fees (C01) ÷ Lease instalments due (C02). A cash ratio: money received "
              "may pay off older instalments, so it can pass 100. The line under it gives the share of the period "
              "gone by and the share of the instalments due that are fully paid."),
            _("Payment logs, Odoo reconciliations and the payment schedule."),
            _("Opens the lease receipts. The link opens the instalments paid."))
        # round2-collections
        add("C04", "collections", _("Cash collected by category"),
            _("All the cash received from riders, by what it was for."),
            _("Every successful incoming receipt in the period is in exactly one category: lease, rental, deposit, "
              "battery swap, late fee or spare parts. Late fees settled inside lease or rental receipts are moved "
              "from those rows to the Late fees row, so the rows still add up to the total cash collected."),
            _("Payment logs from the Green Hub app, sorted by Configuration › Payment category rules; late fees from "
              "Odoo's reconciliations."),
            _("Click a row to open its receipts. Under lease and rental: the gross receipts and the late fees taken "
              "out (gross − late fees = the row). Under Late fees: the part settled inside instalment receipts."),
            _("Late fees written off (not cash) are not counted. A row \"Other\" with a warning means some receipts "
              "matched no rule."))
        # round2-collections
        add("C05", "collections", _("Collections target"),
            _("What Green Hub planned to collect in the period, by category."),
            _("Targets are kept per month and category. Period target = the monthly targets spread evenly over "
              "the days of each month and added up for the days of the period: a week gets 7 days' worth of its "
              "month, a quarter or year adds its months. Pro-rata target = the same up to the last day counted "
              "(today while the period runs)."),
            _("The approved operational target version covering the period."),
            _("Click a target to open its lines."),
            _("Shows a dash when no approved version covers the period."))
        # round2-collections
        add("C06", "collections", _("Collections against the period target"),
            _("How much of the period's target has been collected, and by how much it is over or under."),
            _("Achieved = total cash collected ÷ period target. Variance = cash collected − period target, in "
              "money and as a share of the target."),
            _("Payment logs and the approved target version."),
            _("Opens the target lines."))
        # round2-collections
        add("C07", "collections", _("Collections against the pro-rata target"),
            _("Whether collections are ahead of or behind where they should be by now."),
            _("Variance = cash collected − pro-rata target (the period target up to the last day counted), in money "
              "and as a share of the pro-rata target. Positive is favourable."),
            _("Payment logs and the approved target version."),
            _("Opens the target lines."))
        # round2-collections
        add("C_TGT", "collections", _("How to set collection targets"),
            _("Where the collection targets come from and how a manager changes them."),
            _("1. Pick the period on the dashboard (a month, quarter or year). 2. Click \"Set targets\" (Dashboard "
              "Managers only): a grid opens with one line per month and category in the working version, which is "
              "created if there is none. 3. Type the monthly targets and save. 4. Open the version (Configuration › "
              "Operational target versions, or the version name on the dashboard) and click Approve: only approved "
              "versions count, and an approved version is locked. To change an approved plan, make a revision. "
              "Alternatively \"Import .xlsx\" loads a spreadsheet (metric_code C05, period YYYY-MM, dimension = the "
              "category, value)."),
            _("Operational target versions (gh.kpi.target)."),
            _("\"Set targets\" opens the grid; \"Import .xlsx\" opens the import."), code="C05")
        # round2-collections
        add("C08", "collections", _("Active-contract collection rate"),
            _("Of what the live contracts were due to pay in the period, how much they paid."),
            _("Instalment money received (lease and rental) ÷ instalments due in the period, for the contracts "
              "active at the period end: today's active contracts while the period runs, else the contracts in the "
              "latest snapshot recorded in the period. No snapshot: \"No data recorded for this period\"."),
            _("Payment logs, the payment schedule and the snapshots."),
            _("Opens the contracts in the rate. The links open the receipts and the instalments due, for exactly "
              "those contracts."),
            _("Not capped at 100: riders catching up on arrears can push it above."))
        # round2-collections
        add("C09", "collections", _("Entire-fleet collection rate"),
            _("What the whole fleet earned against what it could have earned, idle bikes included."),
            _("The same cash as C08 ÷ (instalments due + what the available bikes would have owed). An available bike "
              "counts at the standard weekly instalment of its product group for the days of the period. For a past "
              "period: the stored week or month-end values inside it."),
            _("As C08, plus the available vehicles and the standard instalment in Configuration › Product groups."),
            _("Opens the contracts in the rate. The link opens the available bikes."),
            _("The gap between C08 and C09 is the cost of idle bikes."))
        # round2-collections
        add("C10", "collections", _("Collection rates over time"),
            _("Whether riders are paying better or worse, period by period, and for which product."),
            _("Active contracts: one line per product group, collected ÷ due for the contracts active at each week "
              "or month end. Entire fleet: the all-product active and entire-fleet rates (idle bikes are not stored "
              "per product). The dotted line is 100; the rates are not capped."),
            _("Stored contract and KPI snapshots."),
            _("Click a point to open the contracts at that period end."))
        # round2-collections
        add("C11", "collections", _("Monthly collections against amount due"),
            _("Month by month, cash received for instalments next to what fell due, by product."),
            _("Bars = lease and rental receipts in the month, stacked by product group. Tick = instalments due in "
              "the month. Label = collected ÷ due."),
            _("Payment logs and the payment schedule."),
            _("Click a segment to open that month's receipts for that product group."))
        # round2-collections
        add("C12", "collections", _("Collections by bike model"),
            _("Which products bring in the cash."),
            _("Instalment receipts in the selected period by product group, and each group's share of the total."),
            _("Payment logs, with the product taken from the contract on the receipt."),
            _("Click a row to open the receipts."),
            _("Grouped by product group (Zembo, iQube, NIU), which is what the specification calls bike model."))
        # round2-collections
        add("C13", "collections", _("Collection performance by model"),
            _("Which products' riders pay best."),
            _("For each product group in the selected period: instalment receipts ÷ instalments due."),
            _("Payment logs and the payment schedule."),
            _("Click Due to open the instalments."))
        # round2-collections
        add("C14", "collections", _("Defaults and losses"),
            _("The default figures, shown with collections."),
            _("A one-line summary (default rate, arrears in default, losses in the period and year to date) above "
              "the full defaults block, which is the same template and the same calculation as on Portfolio & "
              "Credit Risk."),
            _("See P13 to P21."),
            _("Each figure opens its records."))
        # round2-collections
        add("C15", "collections", _("Collections against lender repayments"),
            _("Whether rider payments cover what Green Hub pays its lenders."),
            _("Principal repaid = debits posted on the loan accounts in Odoo (%(loans)s), per account and month for "
              "the 12 months ending with the selected period; accounts kept in a foreign currency also show the "
              "amount in that currency. Interest = debits on the lender interest accounts (%(interest)s). When no "
              "interest account is set the panel says so instead of showing 0.", loans=s["loan_accounts"],
              interest=s["interest_accounts"]),
            _("Payment logs for the cash; Odoo Accounting for the repayments. Accounts are chosen in Dashboard settings."),
            _("Every amount opens its journal items."),
            _("These are repayments actually posted, not a forward schedule: Green Hub does not use Odoo's Loans app."))
        # round2-collections
        add("C16", "collections", _("Debt-service cash coverage"),
            _("How many times over the instalment cash covers the lender repayments."),
            _("Instalment cash collected in the period ÷ (principal repaid + interest paid in the period)."),
            _("Same as C15."),
            "",
            _("A cash coverage figure. It is not the DSCR a lender calculates from profit."))
        # round2-collections
        add("C17", "collections", _("Cash collection forecast"),
            _("How much cash to expect over the coming weeks."),
            _("Always from today, whatever period is selected. Contractual = the open instalments falling due in "
              "each of the next %(weeks)s weeks on active contracts. Risk-adjusted = each instalment × the share "
              "that contracts in the same risk category actually paid of what they were due over the last %(rate)s "
              "weeks.", weeks=s["forecast_weeks"], rate=s["rate_weeks"]),
            _("The payment schedule, each contract's risk category and stored weekly snapshots."),
            _("Click a bar to open the instalments due that week."),
            _("A risk category with no history yet is counted in full, and the panel says so."))
        # round2-collections
        add("LOGS", "collections", _("Green Hub payment logs against Odoo payments"),
            _("Proof that the cash on this dashboard is the same cash finance sees in Accounting."),
            _("Left: successful incoming receipts logged by the Green Hub app. Right: posted customer payments in Odoo "
              "for the same dates, at the amount the rider paid (gross). A pair is matched when both carry the same "
              "payment reference, so matched pairs differ by zero. Last line: the mobile-money (MTN) charges Odoo "
              "booked on those payments = gross − the amount that reached the bank."),
            _("Payment logs and Odoo customer payments."),
            _("Every number opens its records; the charges open the payments with their gross, net and charge."),
            _("A payment dated a day apart from its log can fall on the other side of a period edge."), code="Odoo")
        # round2-collections
        add("F:currency", "controls", _("Currency"),
            _("Shows every amount on Collections, Portfolio & Credit Risk and Budget & Performance in the lender currency."),
            _("Converted with Odoo's own exchange rate (Accounting › Currencies) on the last day of the period; the "
              "rate and its date are printed next to the switch. Counts and percentages are not converted; the "
              "Portfolio risk-band limits stay in UGX because the bands are defined in UGX. Amounts on loan accounts kept in a foreign currency "
              "are also shown in that currency, as booked."),
            _("Currency rates in Accounting. The lender currency is in Dashboard settings; the switch is hidden when "
              "that currency is not set, not active, or has no rate."), code="")

        # ---------------------------------------------------------- filters and controls
        add("F:as of", "controls", _("As of"),
            _("The date the status figures are for."),
            _("\"Today (live)\" reads the current records. A past week end reads the snapshot stored for that Sunday."),
            _("Stored weekly snapshots."),
            "",
            _("Fleet, licence and accident panels exist only live, so they are hidden for a past date."), code="")
        add("F:period", "controls", _("Period"),
            _("The period every figure on the page is for."),
            _("Week (Monday to Sunday), month, quarter, year or custom dates. The arrows step to the previous or "
              "next period; the date box jumps to the period containing that date. Flows (collections, dues, "
              "losses, new riders) are summed over the period. Status figures (active riders, arrears, risk) are "
              "read at the period end, or today while the period is still running. For a past period with "
              "nothing recorded the panel says so instead of showing today's figures."),
            _("Posted and dated records for flows; stored weekly and month-end snapshots for status figures. "
              "Snapshots are never deleted, so there is no limit on how far back you can go."), "", "", code="")
        add("F:data as of", "controls", _("Data as of"),
            _("The date of the last payment that reached Odoo."),
            _("The latest customer payment or app receipt. Days past due, PAR and licence expiry are counted to "
              "today, so when no payment has arrived for two days or more the line turns amber: instalments paid "
              "after that date would show as overdue."),
            _("Customer payments and app receipts."), "",
            _("On a test copy of the live database this shows the date the copy was taken."), code="")
        add("F:trend", "controls", _("Trend"),
            _("Whether the charts step by week or by month."),
            _("Weeks run Monday to Sunday. Months are calendar months."),
            _("Stored weekly and month-end snapshots."), code="")
        add("F:range", "controls", _("Range"),
            _("How far back the charts go."),
            _("26 weeks (or 6 months), year to date, 12 months, or (on Riders & Customers) all history."),
            _("Stored snapshots; nothing earlier than the history start date exists."), code="")
        add("F:product", "controls", _("Product"),
            _("Restricts the whole dashboard to one product group."),
            _("Riders and contracts follow the product on the contract; vehicles follow the vehicle model."),
            _("Configuration › Product groups."),
            "",
            _("Colours follow the product: filtering never repaints the ones that remain."), code="")
        add("F:year", "controls", _("Year"),
            _("The year for the default-loss and repossession panels."),
            _("Losses run from 1 January of the chosen year to the as-of date, or to 31 December for a past year."),
            _("Odoo Accounting."), code="")
        add("F:through", "controls", _("Through"),
            _("The last month included."),
            _("Defaults to the last completed month, so a half-finished month does not look like a shortfall."),
            "", code="")
        add("F:revenue", "controls", _("Revenue"),
            _("Which revenue the Budget dashboard shows."),
            _("As Odoo P&L (default): exactly Odoo's profit and loss. Excl. principal: the lease-principal accounts "
              "(Dashboard settings) are taken out of Revenue and of every line built on it (gross profit, operating "
              "income, EBITDA, net profit); costs are unchanged. An amber label marks this view, because it then "
              "differs from Odoo's P&L by design."),
            "", code="")
        add("F:budget (odoo)", "controls", _("Budget (Odoo)"),
            _("Which Odoo report budget fills the budget columns."),
            _("The budgets finance keeps on the Profit and Loss report."),
            _("Accounting › Reporting › Profit and Loss › Budget."), code="")
        add("F:targets", "controls", _("Targets"),
            _("Which operational target version the plan figures come from."),
            _("By default the approved version in force today."),
            _("Configuration › Operational target versions."), code="")
        add("F:checks", "controls", _("Reconciliation checks"),
            _("The dashboard checking its own arithmetic."),
            _("Each check confirms that figures which must agree do agree: the gender and age rows add up to active "
              "riders, vehicle categories add up to the fleet, risk and PAR each add up to active contracts, payment "
              "categories add up to total receipts. Click to see every check and what it found."),
            _("Computed on each load."),
            "",
            _("A failed check almost always points at data to tidy up or a rule to add, not at a wrong formula."), code="")
        add("F:codes", "controls", _("KPI codes"),
            _("Shows the reference code of every card."),
            _("The codes are the ones in the client specification (R = riders, P = portfolio, C = collections, "
              "B = budget). Use them to look a card up in the Guide."),
            "", code="")
        return E

    # ------------------------------------------------------------------ guide page
    def _guide_dashboards(self):
        return [
            {"key": "riders", "name": _("Riders & Customers"), "action": "Greenhub_dashboards.action_gh_riders_dashboard",
             "intro": _("Who Green Hub's riders are, how many it keeps, how the fleet is deployed and whether riders are "
                        "licensed and safe. Counts people and bikes, not money.")},
            {"key": "portfolio", "name": _("Portfolio & Credit Risk"),
             "action": "Greenhub_dashboards.action_gh_portfolio_dashboard",
             "intro": _("The health of the lending book: how much is late, how late, how risky each contract is, what has "
                        "defaulted and what was lost.")},
            {"key": "collections", "name": _("Collections & Payments"),
             "action": "Greenhub_dashboards.action_gh_collections_dashboard",
             "intro": _("Cash actually received from riders: by category, against what fell due, against target, against "
                        "lender repayments, and what to expect next.")},
            {"key": "budget", "name": _("Budget & Performance"), "action": "Greenhub_dashboards.action_gh_budget_dashboard",
             "intro": _("Actuals against plan: the profit and loss straight from Odoo Accounting, the operational targets, "
                        "and the year-end outlook.")},
            {"key": "controls", "name": _("Filters and controls"), "action": False,
             "intro": _("The bar under each dashboard title. A filter changes every card on that dashboard.")},
        ]

    def _guide_sections(self, s):
        return [
            {"key": "start", "title": _("Start here"), "items": [
                {"h": _("What these dashboards are"),
                 "p": _("Four screens that replace Green Hub's spreadsheet dashboards. Every number is worked out by "
                        "Odoo from the live records each time the page opens, so there is nothing to refresh, paste or "
                        "re-key.")},
                {"h": _("Three things every card does"),
                 "p": _("Hover over a card (or the title of a larger panel) for a short explanation. Click a figure to "
                        "open the exact records it was counted from. Turn on \"Show KPI codes\" to see each card's "
                        "reference code, then look it up on this page.")},
                {"h": _("Live figures and history"),
                 "p": _("Status figures (how many riders, how much arrears) are live. Trend charts come from snapshots: "
                        "a copy of the key figures stored every Sunday night and on the last day of each month. The "
                        "header of each dashboard shows when it was read and the date of the last snapshot.")},
            ]},
            {"key": "reading", "title": _("Reading the figures"), "items": [
                {"h": _("A dash instead of a number"),
                 "p": _("A dash means the figure cannot be worked out, usually because there is nothing to divide by or a "
                        "setting is missing. It never means zero.")},
                {"h": _("Hatched \"Awaiting\" boxes"),
                 "p": _("The panel is built but its data does not exist yet, for example no history has been stored or no "
                        "budget has been entered. The box says what to load.")},
                {"h": _("A red box on one panel"),
                 "p": _("That panel failed and says why. The rest of the dashboard is unaffected.")},
                {"h": _("Favourable and unfavourable"),
                 "p": _("Status always shows a symbol and a word, never colour alone. For income, above plan is "
                        "favourable. For costs and losses, below plan is favourable.")},
                {"h": _("Shares always say of what"),
                 "p": _("Every share names its denominator, for example \"of 197 active riders\" or \"of 65 fleet\".")},
                {"h": _("Reconciliation checks"),
                 "p": _("The right of the filter bar shows whether the dashboard's own cross-checks pass. Click it for the "
                        "list. A failing check usually means records to tidy up, for example a bike that matches no "
                        "category rule.")},
            ]},
            {"key": "money", "title": _("Where the money figures come from"), "items": [
                {"h": _("Accounting figures are Odoo's, not ours"),
                 "p": _("Revenue, gross profit, EBITDA, net profit, budgets, default losses and lender repayments are read "
                        "from Odoo Accounting. The dashboard does no accounting arithmetic of its own, so it cannot "
                        "disagree with finance's reports. Profit and loss report in use: %(report)s.", report=s["pl_report"])},
                {"h": _("Cash collected is not revenue"),
                 "p": _("Collections & Payments counts cash received from riders, from the Green Hub app's payment logs. "
                        "Cash collected and revenue differ: revenue is what Accounting books to income accounts for the "
                        "period (on Budget & Performance, with an optional view without lease principal). The panel \"Green Hub payment logs against Odoo payments\" proves the logs match the "
                        "payments posted in Accounting.")},
                {"h": _("Arrears are not losses"),
                 "p": _("Arrears is money that is late but still owed. A loss is money written off in the books. They are "
                        "reported separately and never added together.")},
                {"h": _("Accounts in use"),
                 "p": _("Default losses: %(loss)s. Loans: %(loans)s. Lender interest: %(interest)s. A manager changes "
                        "these in Configuration › Dashboard settings.",
                        loss=s["loss_accounts"], loans=s["loan_accounts"], interest=s["interest_accounts"])},
            ]},
            {"key": "history", "title": _("History and snapshots"), "items": [
                {"h": _("When snapshots are taken"),
                 "p": _("Every Sunday night for the week (weeks run Monday to Sunday) and on the last day of each month. "
                        "A closed period is frozen: it does not change when records are edited later.")},
                {"h": _("History before the dashboards existed"),
                 "p": _("Configuration › History backfill rebuilds past weeks from %(start)s using Odoo's record of "
                        "changes on each contract and vehicle. It also produces a file to compare with Green Hub's own "
                        "weekly sheets.", start=s["history_start"])},
                {"h": _("What the rebuilt history covers"),
                 "p": _("A contract's past status is the last recorded change on or before that date, so rider counts, "
                        "growth, retention and defaults are rebuilt. Past vehicle categories use today's tags. Past "
                        "arrears are NOT rebuilt: Odoo keeps only today's instalment states and some payments are entered "
                        "in Odoo without an app receipt, so they cannot be rebuilt exactly. Arrears, risk and PAR history, "
                        "arrears recovery and past \"as of\" weeks on Portfolio use only snapshots recorded at the time.")},
            ]},
            {"key": "setup", "title": _("Setting up and keeping it right (managers)"), "items": [
                {"h": _("Dashboard settings"),
                 "p": _("Every threshold: youth age, licence notice days, risk bands, PAR day limits, what counts as in "
                        "default, forecast length, and the accounting report, budgets and accounts to read.")},
                {"h": _("Product groups"),
                 "p": _("Which contract products and vehicle models make up Zembo, iQube, NIU and any new group, and each "
                        "group's standard weekly instalment.")},
                {"h": _("Vehicle category rules"),
                 "p": _("Ordered rules that put each bike in one category from its state and tags. The first matching "
                        "rule wins.")},
                {"h": _("Payment category rules"),
                 "p": _("Ordered rules that put each receipt in one category: lease, rental, deposit, battery swap, late "
                        "fee or spare parts.")},
                {"h": _("Exit types"),
                 "p": _("Which closure reasons count as completion, upgrade, voluntary return or repossession. Drives the "
                        "exit split in Customer growth and the repossession panel.")},
                {"h": _("Operational target versions and Import targets"),
                 "p": _("The plan for riders, fleet, collections and default loss. Approving a version locks it.")},
                {"h": _("KPI snapshots and History backfill"),
                 "p": _("The stored history, and the tool that rebuilds it.")},
                {"h": _("Who can see what"),
                 "p": _("Dashboard User can open the four dashboards and this guide. Dashboard Manager can also open "
                        "Configuration.")},
            ]},
            {"key": "limits", "title": _("Known limits"), "items": [
                {"h": _("Learner's permits"), "p": _("Not recorded in Odoo, so learners show as valid or as no licence.")},
                {"h": _("Accident types"), "p": _("The accident record has no type field, so accidents are counted but not split.")},
                {"h": _("Receipts and instalments"),
                 "p": _("The Green Hub app does not link a receipt to the instalment it paid. Receipts are therefore "
                        "categorised by their purpose text, and past arrears are approximate.")},
                {"h": _("Lender repayments"),
                 "p": _("Actual repayments posted in the books. There is no forward repayment schedule.")},
            ]},
        ]

    def _guide_terms(self, s):
        return [
            {"term": _("Active"), "meaning": _("A contract in the state Running or Paused. An active rider has at least one.")},
            {"term": _("Arrears"), "meaning": _("Instalments past their due date and not fully paid, plus unpaid late fees. "
                                                "Instalments not yet due are never arrears.")},
            {"term": _("As of"), "meaning": _("The date a status figure describes.")},
            {"term": _("Credit"), "meaning": _("Money a rider has paid ahead, not yet matched to an instalment.")},
            {"term": _("Days past due (DPD)"), "meaning": _("Days since the due date of the oldest instalment still unpaid.")},
            {"term": _("Default"), "meaning": _("In the Green Hub app, a contract whose arrears reach three times its "
                                                "instalment. Definition used on the dashboards: %(scope)s.", scope=s["default_scope"])},
            {"term": _("EBITDA"), "meaning": _("Earnings before interest, tax, depreciation and amortisation.")},
            {"term": _("Exit"), "meaning": _("A rider who was active at the start of a period and is not at its end.")},
            {"term": _("Favourable"), "meaning": _("Better than plan: higher for income, lower for costs and losses.")},
            {"term": _("First-time rider"), "meaning": _("A rider whose first-ever contract started in the period. In Customer "
                                                      "growth (weekly), a rider not active in any earlier recorded week.")},
            {"term": _("Fleet"), "meaning": _("All vehicles, leaving out test bikes when that option is on.")},
            {"term": _("Instalment"), "meaning": _("One line of a contract's payment schedule, normally weekly.")},
            {"term": _("PAR"), "meaning": _("Portfolio at risk: contracts grouped by how many days late they are.")},
            {"term": _("Pro-rata target"), "meaning": _("The share of a month's target that should be reached by today.")},
            {"term": _("Product group"), "meaning": _("Zembo, iQube, NIU and so on: a set of contract products and vehicle models.")},
            {"term": _("Re-financing"), "meaning": _("An available bike that has had a rider before.")},
            {"term": _("Retention"), "meaning": _("The share of a starting group of riders still active later.")},
            {"term": _("Returning rider"), "meaning": _("A rider who was active before, left, and came back.")},
            {"term": _("Snapshot"), "meaning": _("A stored copy of the figures at a week end or month end.")},
            {"term": _("Target version"), "meaning": _("One set of operational targets: original, revised or forecast.")},
            {"term": _("Write-off"), "meaning": _("An accounting entry that records a defaulted balance as a loss.")},
            {"term": _("YTD / MTD"), "meaning": _("Year to date / month to date.")},
        ]

    @api.model
    def get_guide(self):
        """Explainers for every card and the content of the Guide page."""
        self._check_access()
        s = self._guide_settings()
        return {
            "company": self.env.company.name,
            "dashboards": self._guide_dashboards(),
            "entries": self._guide_entries(s),
            "sections": self._guide_sections(s),
            "terms": self._guide_terms(s),
            "is_manager": self.env.user.has_group("Greenhub_dashboards.group_gh_dashboard_manager"),
        }
