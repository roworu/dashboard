import json
import subprocess

from e2e import PageTest, expect, fake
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
        self.addCleanup(lambda: self.post("/agent/use", {"agent": "claude"}))
        self.addCleanup(lambda: self.post("/ai/mcp", {"agent": "claude", "on": True}))
        self.page.click("#bar a[data-v=settings]")

    def test_cards_and_switch(self) -> None:
        p = self.page
        expect(p.locator(".aiag")).to_have_count(2)
        expect(p.locator(".aiag.on")).to_have_attribute("data-aiag", "claude")
        expect(p.locator(".aiag[data-aiag=claude]")).to_contain_text("not logged in")  # each card says its state
        expect(p.locator(".aiag[data-aiag=pi]")).to_contain_text("ready")
        panel = p.locator(".aipanel")
        expect(panel.locator("h4").first).to_have_text("Claude settings")  # only the selected agent's settings
        expect(panel).to_contain_text("Not logged in")
        ck = panel.locator("[data-aimcp]")
        expect(ck).to_be_checked()  # on by default
        ck.click()
        expect(p.locator("#msg")).to_contain_text("Dashboard tools off for Claude")
        expect(ck).not_to_be_checked()
        pick(p, "pi")
        expect(panel.locator("h4").first).to_have_text("pi settings")
        expect(ck).to_be_checked()  # per agent
        expect(panel.locator("input[name=cmd]")).to_have_attribute("placeholder", "PI_OFFLINE=1 pi --thinking high")
        pick(p, "claude")
        expect(ck).not_to_be_checked()  # kept


class CommandTest(OwnDashTest):
    """Settings → AI agent → Command: env vars, program and flags reach new tabs of that agent."""

    def test_command(self) -> None:
        d = self.dash()
        page = self.open(d)
        pick(page, "pi")
        cmd = page.locator(".aipanel input[name=cmd]")
        cmd.fill("PI_OFFLINE=1 pi 'unclosed")
        cmd.press("Enter")
        expect(page.locator("#msg.err")).to_contain_text("Bad command")
        cmd.fill("PI_OFFLINE=1 pi --thinking high")
        page.locator(".aipanel button.primary").click()
        expect(page.locator("#msg")).to_contain_text("pi command saved")
        expect(page.locator(".aiag[data-aiag=pi]")).to_contain_text("PI_OFFLINE=1 pi --thinking high")
        res = page.evaluate("post('/agent', {kind: 'root', project: 'ws'}).then(r => (handle(r), r))")
        self.assertIn("Started pi", res["toast"]["title"])
        out = subprocess.run(["tmux", "-L", d.tmux_sock, "list-panes", "-a", "-F", "#{pane_start_command}"],
                             capture_output=True, text=True, check=False).stdout
        self.assertRegex(out, r"/usr/bin/env PI_OFFLINE=1 pi --thinking high .*-n pi")
        page.click("#bar a[data-v=settings]")  # the new tab took the view
        cmd.fill("")
        cmd.press("Enter")
        expect(page.locator(".aiag[data-aiag=pi] small")).to_have_text("ready")


class AccountTest(OwnDashTest):
    """The Claude account comes from `claude auth status`; a fresh dashboard per case (the answer is cached)."""

    def account(self, script: str):
        self.addCleanup(fake("claude", script))
        page = self.open(self.dash())
        page.click("#bar a[data-v=settings]")
        return page.locator(".aipanel")

    def test_logged_in(self) -> None:
        p = self.account("#!/bin/sh\necho '" + json.dumps({"loggedIn": True, "email": "dev@example.com", "orgName": "Acme",
                         "subscriptionType": "max", "authMethod": "claude.ai", "apiProvider": "firstParty",
                         "loginExpiresAt": "2030-01-02T03:04:05Z"}) + "'\n")
        for k, v in (("Logged in", "dev@example.com"), ("Organization", "Acme"), ("Plan", "max"), ("Valid until", "2030"),
                     ("Login method", "claude.ai"), ("Provider", "firstParty")):
            expect(p.locator(".srow.kv", has_text=k)).to_contain_text(v)
        expect(p.page.locator(".aiag[data-aiag=claude]")).to_contain_text("ready")

    def test_unreadable_answer(self) -> None:
        p = self.account("#!/bin/sh\necho 'boom: no json'\nexit 3\n")
        expect(p).to_contain_text("Not logged in")
        expect(p).to_contain_text("boom: no json")
