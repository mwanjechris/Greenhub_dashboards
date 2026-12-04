"""Riders & Customers round 2 (client feedback 1-3 Dec 2026), for databases already on the module.

1. Decision D10 (A8 / R3): TVS "ALPHA E-HLX" and WYLEX "ROROSHIP DUAL" each get their own product group.
   The models are found here, once, by model name AND brand name; KPI code never matches names. A model that is
   absent is skipped silently; a model already in another group is moved to its own group; a group of that name is
   reused, so running this twice changes nothing.
2. Decision D7 (D2 / R6): when no incident types are set, propose the workshop service types whose name contains
   "incident" or "accident" (the same setup helper the settings page offers). A Manager reviews them.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)

NEW_GROUPS = [("TVS", "ALPHA E-HLX"), ("WYLEX", "ROROSHIP DUAL")]


def _free_slot(env):
    from odoo.addons.Greenhub_dashboards.models.gh_mapping import COLOR_SLOTS
    used = set(env["gh.product.group"].search([]).mapped("color_slot"))
    for slot, _label in COLOR_SLOTS:
        if slot not in used:
            return slot
    return COLOR_SLOTS[-1][0]


def split_vehicle_groups(env):
    Model = env["fleet.vehicle.model"].with_context(active_test=False)
    Group = env["gh.product.group"].with_context(active_test=False)
    created = Group.browse()
    for brand, name in NEW_GROUPS:
        models = Model.search([("name", "=ilike", name), ("brand_id.name", "=ilike", brand)])
        if not models:
            continue
        group_name = f"{brand} {name}"
        group = Group.search([("name", "=", group_name)], limit=1)
        if not group:
            last = Group.search([], order="sequence desc", limit=1)
            group = Group.create({"name": group_name, "color_slot": _free_slot(env),
                                  "sequence": (last.sequence if last else 0) + 10})
            created |= group
        for other in Group.search([("vehicle_model_ids", "in", models.ids), ("id", "!=", group.id)]):
            other.vehicle_model_ids = [(3, m.id) for m in models]
        group.vehicle_model_ids = [(4, m.id) for m in models]
        _logger.info("Green Hub: vehicle model(s) %s now in product group %s", models.mapped("display_name"), group_name)
    return created


def seed_incident_types(env):
    for config in env["gh.dashboard.config"].search([]):
        if not config.incident_service_type_ids:
            config.action_suggest_incident_types()


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    split_vehicle_groups(env)
    seed_incident_types(env)
