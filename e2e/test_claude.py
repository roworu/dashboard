import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import termios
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
    """The page's favicon SVG."""
    return unquote(page.evaluate("document.querySelector('link[rel=icon]').href"))


class ScreenTest(TermTest):
    """Agent tab states from its screen: subagents and shells it waits on, the favicon, the bell when it ends."""

    def setUp(self) -> None:
        super().setUp()
        self.fake("claude", FAKE_SCREENS)

    def agent(self) -> str:
        """An idle agent tab."""
        tid = self.open_new("agent")
        self.wait_screen(tid, "fake-agent")
        self.wait_state(tid, "idle")
        return tid

    def test_subagents_and_shells(self) -> None:
        """Running subagents and tool shells count as work."""
        tid = self.agent()
        self.type_line(tid, "shell")
        self.addCleanup(subprocess.run, ["pkill", "-f", "snap-e2e"], check=False)
        self.wait_state(tid, "waiting on 1 shell")
        expect(self.tab(tid).locator(".tdot")).to_have_class(re.compile(r"\bbusy\b"))
        self.type_line(tid, "sub")
        self.wait_state(tid, "waiting on 2 agents, 1 shell")  # "● main" is not one
        self.type_line(
            tid, "noshell"
        )  # the fake clears its screen on each line: list the subagents again
        self.wait_state(tid, "idle")
        self.type_line(tid, "sub")
        self.wait_state(tid, "waiting on 2 agents")
        self.type_line(tid, "clear")
        self.wait_state(tid, "idle")

    def test_favicon(self) -> None:
        """The favicon is a gray dot when idle, amber while it works and blue while it asks."""
        tid = self.agent()
        has = "c => decodeURIComponent(document.querySelector('link[rel=icon]').href).includes(c)"
        self.assertNotIn("#f59e0b", favicon(self.page))
        self.assertNotIn("#3b82f6", favicon(self.page))
        self.assertIn("#a1a1aa", favicon(self.page))
        self.type_line(tid, "busy")
        self.page.wait_for_function(has, arg="#f59e0b", timeout=WAIT)
        self.wait_state(tid, "idle")
        self.page.wait_for_function(f"c => !({has})(c)", arg="#f59e0b")
        self.type_line(tid, "ask")
        self.page.wait_for_function(has, arg="#3b82f6", timeout=WAIT)
        self.type_line(tid, "ok")
        self.wait_state(tid, "idle")

    def test_finished_while_away_rings(self) -> None:
        """Work that ends while another view shows: a notice and a bell until you look."""
        tid = self.agent()
        self.type_line(tid, "busy")
        self.wait_state(tid, "working")
        self.page.click("#bar a[data-v=tasks]")
        msg = self.page.locator(f"#msg[data-tab='term:{tid}']")
        expect(msg).to_contain_text("finished", timeout=WAIT)
        self.wait_state(tid, "finished")
        expect(self.tab(tid)).to_have_class(re.compile(r"\bneeds\b"))
        self.tab(tid).click()  # looking at it clears the bell
        expect(self.tab(tid)).not_to_have_class(re.compile(r"\bneeds\b"))
        self.wait_state(tid, "idle")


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


