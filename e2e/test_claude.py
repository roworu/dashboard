import json
import os
import re
import sys
import time
from urllib.parse import unquote

from e2e import CODE, PageTest, expect
from e2e.test_terminals import WAIT, TermTest, server_starts

def fake_claude(mcp: str = "", auth: str = "") -> str:
    """The fake claude with custom `mcp list` and `auth status` output."""
    case = (
        'case "$1 $2" in "mcp list") cat <<\'EOF\'\n'
        + mcp
        + "\nEOF\nexit 0;; \"auth status\") cat <<'EOF'\n"
        + auth
        + "\nEOF\nexit 0;; esac"
    )
    return "#!/bin/sh\n" + case + "\n"


def favicon(page) -> str:
    """The page's favicon SVG."""
    return unquote(page.evaluate("document.querySelector('link[rel=icon]').href"))


class ScreenTest(PageTest):
    """The favicon and the notice of a chat that finishes while another view shows."""

    def chat(self) -> str:
        """A new chat; its tab key. It is closed after the test."""
        self.page.click("[data-chat-new]")
        self.page.wait_for_function("view.startsWith('chat:')", timeout=WAIT)
        key = self.page.evaluate("view")
        self.addCleanup(lambda: self.post("/chat/close", {"id": int(key.split(":")[1])}))
        return key

    def say(self, text: str) -> None:
        box = self.page.locator(".chat:not([hidden]) textarea")
        box.fill(text)
        box.press("Enter")

    def test_favicon(self) -> None:
        """The favicon is a gray dot when idle, amber while a chat works and blue while it asks."""
        self.chat()
        has = "c => decodeURIComponent(document.querySelector('link[rel=icon]').href).includes(c)"
        self.assertNotIn("#f59e0b", favicon(self.page))
        self.assertNotIn("#3b82f6", favicon(self.page))
        self.assertIn("#a1a1aa", favicon(self.page))
        self.say("slow one")
        self.page.wait_for_function(has, arg="#f59e0b", timeout=WAIT)
        self.page.wait_for_function(f"c => !({has})(c)", arg="#f59e0b", timeout=WAIT)
        self.say("tool")
        self.page.wait_for_function(has, arg="#3b82f6", timeout=WAIT)
        self.page.click("[data-chat-allow]")
        expect(self.page.locator(".chat:not([hidden]) .cst")).to_have_text("idle", timeout=WAIT)
        self.assertIn("#a1a1aa", favicon(self.page))

    def test_finished_while_away_rings(self) -> None:
        """Work that ends while another view shows: a notice and a bell until you look."""
        key = self.chat()
        self.say("slow one")
        expect(self.page.locator(".chat:not([hidden]) .cst")).to_have_text("working", timeout=WAIT)
        self.page.click("#bar a[data-v=tasks]")
        msg = self.page.locator(f"#msg[data-tab='{key}']")
        expect(msg).to_contain_text("finished", timeout=WAIT)
        tab = self.page.locator(f"#tabs a.tab[data-v='{key}']")
        expect(tab).to_have_class(re.compile(r"\bneeds\b"))
        tab.click()  # looking at it clears the bell
        expect(tab).not_to_have_class(re.compile(r"\bneeds\b"))

    def test_an_ask_while_away_notifies_and_the_notice_opens_the_tab(self) -> None:
        key = self.chat()
        self.page.click("#bar a[data-v=tasks]")  # look elsewhere, then the agent asks
        self.post("/chat/send", {"id": int(key.split(":")[1]), "text": "tool"})
        msg = self.page.locator(f"#msg[data-tab='{key}']")
        expect(msg).to_contain_text("asks you", timeout=WAIT)
        msg.click()
        self.page.wait_for_function("k => view === k", arg=key)
        expect(msg).to_be_hidden()
        self.page.click("[data-chat-deny]")
        expect(self.page.locator(".chat:not([hidden]) .cst")).to_have_text("idle", timeout=WAIT)

