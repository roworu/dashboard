import json
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from e2e import PageTest, expect, fake
from e2e.test_core import OwnDashTest, free_port

SCREEN_JS = r"""const b = terms[id].term.buffer.active; let s = '';
  for (let i = 0; i < b.length; i++) { const l = b.getLine(i); s += (l.isWrapped || !i ? '' : '\n') + l.translateToString(true); }
  return s;"""


class ModelServer:
    """A stand-in model server started outside the dashboard: mode is up, loading (503) or slow (no answer in time)."""

    def __init__(self, port: int) -> None:
        self.mode = "up"
        me = self

        class H(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                if me.mode == "slow":
                    time.sleep(2)  # longer than the dashboard's 1 s probe
                if me.mode == "loading":
                    self.send_error(503)
                    return
                body = json.dumps({"data": [{"id": "m1"}, {"id": "m2"}]}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a) -> None:
                pass

        self.srv = ThreadingHTTPServer(("127.0.0.1", port), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()


def pick(page, agent: str) -> None:
    """Settings, with this agent picked."""
    page.click("#bar a[data-v=settings]")
    page.click(f".aiag[data-aiag={agent}]")
    expect(page.locator(".aiag.on")).to_have_attribute("data-aiag", agent)


class SettingsTest(PageTest):
    """Settings → AI agent on the shared server: agent cards, the dashboard tools switch, an empty server command."""

    def setUp(self) -> None:
        super().setUp()
        self.addCleanup(lambda: self.post("/ai/reset"))
        self.addCleanup(lambda: self.post("/ai/agent", {"agent": "claude"}))
        self.addCleanup(lambda: self.post("/ai/mcp", {"agent": "claude", "on": True}))
        self.page.click("#bar a[data-v=settings]")

    def test_cards_and_switch(self) -> None:
        p = self.page
        expect(p.locator(".aiag")).to_have_count(2)
        expect(p.locator(".aiag.on")).to_have_attribute("data-aiag", "claude")
        expect(p.locator(".aiag[data-aiag=claude]")).to_contain_text("not logged in")  # each card says its state
        expect(p.locator(".aiag[data-aiag=pi]")).to_contain_text("server stopped")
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
        expect(panel.locator(".aibar .badge")).to_have_text("Stopped")  # the harness gives [ai] a free port
        expect(panel.locator(".aibar")).to_contain_text("Set a preset or a command below.")
        expect(panel.locator("[data-ai=start]")).to_be_disabled()  # no command yet
        panel.locator("[data-ai=save]").click()
        expect(p.locator("#msg.err")).to_contain_text("Command is required")
        pick(p, "claude")
        expect(ck).not_to_be_checked()  # kept


class AiTest(OwnDashTest):
    """Settings → AI agent on a dashboard of its own: presets, the server and its output, outside servers, errors."""

    def setUp(self) -> None:
        self.ai_port = free_port()
        self.d = self.dash(config=f"""[ai]
port = {self.ai_port}
{"macos" if sys.platform == "darwin" else "linux"} = [{{cmd = "sh", args = "-c 'echo model-up; sleep 60'"}}, {{cmd = "sleep", args = "61 -c 4096"}}]
""")
        self.page = self.open(self.d)
        self.addCleanup(lambda: self.page.evaluate("post('/ai/stop')"))
        pick(self.page, "pi")
        self.panel = self.page.locator(".aipanel")

    def kv(self, key: str):
        return self.panel.locator(".srow.kv", has=self.page.locator(f".rh:text-is('{key}')"))

    def state(self):
        return self.panel.locator(".aibar .badge")

    def msg(self, text: str, err: bool = False, timeout: int = 5000) -> None:
        expect(self.page.locator("#msg.err" if err else "#msg")).to_contain_text(text, timeout=timeout)

    def outside(self) -> ModelServer:
        s = ModelServer(self.ai_port)
        self.addCleanup(s.close)
        return s

    def tab_cmd(self) -> str:
        """Start an agent tab; return the commands tmux runs."""
        res = self.page.evaluate("post('/agent', {kind: 'free', project: 'ws'}).then(r => (handle(r), r))")
        self.assertIn("Started pi", res["toast"]["title"])
        return subprocess.run(["tmux", "-L", self.d.tmux_sock, "list-panes", "-a", "-F", "#{pane_start_command}"],
                              capture_output=True, text=True, check=False).stdout

    def test_presets_fill_form(self) -> None:
        f = self.panel.locator("form[data-form=srv]")
        expect(f.locator("[data-preset] option")).to_have_text(["sh", "sleep · 4k context"])  # by model and context
        expect(f.locator("[data-preset]")).to_have_value("0")  # nothing saved: the first preset
        expect(self.kv("Model")).to_contain_text("sh")
        expect(self.kv("Address")).to_contain_text(f"127.0.0.1:{self.ai_port} · model id local-model")
        expect(self.kv("Context")).to_have_count(0)
        f.locator("[data-preset]").select_option("1")  # picking one saves it
        self.msg("Saved")
        expect(self.kv("Context")).to_contain_text("4,096 tokens")
        expect(self.page.locator(".aiag[data-aiag=pi]")).to_contain_text("local · sleep")
        expect(f.locator("input[name=cmd]")).to_have_value("sleep")
        expect(f.locator("input[name=args]")).to_have_value("61 -c 4096")
        f.locator("input[name=args]").fill("62")
        f.locator("[data-ai=save]").click()
        expect(f.locator("[data-preset]")).to_have_value("")  # matches no preset
        expect(f.locator("[data-preset] option").first).to_have_text("custom")
        f.locator("[data-ai=reset]").click()
        expect(f.locator("[data-preset]")).to_have_value("0")

    def test_edit_presets(self) -> None:
        self.panel.locator("details[data-k=aipre] summary").click()
        f = self.panel.locator("form[data-form=pre]")
        rows = f.locator("tr:has(input)")
        expect(rows).to_have_count(2)  # the config's, until saved
        rows.nth(0).locator("[data-f=name]").fill("Echo")
        rows.nth(1).locator("[data-ai=pdel]").click()
        f.locator("[data-ai=padd]").click()  # the current command (the first preset)
        rows.nth(1).locator("[data-f=name]").fill("Second")
        rows.nth(1).locator("[data-f=args]").fill("-c 'echo two; sleep 60'")
        self.page.locator("#view h3").first.click()  # no focus in a field: only the unsaved form stops a redraw
        self.page.wait_for_timeout(3500)  # a poll must not wipe unsaved edits
        expect(rows.nth(1).locator("[data-f=name]")).to_have_value("Second")
        f.locator("[data-ai=psave]").click()
        self.msg("Saved 2 presets")
        expect(self.panel.locator("[data-preset] option")).to_have_text(["Echo", "Second"])
        rows.nth(0).locator("[data-ai=pdel]").click()
        rows.nth(0).locator("[data-ai=pdel]").click()
        f.locator("[data-ai=psave]").click()
        self.msg("Saved 0 presets")
        expect(self.panel.locator("[data-preset]")).to_have_count(0)

    def test_pi_options_and_context(self) -> None:
        """pi options and the model's context reach new pi tabs; pi options show on pi's card only."""
        f = self.panel.locator("form[data-form=pi]")
        expect(f.locator("[data-lv]:checked")).to_have_count(3)  # [pi] thinking from defaults.toml: low, high, xhigh
        f.locator("[data-lv=low]").uncheck()
        f.locator("[data-pl]").select_option("high")
        f.locator("[data-pa]").fill("--x 1")
        f.locator("[data-ai=pisave]").click()
        self.msg("pi options saved")
        expect(f.locator("[data-lv]:checked")).to_have_count(2)
        self.panel.locator("input[name=args]").fill("-c 8192")
        self.panel.locator("[data-ai=save]").click()
        self.msg("Saved")
        cmd = self.tab_cmd()
        self.assertIn("--x 1 --thinking high", cmd)
        self.assertRegex(cmd, r'ctx\\*"?: 8192')  # DASHBOARD_AI={... "ctx": 8192 ...}, quoted by tmux
        self.assertIn(f"127.0.0.1:{self.ai_port}/v1", cmd)
        pick(self.page, "claude")
        expect(self.page.locator("form[data-form=pi]")).to_have_count(0)

    def test_server_start_output_stop(self) -> None:
        self.panel.locator("[data-ai=start]").click()
        self.msg("Starting sh")
        expect(self.state()).to_have_text("Starting")
        expect(self.panel.locator("[data-ai=start]")).to_have_text("Restart")
        self.assertEqual(self.page.locator("#tabs a.tab").count(), 0)  # its output is not a tab
        self.panel.locator("[data-ai=output]").click()
        tid = self.page.evaluate("aiTerm")
        self.page.wait_for_function(f"id => (() => {{ {SCREEN_JS} }})().includes('model-up')", arg=tid, timeout=15000)
        self.page.click("#bar a[data-v=settings]")
        self.page.reload()  # a page opened while it runs finds it too
        expect(self.panel.locator("[data-ai=output]")).to_be_visible()
        expect(self.panel.locator("[data-ai=save]")).to_have_text("Save and restart")
        self.panel.locator("input[name=args]").fill("-c 'echo model-two; sleep 60'")
        old = self.page.evaluate("aiTerm")
        self.panel.locator("[data-ai=save]").click()
        self.msg("Starting sh")
        self.page.wait_for_function("o => aiTerm !== o && terms[aiTerm]", arg=old, timeout=15000)  # its new output tab
        self.panel.locator("[data-ai=output]").click()  # shown: tmux redraws what it printed before the page knew the tab
        self.page.wait_for_function(f"() => {{ const id = aiTerm; return (() => {{ {SCREEN_JS} }})().includes('model-two'); }}", timeout=15000)
        self.page.click("#bar a[data-v=settings]")
        self.panel.locator("[data-ai=stop]").click()
        expect(self.state()).to_have_text("Stopped")
        expect(self.panel.locator("[data-ai=start]")).to_have_text("Start")

    def test_outside_server_states(self) -> None:
        s = self.outside()
        expect(self.state()).to_have_text("Running")
        expect(self.panel.locator(".aibar")).to_contain_text("Started outside this dashboard: stop it there.")
        expect(self.kv("Serves")).to_contain_text("m1, m2")
        expect(self.panel.locator("[data-ai=start]")).to_be_disabled()
        expect(self.panel.locator("[data-ai=stop]")).to_be_disabled()
        for mode in ("loading", "slow"):  # answers 503, or accepts and does not answer in time
            s.mode = mode
            expect(self.state()).to_have_text("Loading the model")
            s.mode = "up"
            expect(self.state()).to_have_text("Running")

    def test_start_errors(self) -> None:
        """Bad arguments, then a port taken by another server."""
        self.panel.locator("input[name=args]").fill("'unterminated")
        self.panel.locator("[data-ai=save]").click()
        self.msg("Saved")
        self.panel.locator("[data-ai=start]").click()
        self.msg("Bad arguments", err=True)
        self.panel.locator("[data-ai=reset]").click()
        self.msg("Settings reset")
        self.panel.locator("[data-ai=start]").click()
        expect(self.panel.locator("[data-ai=start]")).to_have_text("Restart")
        self.outside()  # something else answers on the port now
        expect(self.state()).to_have_text("Running")
        self.panel.locator("[data-ai=start]").click()  # stops its own server, waits for the port, then refuses
        self.msg(f"Port {self.ai_port} is in use", err=True, timeout=30000)

    def test_claude_stops_local_server(self) -> None:
        self.panel.locator("[data-ai=start]").click()
        expect(self.panel.locator("[data-ai=start]")).to_have_text("Restart")
        self.page.click(".aiag[data-aiag=claude]")
        self.msg("Local model server stopped.")
        expect(self.page.locator(".aiag.on")).to_have_attribute("data-aiag", "claude")


class LocalServerTest(OwnDashTest):
    """The server form with no presets: a server that never answers, one that exits, a command not installed."""

    def setUp(self) -> None:
        self.d = self.dash()
        self.page = self.open(self.d)
        self.addCleanup(lambda: self.page.evaluate("post('/ai/stop')"))
        pick(self.page, "pi")
        self.panel = self.page.locator(".aipanel")

    def save(self, cmd: str, args: str = "") -> None:
        self.panel.locator("input[name=cmd]").fill(cmd)
        self.panel.locator("input[name=args]").fill(args)
        self.panel.locator("[data-ai=save]").click()

    def test_states(self) -> None:
        bar = self.panel.locator(".aibar")
        expect(bar).to_contain_text("Set a preset or a command below.")
        self.save("no-such-server-e2e")
        expect(bar).to_contain_text("no-such-server-e2e is not installed")
        expect(self.panel.locator("[data-ai=start]")).to_be_disabled()
        self.save("sleep", "60")
        expect(bar).to_contain_text("pi tabs need it.")
        self.panel.locator("[data-ai=start]").click()
        expect(bar.locator(".badge")).to_have_text("Starting")  # runs, but never answers on the port
        self.panel.locator("[data-ai=stop]").click()
        expect(bar.locator(".badge")).to_have_text("Stopped")
        self.save("sleep", "--no-such-flag")
        self.panel.locator("[data-ai=start]").click()
        expect(bar.locator(".badge")).to_have_text("Stopped with an error")
        expect(bar).to_contain_text("See the server output.")
        expect(self.panel.locator("[data-ai=stop]")).to_be_disabled()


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