class OutsideTest(TermTest):
    """Agent sessions running outside any dashboard: a count in the bar, its menu moves one into a tab here."""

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
            ["bash", "-c", f"{trap}exec -a {argv0} sleep 600"],
            stdin=slave,
            stdout=slave,
            stderr=slave,
            cwd=cwd,
            start_new_session=True,  # with TIOCSCTTY the PTY is its terminal (no setsid binary on macOS)
            preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0),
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
            "#menu .orow", has=self.page.locator(f"b:text-is('{name}')")
        )

    def open_list(self, name: str) -> None:
        """Open the bar's outside menu once it lists name (polled every 5 s)."""
        self.page.wait_for_function(
            "n => outs.some(s => s.name === n)", arg=name, timeout=WAIT
        )
        self.page.click("[data-outs]")
        expect(self.row(name)).to_be_visible()

    def test_list_and_move(self) -> None:
        """Junk session files are skipped; Move stops it there and resumes it in a tab."""
        for junk, text in (
            ("junk.json", "{not json"),
            ("nopid.json", '{"kind": "interactive"}'),
        ):
            f = write(HOME / ".claude" / "sessions" / junk, text)
            self.addCleanup(f.unlink, missing_ok=True)
        p, name, sid = self.session()
        self.open_list(name)
        expect(self.row(name).locator("small")).to_contain_text("Claude")
        expect(self.page.locator("[data-outs]")).to_contain_text("outside")
        tid = self.new_tab(lambda: self.row(name).locator("[data-claude-move]").click())
        p.wait(10)  # stopped there
        self.wait_screen(tid, "fake-agent")
        self.assertIn(f"--resume {sid}", self.screen(tid))
        expect(self.tab(tid)).to_contain_text(name, timeout=WAIT)
        self.page.wait_for_function(
            "n => !outs.some(s => s.name === n)", arg=name, timeout=WAIT
        )

    def test_move_busy_asks_first(self) -> None:
        p, name, sid = self.session(status="busy")
        self.open_list(name)
        expect(self.row(name).locator("small")).to_contain_text("busy")
        self.page.once("dialog", lambda d: d.dismiss())
        self.row(name).locator("[data-claude-move]").click()
        self.page.wait_for_timeout(300)
        self.assertIsNone(p.poll())
        self.page.click("[data-outs]")
        self.page.once("dialog", lambda d: d.accept())
        tid = self.new_tab(lambda: self.row(name).locator("[data-claude-move]").click())
        p.wait(10)
        self.wait_screen(tid, f"--resume {sid}")

    def test_move_pi(self) -> None:
        p, name, _ = self.session(argv0="pi", json_file=False)
        self.open_list(name)  # named after its folder
        expect(self.row(name).locator("small")).to_contain_text("pi")
        tid = self.new_tab(lambda: self.row(name).locator("[data-claude-move]").click())
        p.wait(10)
        self.wait_screen(tid, "fake-agent")
        self.assertIn("--continue", self.screen(tid))
        self.assertEqual(self.page.evaluate("id => terms[id].agent", tid), "pi")

    def test_move_fails(self) -> None:
        """A session gone meanwhile, or one that does not stop, says so."""
        p, name, _ = self.session()
        self.open_list(name)
        p.kill()
        p.wait()
        self.row(name).locator("[data-claude-move]").click()
        expect(self.page.locator("#msg")).to_contain_text("Session not found")
        q, name, _ = self.session(ignore_term=True)
        self.open_list(name)
        self.row(name).locator("[data-claude-move]").click()
        expect(self.page.locator("#msg")).to_contain_text(
            "Session did not stop", timeout=WAIT
        )
        self.assertIsNone(q.poll())

    def test_unknown_agent_and_session(self) -> None:
        self.page.evaluate("post('/agent/use', {agent: 'nope'}).then(handle)")
        expect(self.page.locator("#msg")).to_contain_text("unknown agent: nope")
        self.page.evaluate(
            "post('/agent', {kind: 'claude-session', name: 'no-such-sid'}).then(handle)"
        )
        expect(self.page.locator("#msg")).to_contain_text(
            "unknown session: no-such-sid"
        )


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