class KeyTest(TermTest):
    """Terminal keys: Shift+Enter sends ESC CR, Alt+digit is the browser's, Ctrl+Shift+C copies the selection."""

    def test_shift_enter_and_alt_digit(self) -> None:
        tid = self.open_new()
        self.type_line(tid, "cat -v")
        self.page.keyboard.press("Shift+Enter")
        self.wait_screen(tid, "^[")
        self.page.evaluate(
            "addEventListener('keydown', e => { if (e.code === 'Digit1') window.altPrevented = e.defaultPrevented; })"
        )
        if sys.platform != "darwin":  # macOS: Option+1 is the page's tab hotkey (test_page), Option+X types a symbol
            self.page.keyboard.press("Alt+Digit1")  # Firefox on Linux: its own tab 1
            self.assertIs(self.page.evaluate("window.altPrevented"), False)
            self.page.keyboard.press("Alt+KeyX")  # other Alt keys still reach the terminal
            self.page.keyboard.press("Enter")
            self.wait_screen(tid, "^[x")
        self.assertNotIn("^[1", self.screen(tid))
        self.page.keyboard.press("Control+c")
        self.wait_screen(tid, "^C")  # the tty drops input that comes before it handles ^C
        self.type_line(tid, "echo after-$((2+3))")
        self.wait_screen(tid, "after-5")

    def test_copy(self) -> None:
        self.ctx.grant_permissions(
            ["clipboard-read", "clipboard-write"], origin=self.srv.url
        )
        tid = self.open_new()
        self.type_line(tid, "echo copy-me-$((7*6))")
        self.wait_screen(tid, "copy-me-42")
        has = (
            "async () => (await navigator.clipboard.readText()).includes('copy-me-42')"
        )
        self.page.evaluate("id => terms[id].term.selectAll()", tid)
        self.page.wait_for_function(has)  # selecting copies
        self.page.evaluate("navigator.clipboard.writeText('other')")
        self.page.keyboard.press("Control+Shift+KeyC")
        self.page.wait_for_function(has)
        self.type_line(tid, "echo still-$((1+1))")  # the shell got no ^C
        self.wait_screen(tid, "still-2")


class TermSettingsTest(TermTest):
    """Settings → Terminal: options apply to open tabs at once, are kept, and reset; auto theme follows the page."""

    def opt(self, tid: str, key: str):
        return self.page.evaluate(f"id => terms[id].term.options.{key}", tid)

    def field(self, k: str):
        return self.page.locator(f"[data-set=term][data-term-key={k}]")

    def test_change_and_reset(self) -> None:
        tid = self.open_new()
        self.page.click("#bar a[data-v=settings]")
        self.page.click("[data-setpane=term]")
        self.field("size").fill("16")
        self.field("size").blur()
        self.field("theme").select_option("solarized-dark")
        self.field("cursorStyle").select_option("bar")
        self.field("lineHeight").fill("")
        self.field("lineHeight").blur()  # an empty number is ignored
        self.assertEqual(self.opt(tid, "fontSize"), 16)
        self.assertEqual(self.opt(tid, "theme.background"), "#002b36")
        self.assertEqual(self.opt(tid, "cursorStyle"), "bar")
        self.assertEqual(self.opt(tid, "lineHeight"), 1)
        saved = json.loads(self.page.evaluate("localStorage.getItem('liteSettings')"))[
            "term"
        ]
        self.assertEqual((saved["size"], saved["theme"]), (16, "solarized-dark"))
        self.page.reload()
        expect(self.field("size")).to_have_value("16")
        self.page.click("[data-termreset]")
        expect(self.field("size")).to_have_value("13")
        self.assertEqual(self.opt(tid, "fontSize"), 13)

    def test_auto_theme_follows_page(self) -> None:
        tid = self.open_new()
        self.page.click("#bar a[data-v=settings]")
        self.page.click("[data-setpane=look]")
        self.page.select_option("[data-set=theme]", "dark")
        self.assertEqual(self.opt(tid, "theme.background"), "#1f1f22")
        self.page.select_option("[data-set=theme]", "light")
        self.assertEqual(self.opt(tid, "theme.background"), "#ffffff")
        self.page.select_option("[data-set=theme]", "")


