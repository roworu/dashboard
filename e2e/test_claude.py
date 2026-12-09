import json
import os
import re
import shutil
import signal
import subprocess
import time
import unittest
import urllib.request
import uuid
from pathlib import Path
from urllib.parse import unquote

import e2e
from e2e import (
    BIN,
    CODE,
    HOME,
    TMP,
    WS,
    PageTest,
    browser,
    expect,
    python,
    track,
    write,
)
from e2e.test_terminals import WAIT, TermTest, server_starts

MCP_AUTH = 'case "$1 $2" in "mcp list"|"auth status") echo "{}"; exit 0;; esac'
# The harness fake agent plus screens for the tab status: "sub" lists two running subagents under the prompt
# (and the main one, which does not count), "shell" starts a tool command like Claude's Bash tool, "noshell" ends it.
FAKE_SCREENS = e2e.FAKE_AGENT.replace(
    '    ask) echo "Do you want to proceed?";;',
    """    ask) echo "Do you want to proceed?";;
    sub) printf '  ● main  this session\\n  ◯ general-purpose  Sleep test agent\\n❯ ◯ Explore  Find files\\n';;
    shell) bash -c 'sleep 120; : /.claude/shell-snapshots/snap-e2e' & kid=$!;;
    noshell) kill "$kid" 2>/dev/null; echo "shell ended";;""",
)


def fake_claude(mcp: str = "", auth: str = "") -> str:
    """The fake claude with custom `mcp list` and `auth status` output."""
    case = (
        'case "$1 $2" in "mcp list") cat <<\'EOF\'\n'
        + mcp
        + "\nEOF\nexit 0;; \"auth status\") cat <<'EOF'\n"
        + auth
        + "\nEOF\nexit 0;; esac"
    )
    return FAKE_SCREENS.replace(MCP_AUTH, case)


def favicon(page) -> str:
    return unquote(page.evaluate("document.querySelector('link[rel=icon]').href"))


class ScreenTest(TermTest):
    """Agent tab states from its screen: subagents and shells it waits on, the spinner, the browser tab icon."""

    def setUp(self) -> None:
        super().setUp()
        self.fake("claude", FAKE_SCREENS)

    def agent(self) -> tuple[str, object]:
        tid = self.open_new("session")
        self.wait_screen(tid, "fake-agent")
        sub = self.tab(tid).locator(".sub")
        expect(sub).to_have_text("idle", timeout=WAIT)
        return tid, sub

    def test_subagents(self) -> None:
        tid, sub = self.agent()
        self.type_line(tid, "sub")
        expect(sub).to_have_text(
            "waiting on 2 agents", timeout=WAIT
        )  # "● main" is not one
        expect(self.tab(tid)).to_have_class(re.compile(r"\bbusy\b"))
        self.type_line(tid, "clear")
        expect(sub).to_have_text("idle", timeout=WAIT)

    def test_shells(self) -> None:
        tid, sub = self.agent()
        self.type_line(tid, "shell")
        self.addCleanup(subprocess.run, ["pkill", "-f", "snap-e2e"], check=False)
        expect(sub).to_have_text("waiting on 1 shell", timeout=WAIT)
        expect(self.tab(tid)).to_have_class(re.compile(r"\bbusy\b"))
        self.type_line(tid, "sub")
        expect(sub).to_have_text("waiting on 2 agents, 1 shell", timeout=WAIT)
        self.type_line(tid, "noshell")
        expect(sub).to_have_text("idle", timeout=WAIT)

    def test_spinner_and_favicon(self) -> None:
        tid, _ = self.agent()
        icon = self.tab(tid).locator(".tic")
        self.assertNotIn("#f59e0b", favicon(self.page))
        self.assertNotIn("#3b82f6", favicon(self.page))
        self.type_line(tid, "busy")
        expect(icon.locator(".spin")).to_have_css(
            "opacity", "1", timeout=WAIT
        )  # the icon turns into its spinner
        expect(icon.locator(".ticon")).to_have_css("opacity", "0")
        self.page.wait_for_function(
            "() => decodeURIComponent(document.querySelector('link[rel=icon]').href).includes('#f59e0b')"
        )
        expect(self.tab(tid).locator(".sub")).to_have_text("idle", timeout=WAIT)
        expect(icon.locator(".ticon")).to_have_css("opacity", "1")
        self.page.wait_for_function(
            "() => !decodeURIComponent(document.querySelector('link[rel=icon]').href).includes('#f59e0b')"
        )
        self.type_line(tid, "ask")
        expect(self.tab(tid).locator(".sub")).to_have_text("asks you", timeout=WAIT)
        expect(icon.locator(".spin")).to_have_css(
            "opacity", "0"
        )  # no spinner while it asks
        self.page.wait_for_function(
            "() => decodeURIComponent(document.querySelector('link[rel=icon]').href).includes('#3b82f6')"
        )
        self.type_line(tid, "ok")
        expect(self.tab(tid).locator(".sub")).to_have_text("idle", timeout=WAIT)

    def test_finished_while_away_rings(self) -> None:
        tid, sub = self.agent()
        self.type_line(tid, "busy")
        expect(sub).to_have_text("working", timeout=WAIT)
        self.page.locator("#tabs .tab.fixed").first.click()
        toast = self.page.locator(f"#toasts .toast[data-tab='{tid}']")
        expect(toast).to_contain_text("finished", timeout=WAIT)
        expect(self.tab(tid)).to_have_class(re.compile(r"\bbell\b"))
        expect(sub).to_have_text("needs you")
        self.tab(tid).click()  # looking at it clears the bell and the toast
        expect(self.tab(tid)).not_to_have_class(re.compile(r"\bbell\b"))
        expect(toast).to_have_count(0)


