"""Decisions D1/D2 (4 Dec 2026): risk bands in fixed UGX for every product, On track = zero arrears only.
Stored snapshots are re-classified so history and today follow one definition."""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    env["gh.dashboard.config"].sudo().search([]).write({"risk_band_basis": "ugx"})
    env["gh.history.service"]._recompute_risk_categories()