class ClaudeInfoTest(PageTest):
    """The MCP view and the Claude account in Settings, from the fake `claude mcp list` / `claude auth status`."""

    def test_mcp(self) -> None:
        self.addCleanup(
            lambda: self.page.evaluate("fetch('/data?src=ai.mcp&fresh=1')")
        )  # later tests see the plain fake
        # A check still running (started with the old fake) would end with its list, and no new one starts while it runs.
        self.page.wait_for_function("fetch('/data?src=ai.mcp').then(r => r.json()).then(d => !d.checking)", polling=200, timeout=WAIT)
        self.fake(
            "claude",
            fake_claude(
                mcp="claude.ai Gmail: https://gmail.mcp.claude.com/mcp - ✓ Connected\n"
                "fs: npx -y mcp-fs - ✓ Connected\n"
                "jira: https://jira.example/mcp - ✗ Failed to connect\n"
                "Checking MCP server health…"
            ),
        )
        self.page.click("#bar a[data-v=mcp]")
        self.page.evaluate("draw(true)")
        rows = self.page.locator("#view .group.mcp .srow:has(.dot)")  # the agent's own servers
        expect(rows.locator(".mname")).to_have_text(["fs", "jira", "Gmail"], timeout=WAIT)  # sorted, claude.ai ones last; "claude.ai " is cut
        expect(rows.filter(has_text="Gmail").locator(".badge.ok")).to_have_text("connected")
        expect(rows.filter(has_text="Gmail").locator("small")).to_have_text("claude.ai")
        expect(rows.filter(has_text="fs").locator("small")).to_have_text("npx -y mcp-fs")
        expect(rows.filter(has_text="jira").locator(".badge.bad")).to_have_text("Failed to connect")
        expect(self.page.locator("#view h3.mcph", has_text="Claude")).to_contain_text("2 connected · 1 failed")
        expect(rows.locator("[data-aimcpuse]")).to_have_count(0)  # the agent's own servers are only listed
        # a server added for dashboard tabs: listed with its command line, a row in each agent, off for one, edited, removed
        self.addCleanup(lambda: self.post("/ai/mcp/del", {"name": "excalidraw"}))
        form = self.page.locator("#view form[data-form=aimcpadd]")
        form.locator("[name=name]").fill("excalidraw")
        form.locator("[name=cmd]").fill("A=1 npx -y mcp-excalidraw-server")
        form.locator("button").click()
        own = self.page.locator("#view .srow", has=self.page.locator("[data-aimcpdel]"))
        expect(own.locator("small")).to_have_text("A=1 npx -y mcp-excalidraw-server", timeout=WAIT)
        use = self.page.locator("#view [data-aimcpsrv=excalidraw]").first
        use.uncheck()
        expect(self.page.locator("#view .srow.off", has=self.page.locator("[data-aimcpsrv=excalidraw]"))).to_have_count(1, timeout=WAIT)
        own.locator("[data-aimcpedit]").click()
        expect(form.locator("[name=cmd]")).to_have_value("A=1 npx \\\n  -y mcp-excalidraw-server")  # a new line before each option
        form.locator("[name=cmd]").fill("npx \\\n  -y\nmcp-excalidraw-server")
        form.locator("button").click()
        expect(own.locator("small")).to_have_text("npx -y mcp-excalidraw-server", timeout=WAIT)
        own.locator("[data-aimcpdel]").click()
        expect(own).to_have_count(0, timeout=WAIT)

    def account(self, auth: str):
        """The Settings view with this `claude auth status` answer."""
        self.addCleanup(lambda: self.page.evaluate("fetch('/ai/status?fresh=1')"))
        self.fake("claude", fake_claude(auth=auth))
        self.page.evaluate("fetch('/ai/status?fresh=1')")  # the account is cached
        self.page.click("#bar a[data-v=settings]")
        self.page.click(".aiag[data-aiag=claude]")  # the account shows for the picked agent
        return self.page.locator(".aipanel")

    def test_account_logged_in(self) -> None:
        p = self.account(
            json.dumps(
                {
                    "loggedIn": True,
                    "email": "dev@example.com",
                    "orgName": "Acme",
                    "subscriptionType": "max",
                    "authMethod": "claude.ai",
                    "apiProvider": "firstParty",
                    "loginExpiresAt": "2027-01-02T03:04:05Z",
                }
            )
        )
        for k, v in (
            ("Logged in", "dev@example.com"),
            ("Organization", "Acme"),
            ("Plan", "max"),
            ("Login method", "claude.ai"),
        ):
            expect(p.locator(".srow.kv", has_text=k)).to_contain_text(v)
        expect(self.page.locator(".aiag[data-aiag=claude]")).to_contain_text(
            "cloud · max plan"
        )

    def test_account_not_json(self) -> None:
        p = self.account("Error: not logged in")
        expect(p.locator(".badge.bad")).to_have_text("Not logged in")
        expect(p).to_contain_text("Error: not logged in")


class UpdatedTest(TermTest):
    """When the code changes the server restarts and the page reloads itself."""

    def test_page_reloads(self) -> None:
        build = self.page.evaluate("BUILD")
        self.page.evaluate("window.__mark = 1")
        starts = server_starts()
        with self.page.expect_event("load", timeout=60_000):
            f = CODE / "dash" / "ext" / "links.py"
            t = max(f.stat().st_mtime, time.time()) + 5
            os.utime(f, (t, t))
        end = time.time() + 60
        while server_starts() == starts and time.time() < end:
            time.sleep(0.2)  # the new process prints its address once it serves
        self.assertGreater(server_starts(), starts)
        self.assertIsNone(self.page.evaluate("window.__mark"))
        self.assertNotEqual(self.page.evaluate("BUILD"), build)
        expect(self.page.locator("#tabs .proj[data-proj=ws]")).to_be_visible()