class KeyTest(TermTest):
    """Terminal keys: Shift+Enter sends ESC CR, Ctrl+Shift+C copies the selection; selecting copies too."""

    def test_shift_enter(self) -> None:
        tid = self.open_new("Shell")
        self.type_line(tid, "cat -v")
        self.page.keyboard.press("Shift+Enter")
        self.wait_screen(tid, "^[")
        self.page.keyboard.press("Control+c")
        self.type_line(tid, "echo after-$((2+3))")
        self.wait_screen(tid, "after-5")

    def test_alt_digit_left_to_browser(self) -> None:
        tid = self.open_new("Shell")
        self.type_line(tid, "cat -v")
        self.page.evaluate("addEventListener('keydown', e => { if (e.code === 'Digit1') window.altPrevented = e.defaultPrevented; })")
        self.page.keyboard.press("Alt+Digit1")  # Firefox on Linux: its own tab 1
        self.assertIs(self.page.evaluate("window.altPrevented"), False)
        self.page.keyboard.press("Alt+KeyX")  # other Alt keys still reach the terminal
        self.page.keyboard.press("Enter")
        self.wait_screen(tid, "^[x")
        self.assertNotIn("^[1", self.screen(tid))
        self.page.keyboard.press("Control+c")

    def test_copy(self) -> None:
        self.ctx.grant_permissions(
            ["clipboard-read", "clipboard-write"], origin=self.srv.url
        )
        tid = self.open_new("Shell")
        self.type_line(tid, "echo copy-me-$((7*6))")
        self.wait_screen(tid, "copy-me-42")
        self.page.evaluate("id => terms[id].term.selectAll()", tid)
        self.page.wait_for_function(
            "async () => (await navigator.clipboard.readText()).includes('copy-me-42')"
        )  # selecting copies
        self.page.evaluate("navigator.clipboard.writeText('other')")
        self.page.keyboard.press("Control+Shift+KeyC")
        self.page.wait_for_function(
            "async () => (await navigator.clipboard.readText()).includes('copy-me-42')"
        )
        self.type_line(tid, "echo still-$((1+1))")  # the shell got no ^C
        self.wait_screen(tid, "still-2")


