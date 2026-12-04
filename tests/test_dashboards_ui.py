from odoo.tests import HttpCase, tagged

RENDER_JS = """
    const wait = async (test, what) => {
        for (let i = 0; i < 150; i++) {
            const el = test();
            if (el) { return el; }
            await new Promise((r) => setTimeout(r, 100));
        }
        throw new Error("timed out waiting for " + what);
    };
    (async () => {
        await wait(() => document.querySelector(".gh .gh-title"), "dashboard title");
        if (document.querySelector(".gh .gh-fatal")) { throw new Error("dashboard failed: " + document.querySelector(".gh .gh-fatal").textContent); }
        const errors = [...document.querySelectorAll(".gh .gh-panel-error")].filter((e) => !/Showing the week/.test(e.textContent));
        if (errors.length) { throw new Error("panel error: " + errors[0].textContent); }
        if (!document.querySelectorAll(".gh .gh-tile").length) { throw new Error("no KPI tiles"); }
        const codes = [...document.querySelectorAll(".gh .gh-codes-toggle")][0];
        codes.click();
        await wait(() => document.querySelector(".gh .show-codes"), "KPI codes toggle");
        console.log("test successful");
    })().catch((e) => console.error(e.message));
"""


@tagged("post_install", "-at_install")
class TestDashboardsUi(HttpCase):

    def _open(self, xmlid):
        action = self.env.ref(xmlid)
        self.browser_js(f"/odoo/action-{action.id}", RENDER_JS, login="admin", timeout=120)

    def test_portfolio_renders(self):
        self._open("Greenhub_dashboards.action_gh_portfolio_dashboard")

    def test_collections_renders(self):
        self._open("Greenhub_dashboards.action_gh_collections_dashboard")

    def test_budget_renders(self):
        self._open("Greenhub_dashboards.action_gh_budget_dashboard")


WIDTH_JS = """
    const wait = async (test, what) => {
        for (let i = 0; i < 150; i++) {
            const el = test();
            if (el) { return el; }
            await new Promise((r) => setTimeout(r, 100));
        }
        throw new Error("timed out waiting for " + what);
    };
    (async () => {
        await wait(() => document.querySelector(".gh .gh-title"), "dashboard title");
        await wait(() => document.querySelector(".gh .gh-tile"), "KPI tiles");
        // let the charts draw after the data arrives
        await new Promise((r) => setTimeout(r, 800));
        const gh = document.querySelector(".gh");
        const body = document.querySelector(".gh .gh-body");
        if (!body) { throw new Error("no .gh-body"); }
        if (window.innerWidth < 1900) { throw new Error("viewport is only " + window.innerWidth + "px wide"); }
        const ghW = gh.clientWidth, bodyW = body.getBoundingClientRect().width;
        if (bodyW < 0.95 * ghW) {
            throw new Error(`.gh-body is ${Math.round(bodyW)}px of a ${ghW}px page (${Math.round(100 * bodyW / ghW)}%)`);
        }
        // every chart is drawn at its card's real width, not scaled up from a narrower drawing
        for (const svg of document.querySelectorAll(".gh svg.ch")) {
            const host = svg.parentElement;
            const drawn = +svg.getAttribute("viewBox").split(" ")[2];
            const shown = svg.getBoundingClientRect().width;
            if (host.clientWidth && shown < 0.95 * host.clientWidth) {
                throw new Error(`chart is ${Math.round(shown)}px in a ${host.clientWidth}px card`);
            }
            if (shown && Math.abs(drawn - shown) > 2) {
                throw new Error(`chart drawn ${drawn}px wide but shown ${Math.round(shown)}px`);
            }
        }
        console.log("test successful");
    })().catch((e) => console.error(e.message));
"""


@tagged("post_install", "-at_install")
class TestDashboardsWideScreen(HttpCase):
    """On a 1920px monitor the dashboards use the full width (no empty side gutters)."""

    browser_size = "1920x1080"

    def _open(self, xmlid):
        action = self.env.ref(xmlid)
        self.browser_js(f"/odoo/action-{action.id}", WIDTH_JS, login="admin", timeout=120)

    def test_wide_riders(self):
        self._open("Greenhub_dashboards.action_gh_riders_dashboard")

    def test_wide_portfolio(self):
        self._open("Greenhub_dashboards.action_gh_portfolio_dashboard")

    def test_wide_collections(self):
        self._open("Greenhub_dashboards.action_gh_collections_dashboard")

    def test_wide_budget(self):
        self._open("Greenhub_dashboards.action_gh_budget_dashboard")
