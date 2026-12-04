"""Decision D17 (4 Dec 2026): access per dashboard. Everyone who could open the dashboards keeps all four."""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    base = env.ref("Greenhub_dashboards.group_gh_dashboard_user")
    for key in ("riders", "portfolio", "collections", "budget"):
        group = env.ref("Greenhub_dashboards.group_gh_dash_%s" % key)
        group.write({"user_ids": [(4, uid) for uid in (base.all_user_ids if "all_user_ids" in base._fields else base.user_ids).ids]})
