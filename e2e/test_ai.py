import json
import time

from e2e import TMP, PageTest, expect, fake
from e2e.test_core import OwnDashTest


def pick(page, agent: str) -> None:
    """Settings, with this agent picked."""
    page.click("#bar a[data-v=settings]")
    page.click(f".aiag[data-aiag={agent}]")
    expect(page.locator(".aiag.on")).to_have_attribute("data-aiag", agent)


class SettingsTest(PageTest):
    """Settings → AI agent on the shared server: agent cards and the dashboard tools switch."""

    def setUp(self) -> None:
        super().setUp()
        self.addCleanup(lambda: self.post("/agent/use", {"agent": "claude"}))  # the default
        self.addCleanup(lambda: self.post("/ai/mcp", {"agent": "claude", "on": True}))
        self.page.click("#bar a[data-v=settings]")

    def test_cards_and_switch(self) -> None:
        p = self.page
        expect(p.locator(".aiag[data-aiag=claude], .aiag[data-aiag=codex]")).to_have_count(2)  # Claude, and the fake Codex that is installed (other agents of this machine may show too)
        expect(p.locator(".aiag.on")).to_have_attribute("data-aiag", "claude")  # the default
        expect(p.locator(".aiag[data-aiag=claude]")).to_contain_text("not logged in")  # each card says its state
        expect(p.locator(".aiag[data-aiag=codex]")).to_contain_text("ready")
        panel = p.locator(".aipanel")
        expect(panel.locator("h4").first).to_have_text("Claude settings")  # only the selected agent's settings
        expect(panel).to_contain_text("not logged in")
        ck = panel.locator("[data-aimcp]")
        expect(ck).to_be_checked()  # on by default
        ck.click()
        expect(p.locator("#msg")).to_contain_text("Dashboard tools off for Claude")
        expect(ck).not_to_be_checked()
        pick(p, "codex")
        expect(panel.locator("h4").first).to_have_text("Codex settings")
        expect(ck).to_be_checked()  # per agent
        expect(panel.locator("input[name=cmd]")).to_have_attribute("placeholder", "CODEX_HOME=~/.codex-work codex")
        expect(panel).to_contain_text("codex login")  # how to sign in
        pick(p, "claude")
        expect(ck).not_to_be_checked()  # kept


class CommandTest(OwnDashTest):
    """Settings → AI agent → Command: env vars, program and flags reach the agent's program."""

    def test_command(self) -> None:
        log = TMP / "codex-log"
        log.unlink(missing_ok=True)
        d = self.dash(env={"FAKE_LOG": str(log)})
        page = self.open(d)
        pick(page, "codex")
        cmd = page.locator(".aipanel input[name=cmd]")
        cmd.fill("FAKE_FLAG=1 codex 'unclosed")
        cmd.press("Enter")
        expect(page.locator("#msg.err")).to_contain_text("Bad command")
        cmd.fill("FAKE_FLAG=1 codex --thinking high")
        page.locator(".aipanel button.primary").click()
        expect(page.locator("#msg")).to_contain_text("Codex command saved")
        expect(page.locator(".aiag[data-aiag=codex]")).to_contain_text("FAKE_FLAG=1 codex --thinking high")
        res = page.evaluate("post('/agent', {kind: 'root', project: 'ws', agent: 'codex', extra: 'hi'}).then(r => (handle(r), r))")
        self.assertIn("Started Codex", res["toast"]["title"])
        for _ in range(100):  # the app-server starts with the first message
            if log.exists():
                break
            time.sleep(0.1)
        first = json.loads(log.read_text().splitlines()[0])
        self.assertEqual((first["start"], first["flags"]), (["--thinking", "high", "app-server"], {"FAKE_FLAG": "1"}))
        page.click("#bar a[data-v=settings]")  # the new tab took the view
        cmd.fill("")
        cmd.press("Enter")
        expect(page.locator(".aiag[data-aiag=codex] small")).to_contain_text("ready")


class AccountTest(OwnDashTest):
    """The Claude account comes from `claude auth status`; a fresh dashboard per case (the answer is cached)."""

    def account(self, script: str):
        self.addCleanup(fake("claude", script))
        page = self.open(self.dash())
        pick(page, "claude")
        return page.locator(".aipanel")

    def test_logged_in(self) -> None:
        p = self.account("#!/bin/sh\necho '" + json.dumps({"loggedIn": True, "email": "dev@example.com", "orgName": "Acme",
                         "subscriptionType": "max", "authMethod": "claude.ai", "apiProvider": "firstParty",
                         "loginExpiresAt": "2030-01-02T03:04:05Z"}) + "'\n")
        for v in ("dev@example.com", "Acme", "max plan", "in use"):
            expect(p.locator(".group label", has_text="Default")).to_contain_text(v)
        expect(p.page.locator(".aiag[data-aiag=claude]")).to_contain_text("ready")

    def test_logins_add_switch_remove(self) -> None:
        p = self.account("#!/bin/sh\necho '" + json.dumps({"loggedIn": True, "email": "dev@example.com"}) + "'\n")
        p.locator("form[data-form=ailoginadd] input[name=name]").fill("Work")
        p.locator("form[data-form=ailoginadd] button").click()
        work = p.locator(".group label", has_text="Work")
        expect(work).to_contain_text(".claude-work")
        work.locator("input[data-ailoginuse]").check()
        expect(work).to_contain_text("in use")
        expect(p.locator(".group label", has_text="Default")).not_to_contain_text("in use")
        work.locator("[data-ailogindel]").click(force=True)
        expect(p.locator(".group label", has_text="Work")).to_have_count(0)
        expect(p.locator(".group label", has_text="Default")).to_contain_text("in use")  # back to the default

    def test_unreadable_answer(self) -> None:
        p = self.account("#!/bin/sh\necho 'boom: no json'\nexit 3\n")
        expect(p).to_contain_text("not logged in")
        expect(p).to_contain_text("boom: no json")
