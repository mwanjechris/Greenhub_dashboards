"""Collections round 2 (client feedback 1 Dec 2026).

* D4: "in default" = running/paused contracts whose payment status is Default. Existing settings move to
  default_scope = payment_state; balances on terminated defaulted contracts get their own line on the dashboards.
* D14: lender loan accounts in settings are completed with the liability accounts named as borrowing (loan,
  financing) in the same account group (or, without a group, the same first four code digits) as the ones already
  picked. What is added is logged.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    configs = env["gh.dashboard.config"].search([])
    moved = configs.filtered(lambda c: c.default_scope != "payment_state")
    if moved:
        moved.write({"default_scope": "payment_state"})
        _logger.info("Green Hub dashboards: default_scope set to payment_state for %s", moved.mapped("company_id.name"))
    for config in configs:
        added = config._expand_loan_accounts()
        if added:
            _logger.info("Green Hub dashboards: lender loan accounts added for %s: %s", config.company_id.name,
                         ", ".join(added.mapped("display_name")))
        else:
            _logger.info("Green Hub dashboards: no lender loan account to add for %s", config.company_id.name)