def plain_dashboard(name: str) -> tuple[subprocess.Popen, str, Path]:
    """A dashboard whose PATH has no tmux, so its tabs are plain PTYs; returns the process, its URL and its log."""
    root = TMP / name
    home, ws, pbin = root / "home", root / "ws", root / "bin"
    for d in (home, ws, pbin):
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
    """True while a process runs."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


class PlainTest(TermTest):
    """Without tmux, tabs are plain PTYs: type, rename, exit, close, big output, and a server restart keeps them."""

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
        expect(self.page.locator("[data-term-new=shell]")).to_be_visible()

    def pid(self, tid: str) -> int:
        mark = uuid.uuid4().hex[:6]
        self.type_line(tid, f"echo pid-$$-{mark}")
        self.wait_screen(tid, f"-{mark}")
        return int(re.findall(rf"pid-(\d+)-{mark}", self.screen(tid))[-1])

    def test_type_rename_exit(self) -> None:
        tid = self.open_new()
        self.type_line(tid, "echo plain-$((40+2))")
        self.wait_screen(tid, "plain-42")
        self.page.once("dialog", lambda d: d.accept("plainy"))
        self.menu(tid, "Rename")
        expect(self.tab(tid)).to_contain_text("plainy")
        self.type_line(tid, "exit 3")
        expect(self.tab(tid).locator(".tdot")).to_have_class(
            re.compile(r"\bdone\b"), timeout=WAIT
        )
        self.wait_screen(tid, "[exited with code 3]")
        self.tab(tid).locator(".tclose").click()  # done: closes without asking
        expect(self.tab(tid)).to_have_count(0)

    def test_close_running(self) -> None:
        tid = self.open_new()
        pid = self.pid(tid)
        self.page.once("dialog", lambda d: d.accept())
        self.tab(tid).locator(".tclose").click()
        expect(self.tab(tid)).to_have_count(0)
        end = time.time() + 10
        while alive(pid) and time.time() < end:
            time.sleep(0.1)  # HUP, then KILL after 3 s
        self.assertFalse(alive(pid))

    def test_big_output(self) -> None:
        tid = self.open_new()
        self.type_line(
            tid,
            "head -c 2200000 /dev/zero | tr '\\0' y | fold -w 100; echo big-$((3*3))",
        )  # past the 2 MB buffer
        self.wait_screen(tid, "big-9", timeout=60_000)

    def test_survives_restart(self) -> None:
        tid = self.open_new()
        pid = self.pid(tid)
        gone = self.open_new()
        self.type_line(gone, "exit 4")
        expect(self.tab(gone).locator(".tdot")).to_have_class(
            re.compile(r"\bdone\b"), timeout=WAIT
        )
        starts = self.log.read_text().count("http://127.0.0.1:")
        self.page.evaluate(
            "window.__hello = 0; es.addEventListener('hello', () => __hello++)"
        )
        self.assertEqual(
            self.post("/reload")["toast"]["title"], "Restarting dashboard…"
        )
        end = time.time() + 30
        while (
            self.log.read_text().count("http://127.0.0.1:") == starts
            and time.time() < end
        ):
            time.sleep(0.2)  # the new process prints its address once it serves
        self.page.wait_for_function("__hello > 0", timeout=WAIT)
        self.tab(tid).click()
        self.assertEqual(
            self.pid(tid), pid
        )  # the same shell, handed over to the new process
        expect(self.tab(gone).locator(".tdot")).to_have_class(
            re.compile(r"\bdone\b"), timeout=WAIT
        )  # an exited tab stays exited


class PlainStopTest(unittest.TestCase):
    """Closing a project (its menu in the page) ends its plain-PTY tabs; the server keeps running."""

    def test_close_ends_tabs(self) -> None:
        proc, url, _ = plain_dashboard("plainstop")
        self.addCleanup(lambda: proc.poll() is None and proc.kill())
        req = urllib.request.Request(url + "/", headers={"Host": "127.0.0.1"})
        token = re.search(
            r'let TOKEN = "([^"]+)"', urllib.request.urlopen(req).read().decode()
        )[1]
        post = lambda path, body: json.load(urllib.request.urlopen(urllib.request.Request(
            url + path, data=json.dumps(body).encode(), headers={"X-Token": token, "Content-Type": "application/json"})))
        res = post("/shell", {"project": "ws"})
        self.assertIn("term", res)
        shells = [
            int(l.split()[0])
            for l in subprocess.run(
                ["pgrep", "-P", str(proc.pid)],  # its children (ps --ppid is Linux only)
                capture_output=True,
                text=True,
                check=False,
            ).stdout.splitlines()
        ]
        self.assertTrue(shells)
        self.assertEqual(post("/projects/close", {"slug": "ws"})["toast"]["title"], "Closed ws")
        end = time.time() + 5
        while any(alive(p) for p in shells) and time.time() < end:
            time.sleep(0.1)
        self.assertFalse([p for p in shells if alive(p)])
        self.assertIsNone(proc.poll())
