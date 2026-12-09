import json
from pathlib import Path
import os
import subprocess
import re
import socket
import time
import unittest
import urllib.request

from e2e import BIN, CODE, TMP, PageTest, browser, expect, python, write, track


class SettingsTest(PageTest):
    """Settings page: sections, theme, AI agent cards and the local server form."""

    def setUp(self) -> None:
        super().setUp()
        self.page.click(".tab.fixed[data-id=settings]")
        expect(self.page.locator("main#settings")).to_be_visible()

    def use_claude_after(self) -> None:
        self.addCleanup(lambda: self.post("/ai/reset"))
        self.addCleanup(lambda: self.post("/ai/agent", {"agent": "claude"}))

    def test_sections(self) -> None:
        titles = self.page.locator("#setpage .setsec h3")
        for t in ("AI agent", "Page", "Tab bar", "Dashboard server", "Terminal"):
            expect(titles.filter(has_text=re.compile(f"^{t}$"))).to_have_count(1)

    def test_theme(self) -> None:
        sel = self.page.locator("#setpage .setsec", has_text="Theme and text").locator("select[data-k=theme]")
        sel.select_option("white")
        expect(self.page.locator("body")).to_have_class(re.compile(r"\bwhite\b"))
        sel.select_option("dark")
        expect(self.page.locator("body")).not_to_have_class(re.compile(r"\bwhite\b"))
        self.page.reload()  # kept in localStorage
        self.assertEqual(
            self.page.evaluate("localStorage.getItem('pageTheme')"), "dark"
        )

    def test_claude_card_and_account(self) -> None:
        cards = self.page.locator("#aiagents .aiag")
        expect(cards).to_have_count(2)
        expect(self.page.locator("#aiagents .aiag.on")).to_have_attribute(
            "data-ag", "claude"
        )
        expect(self.page.locator("#aiacct")).to_be_visible()
        expect(self.page.locator("#aiacctbody")).to_contain_text("Not logged in")
        expect(self.page.locator(".aiag[data-ag=claude] .ast")).to_have_text("not logged in")  # each card says its state
        expect(self.page.locator(".aiag[data-ag=pi] .ast")).to_have_text("server stopped")
        expect(self.page.locator("#aisrv")).to_be_hidden()  # only the selected agent's settings

    def test_switch_to_pi(self) -> None:
        self.use_claude_after()
        self.page.click("#aiagents .aiag[data-ag=pi]")
        expect(self.page.locator("#aiagents .aiag.on")).to_have_attribute(
            "data-ag", "pi"
        )
        expect(self.page.locator("#aisrv")).to_be_visible()
        expect(self.page.locator("#aistate")).to_have_text("Stopped")  # the harness gives [ai] a free port
        expect(self.page.locator("#aihint")).to_have_text("Set a preset or a command below.")
        expect(self.page.locator("#aistart")).to_be_disabled()  # no command yet
        self.page.click("#aiagents .aiag[data-ag=claude]")
        expect(self.page.locator("#aiagents .aiag.on")).to_have_attribute(
            "data-ag", "claude"
        )

    def test_dashboard_tools_switch(self) -> None:
        self.use_claude_after()
        panel = self.page.locator("#aipanel")
        expect(panel.locator("#aiph")).to_have_text("Claude settings")  # only the selected agent's settings
        expect(self.page.locator("#aiacct")).to_be_visible()
        expect(self.page.locator("#aisrv")).to_be_hidden()
        ck = panel.locator("#aimcp")
        expect(ck).to_be_checked()  # on by default
        self.addCleanup(lambda: self.post("/ai/mcp", {"agent": "claude", "on": True}))
        ck.click()
        expect(self.page.locator("#toasts")).to_contain_text("Dashboard tools off for Claude")
        expect(ck).not_to_be_checked()
        self.page.click("#aiagents .aiag[data-ag=pi]")
        expect(panel.locator("#aiph")).to_have_text("pi settings")
        expect(self.page.locator("#aiacct")).to_be_hidden()
        expect(self.page.locator("#aisrv")).to_be_visible()
        expect(ck).to_be_checked()  # per agent
        self.page.click("#aiagents .aiag[data-ag=claude]")
        expect(ck).not_to_be_checked()  # kept

    def test_save_rejects_empty_command(self) -> None:
        self.use_claude_after()
        self.page.click("#aiagents .aiag[data-ag=pi]")
        self.page.click("#aiform [data-save]")  # no command: the fields are unfolded
        expect(self.page.locator("#toasts .toast.err")).to_contain_text(
            "Command is required"
        )

    def test_restart_server_keeps_page_working(self) -> None:
        log = TMP / "server.log"
        starts = lambda: log.read_text().count(f"http://127.0.0.1:{self.srv.port}")
        with urllib.request.urlopen(self.srv.url + "/whoami", timeout=2) as r:
            pid = json.load(r)["pid"]
        before = starts()
        sec = self.page.locator("#setpage .setsec", has_text="Dashboard server")
        sec.locator("button", has_text="Restart now").click()  # inside a label: its role name is the label
        expect(self.page.locator("#toasts")).to_contain_text("Restarting dashboard", timeout=60000)
        end = time.time() + 30
        while starts() == before and time.time() < end:  # the new process prints its start line
            time.sleep(0.2)
        self.assertGreater(starts(), before)
        self.page.wait_for_function("fetch('/whoami').then(r => r.ok).catch(() => false)", timeout=30000)
        with urllib.request.urlopen(self.srv.url + "/whoami", timeout=2) as r:
            self.assertEqual(json.load(r)["pid"], pid)  # exec keeps the pid
        res = self.post("/ai/agent", {"agent": "claude"})  # and the token: the open page still posts
        self.assertEqual(res["toast"]["kind"], "info", res)


