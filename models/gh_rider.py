"""Permit type on the rider (round2-riders, D3 / R7, decision D8).

Green Hub's rider record has no way to say a rider rides on a learner's permit, so the licence panel adds this
one field. Until Green Hub fills it in, the "Learner's permit" group shows 0.
"""
from odoo import fields, models


class GhRider(models.Model):
    _inherit = "rider"

    gh_permit_type = fields.Selection(
        [("full", "Full licence"), ("learner", "Learner's permit")],
        string="Permit type", tracking=True,
        help="Learner's permit puts the rider in the Learner's permit group of the Riders dashboard licence panel, "
             "whatever the licence dates say.",
    )