class TermSettingsTest(TermTest):
    """Settings → Terminal: options apply to open tabs at once, reset, the font list and the font scan."""

    def section(self):
        self.page.locator("#tabs .tab.fixed[data-id=settings]").click()
        return self.page.locator(".setsec:has(h3:text-is('Terminal'))")

    def opt(self, tid: str, key: str):
        return self.page.evaluate(f"id => terms[id].term.options.{key}", tid)

    def test_change_and_reset(self) -> None:
        tid = self.open_new("Shell")
        sec = self.section()
        sec.locator("[data-k=size]").fill("16")
        sec.locator("[data-k=theme]").select_option("solarized-dark")
        sec.locator("[data-k=cursorStyle]").select_option("bar")
        sec.locator("[data-k=scrollbar]").uncheck()
        sec.locator("[data-k=lineHeight]").fill("")  # an empty number is ignored
        self.assertEqual(self.opt(tid, "fontSize"), 16)
        self.assertEqual(self.opt(tid, "theme.background"), "#002b36")
        self.assertEqual(self.opt(tid, "cursorStyle"), "bar")
        self.assertEqual(self.opt(tid, "lineHeight"), 1)
        expect(self.page.locator("body")).to_have_class(re.compile(r"\bnosb\b"))
        saved = json.loads(self.page.evaluate("localStorage.getItem('termOpts')"))
        self.assertEqual(
            (saved["size"], saved["theme"], saved["scrollbar"]),
            (16, "solarized-dark", False),
        )
        self.page.reload()
        self.assertEqual(self.page.evaluate("TO.size"), 16)
        sec = self.section()
        expect(sec.locator("[data-k=size]")).to_have_value("16")
        sec.locator("[data-reset]").click()
        expect(sec.locator("[data-k=size]")).to_have_value("13")
        expect(sec.locator("[data-k=scrollbar]")).to_be_checked()
        self.assertIsNone(self.page.evaluate("localStorage.getItem('termOpts')"))
        self.assertEqual(self.opt(tid, "fontSize"), 13)
        expect(self.page.locator("body")).not_to_have_class(re.compile(r"\bnosb\b"))

    def test_auto_theme_follows_page(self) -> None:
        tid = self.open_new("Shell")
        self.page.evaluate("localStorage.setItem('pageTheme', 'dark'); applyTheme()")
        self.assertEqual(self.opt(tid, "theme.background"), "#111114")
        self.page.evaluate("localStorage.setItem('pageTheme', 'white'); applyTheme()")
        self.assertEqual(self.opt(tid, "theme.background"), "#fdfdfc")

    def test_font_list(self) -> None:
        self.page.evaluate(
            "localStorage.setItem('termOpts', JSON.stringify({font: 'Nope Font zz'}))"
        )
        self.page.reload()
        sel = self.section().locator("[data-k=font]")
        texts = sel.locator("option").all_inner_texts()
        self.assertIn("System monospace", texts)
        self.assertIn("JetBrainsMono NF", texts)
        self.assertIn("Nope Font zz (not found)", texts)
        expect(sel).to_have_value("Nope Font zz")
        sel.select_option("JetBrainsMono NF")
        self.assertEqual(self.page.evaluate("TO.font"), "JetBrainsMono NF")

    def scan_with(self, stub: str):
        self.page.add_init_script(f"window.queryLocalFonts = {stub};")
        self.page.reload()
        return self.section().locator("[data-scan]")

    def test_font_scan(self) -> None:
        fams = [
            "JetBrainsMono NF",
            "Hack NF",
            "Noto Sans Mono",
            "DejaVu Sans Mono",
            "Not A Font zz",
            "JetBrainsMono NF",
        ]
        btn = self.scan_with(f"async () => {json.dumps([{'family': f} for f in fams])}")
        want = self.page.evaluate("fams => [...new Set(fams)].filter(isMono)", fams)
        self.assertNotIn("Not A Font zz", want)
        btn.click()
        expect(btn).to_have_text(f"{len(want)} monospace fonts found")
        self.assertEqual(
            json.loads(self.page.evaluate("localStorage.getItem('fontsFound')")), want
        )

    def test_font_scan_denied(self) -> None:
        btn = self.scan_with(
            "async () => { throw new DOMException('permission denied', 'NotAllowedError'); }"
        )
        btn.click()
        expect(btn).to_have_text("not allowed: permission denied")