class LocalServerTest(unittest.TestCase):
    """The local model server form, start and stop, on a dashboard of its own with a free [ai] port (the harness uses 9932)."""

    @classmethod
    def setUpClass(cls) -> None:
        root = TMP / "ai"
        home, ws = root / "home", root / "ws"
        cls.ai_port, port, cls.sock = free_port(), free_port(), f"dash-e2e-ai-{os.getpid()}"
        write(ws / ".dashboard" / "config.toml", f'[terminals]\ntmux_socket = "{cls.sock}"\n[ai]\nport = {cls.ai_port}\n')
        home.mkdir(parents=True, exist_ok=True)
        env = {**os.environ, "HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"), "XDG_STATE_HOME": str(home / ".local" / "state"),
               "PATH": f"{BIN}:{os.environ['PATH']}", "DASHBOARD_HUB_PORT": str(free_port())}
        env.pop("DASHBOARD_STATE", None)
        env.pop("TMUX", None)
        cls.log = open(root / "server.log", "w")  # noqa: SIM115 (open for the class)
        cls.proc = subprocess.Popen([*python(), str(CODE / "dashboard.py"), str(ws), str(port)], cwd=ws, env=env,
                                    stdout=cls.log, stderr=subprocess.STDOUT)
        cls.url = f"http://127.0.0.1:{port}"
        end = time.time() + 15
        while time.time() < end:
            try:
                urllib.request.urlopen(cls.url + "/whoami", timeout=1).close()
                return
            except OSError:
                time.sleep(0.1)
        cls.tearDownClass()
        raise RuntimeError("dashboard did not start:\n" + (root / "server.log").read_text())

    @classmethod
    def tearDownClass(cls) -> None:
        cls.proc.terminate()
        cls.proc.wait(10)
        subprocess.run(["tmux", "-L", cls.sock, "kill-server"], capture_output=True, check=False)
        (Path(f"/tmp/tmux-{os.getuid()}") / cls.sock).unlink(missing_ok=True)  # kill-server leaves the socket file
        cls.log.close()

    def setUp(self) -> None:
        self.ctx = browser().new_context(viewport={"width": 1400, "height": 900})
        self.page = self.ctx.new_page()
        track(self.page)
        self.addCleanup(self.ctx.close)
        self.errors: list[str] = []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.page.goto(self.url + "/")
        self.addCleanup(lambda: self.page.evaluate("post('/ai/reset')"))  # saved settings are per machine (this test HOME)
        self.page.click(".tab.fixed[data-id=settings]")
        self.page.click("#aiagents .aiag[data-ag=pi]")
        expect(self.page.locator("#aisrv")).to_be_visible()

    def tearDown(self) -> None:
        self.assertEqual(self.errors, [], "JavaScript errors on the page")

    def test_start_stop(self) -> None:
        p = self.page
        self.addCleanup(lambda: p.evaluate("post('/ai/stop')"))
        expect(p.locator("#aistate")).to_have_text("Stopped")
        expect(p.locator("#aihint")).to_have_text("Set a preset or a command below.")
        p.fill("#aiform input[name=cmd]", "sleep")
        p.fill("#aiform input[name=args]", "60")
        p.click("#aiform [data-save]")
        expect(p.locator("#toasts")).to_contain_text("Saved")
        expect(p.locator("#aihint")).to_have_text("pi tabs need it.")
        expect(p.locator("#aisrvkv li:has(.nm:text-is('Model'))")).to_contain_text("sleep")
        expect(p.locator("#aisrvkv li", has_text="Address")).to_contain_text(f"127.0.0.1:{self.ai_port}")
        p.click("#aistart")
        expect(p.locator("#aistate")).to_have_text("Starting")  # runs, but never answers on the port
        expect(p.locator("#aistart")).to_have_text("Restart")
        expect(p.locator("#aiout")).to_have_attribute("open", "")  # the output unfolds on a start
        expect(p.locator("#aiterm .term")).to_have_count(1)  # its output, inside the section
        p.click("#aistop")
        expect(p.locator("#aistate")).to_have_text("Stopped")
        expect(p.locator("#aistart")).to_have_text("Start")

    def test_server_that_exits(self) -> None:
        p = self.page
        self.addCleanup(lambda: p.evaluate("post('/ai/stop')"))
        p.fill("#aiform input[name=cmd]", "sleep")
        p.fill("#aiform input[name=args]", "--no-such-flag")
        p.click("#aiform [data-save]")
        expect(p.locator("#toasts")).to_contain_text("Saved")
        p.click("#aistart")
        expect(p.locator("#aistate")).to_have_text("Stopped with an error")
        expect(p.locator("#aihint")).to_have_text("See the server output.")
        expect(p.locator("#aidot")).to_have_class("aidot bad")
        expect(p.locator("#aistop")).to_be_disabled()

    def test_missing_command(self) -> None:
        p = self.page
        p.fill("#aiform input[name=cmd]", "no-such-server-e2e")
        p.click("#aiform [data-save]")
        expect(p.locator("#aihint")).to_have_text("no-such-server-e2e is not installed")
        expect(p.locator("#aistart")).to_be_disabled()
        p.click("#aiform [data-reset]")
        expect(p.locator("#aihint")).to_have_text("Set a preset or a command below.")


def free_port() -> int:
    """A free TCP port on 127.0.0.1."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]