class ClaudeInfoTest(PageTest):
    """The MCP block and the Claude account rows, from the fake `claude mcp list` / `claude auth status`."""

    def mcp_panel(self):
        return self.page.locator(".panel:has(h2:text-is('MCP servers'))")

    def refresh(self) -> None:
        self.page.locator("#refbtn").click()

    def test_mcp(self) -> None:
        self.addCleanup(
            self.refresh
        )  # after the fake is back: the cached block for later tests
        self.fake(
            "claude",
            fake_claude(
                mcp="claude.ai Gmail: https://gmail.mcp.claude.com/mcp - ✓ Connected\n"
                "fs: /usr/bin/mcp-fs - ✓ Connected\n"
                "jira: https://jira.example/mcp - ✗ Failed to connect\n"
                "Checking MCP server health…"
            ),
        )
        self.refresh()
        body = self.mcp_panel()
        expect(
            body.locator(".badge.ok", has_text="Gmail")
        ).to_be_visible()  # "claude.ai " is cut
        expect(body.locator(".badge.ok", has_text="fs")).to_be_visible()
        expect(body.locator("details summary")).to_have_text("1 not connected")
        expect(body.locator("details .badge.dim")).to_be_hidden()
        body.locator("details summary").click()
        expect(body.locator("details .badge.dim", has_text="jira")).to_be_visible()
        expect(body.locator(".mcpag b").first).to_have_text("Claude")

    def test_mcp_all_connected(self) -> None:
        self.addCleanup(self.refresh)
        self.fake("claude", fake_claude(mcp="fs: npx -y mcp-fs - ✓ Connected"))  # a command with args
        self.refresh()
        expect(self.mcp_panel().locator(".badge.ok", has_text="fs")).to_be_visible()
        expect(self.mcp_panel().locator("details")).to_have_count(0)

    def account(self, auth: str):
        self.addCleanup(
            lambda: self.page.evaluate("fetch('/ai/status?fresh=1')")
        )  # later tests see the plain fake again
        self.fake("claude", fake_claude(auth=auth))
        self.page.evaluate("fetch('/ai/status?fresh=1')")  # the account is cached
        self.page.locator("#tabs .tab.fixed[data-id=settings]").click()
        kv = self.page.locator("#aiacctbody")
        expect(kv.locator(".aibar")).to_be_visible()
        return kv

    def test_account_logged_in(self) -> None:
        kv = self.account(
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
        expect(kv).to_contain_text("dev@example.com")
        expect(kv.locator(".aisum")).to_contain_text("Acme · max plan")
        self.assertEqual(kv.locator("details li .nm").all_text_contents(), ["Login method", "Provider"])

    def test_account_partial(self) -> None:
        kv = self.account(json.dumps({"loggedIn": True, "email": "solo@example.com"}))
        expect(kv).to_contain_text("solo@example.com")
        expect(kv.locator("details")).to_have_count(0)  # empty fields are left out
        expect(kv.locator(".aisum")).to_have_text("")

    def test_account_not_json(self) -> None:
        kv = self.account("Error: not logged in")
        expect(kv.locator(".aibar b")).to_have_text("Not logged in")
        expect(kv).to_contain_text("Error: not logged in")


class OutsideTest(TermTest):
    """Agent sessions running outside any dashboard: listed at the bottom of the tab bar, moved into a tab here."""

    def session(
        self,
        argv0: str = "claude",
        status: str = "idle",
        ignore_term: bool = False,
        json_file: bool = True,
    ) -> tuple[subprocess.Popen, str, str]:
        """A process named argv0 on a terminal of its own; with json_file, a Claude session file for it."""
        name = f"out-{uuid.uuid4().hex[:6]}"
        cwd = WS / name
        cwd.mkdir()
        self.addCleanup(shutil.rmtree, cwd, ignore_errors=True)
        master, slave = os.openpty()
        trap = "trap '' TERM; " if ignore_term else ""
        p = subprocess.Popen(
            ["setsid", "-c", "bash", "-c", f"{trap}exec -a {argv0} sleep 600"],  # -c: the PTY is its terminal (ps shows a tty)
            stdin=slave,
            stdout=slave,
            stderr=slave,
            cwd=cwd,
        )
        os.close(slave)

        def end() -> None:
            if p.poll() is None:
                p.kill()
            p.wait()
            os.close(master)

        self.addCleanup(end)
        sid = f"e2e-{uuid.uuid4().hex[:8]}"
        if json_file:
            now = int(time.time() * 1000)
            f = write(
                HOME / ".claude" / "sessions" / f"{p.pid}.json",
                json.dumps(
                    {
                        "pid": p.pid,
                        "sessionId": sid,
                        "kind": "interactive",
                        "name": name,
                        "status": status,
                        "cwd": str(cwd),
                        "startedAt": now - 60_000,
                        "updatedAt": now,
                    }
                ),
            )
            self.addCleanup(f.unlink, missing_ok=True)
        else:
            sid = f"{argv0}:{p.pid}"
        return p, name, sid

    def row(self, name: str):
        return self.page.locator(
            "#outs .orow", has=self.page.locator(f".tl:text-is('{name}')")
        )

    def open_list(self, name: str) -> None:
        tog = self.page.locator("#outs .otog")
        expect(tog).to_contain_text("outside session", timeout=WAIT)  # polled every 5 s
        if not self.page.evaluate("outs.open"):
            tog.click()
        expect(self.row(name)).to_be_visible(timeout=WAIT)

    def new_tab(self, before: set) -> str:
        self.page.wait_for_function(
            "n => Object.keys(terms).some(i => !n.includes(i))",
            arg=list(before),
            timeout=WAIT,
        )
        tid = next(
            i for i in self.page.evaluate("Object.keys(terms)") if i not in before
        )
        self.addCleanup(lambda: self.post("/term/close", {"id": int(tid)}))
        return tid

    def test_list_and_fold(self) -> None:
        for junk, text in (("junk.json", "{not json"), ("nopid.json", '{"kind": "interactive"}')):  # skipped
            f = write(HOME / ".claude" / "sessions" / junk, text)
            self.addCleanup(f.unlink, missing_ok=True)
        _, name, _ = self.session(status="busy")
        self.open_list(name)
        row = self.row(name)
        expect(row.locator(".os")).to_contain_text("Claude")
        expect(row.locator(".os")).to_contain_text("busy")
        expect(row.locator(".odot")).to_have_class(re.compile(r"\bbusy\b"))
        expect(self.page.locator("body")).to_have_class(re.compile(r"\bhas-outs\b"))
        self.page.locator("#outs .otog").click()
        expect(row).to_have_count(0)
        self.page.locator("#outs .otog").click()
        expect(row).to_be_visible()

    def test_move(self) -> None:
        p, name, sid = self.session()
        self.open_list(name)
        before = set(self.page.evaluate("Object.keys(terms)"))
        self.row(name).locator(".mv").click()
        p.wait(10)  # stopped there
        tid = self.new_tab(before)
        self.wait_screen(tid, "fake-agent")
        self.assertIn(f"--resume {sid}", self.screen(tid))
        expect(self.tab(tid).locator(".tl")).to_have_text(name)
        expect(self.row(name)).to_have_count(0, timeout=WAIT)

    def test_move_busy_asks_first(self) -> None:
        p, name, sid = self.session(status="busy")
        self.open_list(name)
        self.row(name).locator(".mv").click()
        box = self.page.locator("#tabmenu .cf")
        expect(box).to_contain_text(f"Stop {name}?")
        box.locator("[data-a=no]").click()
        expect(box).to_be_hidden()
        self.assertIsNone(p.poll())
        before = set(self.page.evaluate("Object.keys(terms)"))
        self.row(name).locator(".mv").click()
        self.page.locator("#tabmenu .cf [data-a=yes]").click()
        p.wait(10)
        tid = self.new_tab(before)
        self.wait_screen(tid, f"--resume {sid}")

    def test_move_pi(self) -> None:
        p, name, _ = self.session(argv0="pi", json_file=False)
        self.open_list(name)  # named after its folder
        expect(self.row(name).locator(".os")).to_contain_text("pi")
        before = set(self.page.evaluate("Object.keys(terms)"))
        self.row(name).locator(".mv").click()
        p.wait(10)
        tid = self.new_tab(before)
        self.wait_screen(tid, "fake-agent")
        self.assertIn("--continue", self.screen(tid))
        self.assertEqual(self.page.evaluate("id => terms[id].agent", tid), "pi")

    def test_move_gone(self) -> None:
        p, name, _ = self.session()
        self.open_list(name)
        with self.page.expect_response(
            lambda r: "/claude/outside" in r.url, timeout=WAIT
        ):
            pass  # right after a poll: the next one is 5 s away
        p.kill()
        p.wait()
        self.row(name).locator(".mv").click()
        expect(
            self.page.locator("#toasts .toast", has_text="Session not found")
        ).to_be_visible()
        expect(self.row(name)).to_have_count(0, timeout=WAIT)

    def test_move_does_not_stop(self) -> None:
        p, name, _ = self.session(ignore_term=True)
        self.open_list(name)
        btn = self.row(name).locator(".mv")
        btn.click()
        expect(btn).to_have_text("moving…")
        expect(
            self.page.locator("#toasts .toast", has_text="Session did not stop")
        ).to_be_visible(timeout=WAIT)
        self.assertIsNone(p.poll())

    def test_unknown_agent(self) -> None:
        self.page.evaluate("post('/agent/use', {agent: 'nope'}).then(handle)")
        expect(self.page.locator("#toasts .toast", has_text="unknown agent: nope")).to_be_visible()

    def test_unknown_session(self) -> None:
        self.page.evaluate(
            "post('/agent', {kind: 'claude-session', name: 'no-such-sid'}).then(handle)"
        )
        expect(
            self.page.locator("#toasts .toast", has_text="unknown session: no-such-sid")
        ).to_be_visible()


class FolderTest(TermTest):
    """A terminal tab's menu opens its folder in VS Code (no container engine here); a deleted folder says so."""

    def test_open_folder(self) -> None:
        tid = self.open_new("Shell")
        self.menu(tid, "Open folder in VS Code")
        expect(
            self.page.locator("#toasts .toast", has_text="no container engine")
        ).to_be_visible()

    def test_folder_gone(self) -> None:
        tid = self.open_new("Shell")
        gone = WS / f"gone-{uuid.uuid4().hex[:6]}"
        gone.mkdir()
        self.type_line(tid, f"cd {gone} && rmdir {gone} && echo cd-done")
        self.wait_screen(tid, "cd-done")
        self.page.wait_for_function(
            "id => (terms[id].path || '').includes('gone-')", arg=tid, timeout=WAIT
        )
        self.menu(tid, "Open folder in VS Code")
        expect(
            self.page.locator("#toasts .toast", has_text=f"no folder for tab {tid}")
        ).to_be_visible()


class UpdatedTest(TermTest):
    """When the code changes the server restarts: the page reloads itself, or warns while an editor is open."""

    def touch(self) -> int:
        """Make a code file newer (the server restarts on it); return the server start count before."""
        starts = server_starts()
        f = CODE / "dash" / "ext" / "links.py"
        t = max(f.stat().st_mtime, time.time()) + 5
        os.utime(f, (t, t))
        return starts

    def wait_restart(self, starts: int) -> None:
        end = time.time() + 60
        while server_starts() == starts and time.time() < end:
            time.sleep(0.2)  # the new process prints its address once it serves
        self.assertGreater(server_starts(), starts)

    def test_page_reloads(self) -> None:
        build = self.page.evaluate("BUILD")
        self.page.evaluate("window.__mark = 1")
        with self.page.expect_event("load", timeout=60_000):
            starts = self.touch()
        self.wait_restart(starts)
        self.assertIsNone(self.page.evaluate("window.__mark"))
        self.assertNotEqual(self.page.evaluate("BUILD"), build)
        expect(self.page.locator("#wsname")).to_be_visible()

    def test_editor_open_warns(self) -> None:
        title = f"Edit {uuid.uuid4().hex[:6]}"
        task = write(
            WS
            / ".dashboard"
            / "tasks"
            / "open"
            / f"2026-12-01_{title.lower().replace(' ', '-')}.md",
            f"---\nstatus: todo\n---\n# {title}\n\n- [ ] step\n",
        )
        self.addCleanup(task.unlink, missing_ok=True)
        self.page.reload()
        self.page.locator(".kcard", has_text=title).click()
        self.page.locator("#tdetail [data-ract=edit]").click()
        expect(self.page.locator("#tdetail textarea.ed")).to_be_visible()
        self.page.evaluate("window.__mark = 1")
        starts = self.touch()
        expect(
            self.page.locator("#toasts .toast", has_text="Dashboard was updated")
        ).to_be_visible(timeout=60_000)
        self.wait_restart(starts)
        self.assertEqual(
            self.page.evaluate("window.__mark"), 1
        )  # not reloaded under the editor
        self.page.locator("#tdetail [data-ed=cancel]").click()


def plain_dashboard(name: str) -> tuple[subprocess.Popen, str, Path]:
    """A dashboard whose PATH has no tmux, so its tabs are plain PTYs; returns the process, its URL and its log."""
    root = TMP / name
    home, ws, pbin = root / "home", root / "ws", root / "bin"
    for d in (home, ws / ".dashboard", pbin):
        d.mkdir(parents=True, exist_ok=True)
    for tool in (
        "bash",
        "sh",
        "env",
        "ps",
        "sleep",
        "cat",
        "echo",
        "ls",
        "basename",
        "readlink",
        "uname",
        "id",
        "kill",
        "head",
        "tr",
        "fold",
    ):
        if (src := shutil.which(tool)) and not (pbin / tool).exists():
            (pbin / tool).symlink_to(src)
    for tool in ("claude", "pi", "gh", "docker", "podman"):
        if not (pbin / tool).exists():
            (pbin / tool).symlink_to(BIN / tool)
    port = e2e.free_port()
    env = {
        **os.environ,
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "XDG_STATE_HOME": str(home / ".local" / "state"),
        "PATH": str(pbin),
        "SHELL": shutil.which("bash"),
        "DASHBOARD_HUB_PORT": str(e2e.free_port()),
    }
    env.pop("DASHBOARD_STATE", None)
    env.pop("TMUX", None)
    log = root / "server.log"
    proc = subprocess.Popen(
        [*python(), str(CODE / "dashboard.py"), str(ws), str(port)],
        cwd=ws,
        env=env,
        stdout=log.open("a"),
        stderr=subprocess.STDOUT,
    )
    url = f"http://127.0.0.1:{port}"
    end = time.time() + 20
    while time.time() < end:
        try:
            urllib.request.urlopen(url + "/whoami", timeout=1).close()
            return proc, url, log
        except OSError:
            time.sleep(0.1)
    proc.kill()
    raise RuntimeError("dashboard did not start:\n" + log.read_text())


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


class PlainTest(TermTest):
    """Without tmux, tabs are plain PTYs: type, rename, exit, close, and a server restart keeps them."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.proc, cls.url, cls.log = plain_dashboard("plain")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.proc.terminate()
        cls.proc.wait(15)

    def setUp(self) -> None:
        self.srv = type("Srv", (), {"url": self.url})()
        self.ctx = browser().new_context(viewport={"width": 1400, "height": 900})
        self.page = self.ctx.new_page()
        track(self.page)
        self.errors: list[str] = []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.page.goto(self.url + "/")
        self.addCleanup(self.ctx.close)
        expect(self.page.locator("#tabs .newtab")).to_be_visible()

    def pid(self, tid: str) -> int:
        mark = uuid.uuid4().hex[:6]
        self.type_line(tid, f"echo pid-$$-{mark}")
        self.wait_screen(tid, f"-{mark}")
        return int(re.findall(rf"pid-(\d+)-{mark}", self.screen(tid))[-1])

    def test_type_and_rename(self) -> None:
        tid = self.open_new("Shell")
        self.assertFalse(self.page.evaluate("id => !!terms[id].tmux", tid))
        self.type_line(tid, "echo plain-$((40+2))")
        self.wait_screen(tid, "plain-42")
        self.menu(tid, "Rename")
        self.page.locator("#tabmenu .askin").fill("plainy")
        self.page.keyboard.press("Enter")
        expect(self.tab(tid).locator(".tl")).to_have_text("plainy")

    def test_exit(self) -> None:
        tid = self.open_new("Shell")
        self.type_line(tid, "exit 3")
        expect(self.tab(tid)).to_have_class(re.compile(r"\bdone\b"), timeout=WAIT)
        self.wait_screen(tid, "[exited with code 3]")
        self.tab(tid).locator(".x").click()  # done: closes without asking
        expect(self.tab(tid)).to_have_count(0)

    def test_close_running(self) -> None:
        tid = self.open_new("Shell")
        pid = self.pid(tid)
        self.tab(tid).locator(".x").click()
        self.page.locator("#tabmenu .cf [data-a=yes]").click()
        expect(self.tab(tid)).to_have_count(0)
        end = time.time() + 10
        while alive(pid) and time.time() < end:
            time.sleep(0.1)  # HUP, then KILL after 3 s
        self.assertFalse(alive(pid))

    def test_big_output(self) -> None:
        tid = self.open_new("Shell")
        self.type_line(tid, "head -c 2200000 /dev/zero | tr '\\0' y | fold -w 100; echo big-$((3*3))")  # past the 2 MB buffer
        self.wait_screen(tid, "big-9", timeout=60_000)

    def restart(self) -> None:
        """POST /reload, then wait until the page is connected to the new process."""
        starts = self.log.read_text().count("http://127.0.0.1:")
        self.page.evaluate("window.__hello = 0; es.addEventListener('hello', () => __hello++)")
        self.assertEqual(self.post("/reload")["toast"]["title"], "Restarting dashboard…")
        end = time.time() + 30
        while self.log.read_text().count("http://127.0.0.1:") == starts and time.time() < end:
            time.sleep(0.2)  # the new process prints its address once it serves
        self.assertGreater(self.log.read_text().count("http://127.0.0.1:"), starts)
        self.page.wait_for_function("__hello > 0", timeout=WAIT)

    def test_survives_restart(self) -> None:
        tid = self.open_new("Shell")
        pid = self.pid(tid)
        gone = self.open_new("Shell")
        self.type_line(gone, "exit 4")
        expect(self.tab(gone)).to_have_class(re.compile(r"\bdone\b"), timeout=WAIT)
        self.restart()
        self.tab(tid).click()
        self.assertEqual(self.pid(tid), pid)  # the same shell, handed over to the new process
        expect(self.tab(gone)).to_have_class(re.compile(r"\bdone\b"), timeout=WAIT)  # an exited tab stays exited
        self.tab(gone).hover()  # the × shows on hover
        self.tab(gone).locator(".x").click()
        expect(self.tab(gone)).to_have_count(0)

    # BUG: dash/ext/terminals.py term_events(): each SSE connection starts with an empty `sent`, so a page that reconnects
    # after a restart never gets "closed" for a tab that ended while it was away; the tab stays on that page until a reload.
    @unittest.expectedFailure
    def test_tab_closed_while_reconnecting(self) -> None:
        tid = self.open_new("Shell")
        self.type_line(tid, "echo ready")
        self.wait_screen(tid, "ready")
        starts = self.log.read_text().count("http://127.0.0.1:")
        self.page.evaluate("window.__hello = 0; es.addEventListener('hello', () => __hello++)")
        self.post("/reload")
        end = time.time() + 30
        while self.log.read_text().count("http://127.0.0.1:") == starts and time.time() < end:
            time.sleep(0.05)
        token = self.page.evaluate("TOKEN")
        urllib.request.urlopen(urllib.request.Request(self.url + "/term/close", data=json.dumps({"id": int(tid)}).encode(),
                                                      headers={"X-Token": token}))  # another page closes it before this one is back
        self.page.wait_for_function("__hello > 0", timeout=WAIT)
        expect(self.tab(tid)).to_have_count(0, timeout=5000)


class PlainStopTest(unittest.TestCase):
    """Stopping a dashboard (SIGTERM, as Stop in the hub does) ends its plain-PTY tabs."""

    def test_stop_ends_tabs(self) -> None:
        proc, url, _ = plain_dashboard("plainstop")
        self.addCleanup(lambda: proc.poll() is None and proc.kill())
        req = urllib.request.Request(url + "/", headers={"Host": "127.0.0.1"})
        token = re.search(
            r'let TOKEN = "([^"]+)"', urllib.request.urlopen(req).read().decode()
        )[1]
        res = json.load(
            urllib.request.urlopen(
                urllib.request.Request(
                    url + "/shell",
                    data=b"{}",
                    headers={"X-Token": token, "Content-Type": "application/json"},
                )
            )
        )
        self.assertIn("term", res)
        shells = [
            int(l.split()[0])
            for l in subprocess.run(
                ["ps", "-o", "pid=,ppid=", "--ppid", str(proc.pid)],
                capture_output=True,
                text=True,
                check=False,
            ).stdout.splitlines()
        ]
        self.assertTrue(shells)
        proc.send_signal(signal.SIGTERM)
        self.assertEqual(proc.wait(15), 0)
        end = time.time() + 5
        while any(alive(p) for p in shells) and time.time() < end:
            time.sleep(0.1)
        self.assertFalse([p for p in shells if alive(p)])

