import json
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from e2e import expect, fake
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


class AiTest(OwnDashTest):
    """Settings → AI agent on a dashboard of its own: presets, the server terminal, outside servers, errors."""

    def setUp(self) -> None:
        self.ai_port = free_port()
        self.d = self.dash(
            config=f"""[ai]
port = {self.ai_port}
linux = [{{cmd = "sh", args = "-c 'echo model-up; sleep 60'"}}, {{cmd = "sleep", args = "61 -c 4096"}}]
"""
        )
        self.page = self.open(self.d)
        self.addCleanup(lambda: self.page.evaluate("post('/ai/stop')"))

    def pick_pi(self) -> None:
        self.page.click(".tab.fixed[data-id=settings]")
        self.page.click("#aiagents .aiag[data-ag=pi]")
        expect(self.page.locator("#aisrv")).to_be_visible()

    def unfold(self) -> None:
        """Open "Command and arguments" (folded once a command is set)."""
        expect(self.page.locator("#aiform details")).to_have_count(1)
        self.page.evaluate("$('#aiform details').open = true")

    def outside(self) -> ModelServer:
        s = ModelServer(self.ai_port)
        self.addCleanup(s.close)
        return s

    def test_presets_fill_form(self) -> None:
        self.pick_pi()
        f, kv = self.page.locator("#aiform"), self.page.locator("#aisrvkv")
        expect(f.locator("details")).not_to_have_attribute("open", "")  # a command is set: folded
        expect(f.locator("[data-preset] option")).to_have_text(["sh", "sleep · 4k context"])  # by model and context
        expect(f.locator("[data-preset]")).to_have_value("0")  # nothing saved: the first preset
        expect(kv.locator("li:has(.nm:text-is('Model'))")).to_contain_text("sh")
        expect(kv.locator("li", has_text="Address")).to_contain_text(f"127.0.0.1:{self.ai_port} · model id local-model")
        expect(kv.locator("li", has_text="Context")).to_have_count(0)
        f.locator("[data-preset]").select_option("1")  # picking one saves it
        expect(self.page.locator("#toasts")).to_contain_text("Saved")
        expect(kv.locator("li", has_text="Context")).to_contain_text("4,096 tokens")
        expect(self.page.locator(".aiag[data-ag=pi] .sub")).to_have_text("local · sleep")
        self.unfold()
        expect(f.locator("input[name=cmd]")).to_have_value("sleep")
        expect(f.locator("input[name=args]")).to_have_value("61 -c 4096")
        f.locator("input[name=args]").fill("62")
        f.locator("[data-save]").click()
        expect(f.locator("[data-preset]")).to_have_value("")  # matches no preset
        expect(f.locator("[data-preset] option").first).to_have_text("custom (command and arguments below)")
        f.locator("[data-reset]").click()
        expect(f.locator("[data-preset]")).to_have_value("0")

    def test_edit_presets(self) -> None:
        self.pick_pi()
        self.page.locator("#aipre summary").click()
        rows = self.page.locator("#aipre tbody tr")
        expect(rows).to_have_count(2)  # the config's, until saved
        rows.nth(0).locator("[data-f=name]").fill("Echo")
        rows.nth(1).locator("[data-del]").click()
        self.page.locator("#aipre [data-add]").click()  # the current command (the first preset)
        rows.nth(1).locator("[data-f=name]").fill("Second")
        rows.nth(1).locator("[data-f=args]").fill("-c 'echo two; sleep 60'")
        self.page.wait_for_timeout(2500)  # a poll must not wipe unsaved edits
        expect(rows.nth(1).locator("[data-f=name]")).to_have_value("Second")
        self.page.locator("#aipre [data-psave]").click()
        expect(self.page.locator("#toasts")).to_contain_text("Saved 2 presets")
        expect(self.page.locator("#aiform [data-preset] option")).to_have_text(["Echo", "Second"])
        rows.nth(0).locator("[data-del]").click()
        rows.nth(0).locator("[data-del]").click()
        self.page.locator("#aipre [data-psave]").click()
        expect(self.page.locator("#toasts")).to_contain_text("Saved 0 presets")
        expect(self.page.locator("#aipre")).to_contain_text("No presets.")
        expect(self.page.locator("#aiform [data-preset]")).to_have_count(0)

    def test_pi_options(self) -> None:
        self.pick_pi()
        pi = self.page.locator("#aipi")
        expect(pi.locator("[data-lv].on")).to_have_text(["low", "high", "xhigh"])  # [pi] thinking from defaults.toml
        pi.locator("[data-lv=low]").click()
        pi.locator("[data-pl]").select_option("high")
        pi.locator("[data-pa]").fill("--x 1")
        pi.locator("[data-pisave]").click()
        expect(self.page.locator("#toasts")).to_contain_text("pi options saved")
        expect(pi.locator("[data-lv].on")).to_have_text(["high", "xhigh"])
        res = self.page.evaluate("post('/agent', {kind: 'free', name: ''}).then(r => (handle(r), r))")
        self.assertIn("Started pi", res["toast"]["title"])
        cmd = subprocess.run(["tmux", "-L", self.d.sock, "list-panes", "-a", "-F", "#{pane_start_command}"],
                             capture_output=True, text=True, check=False).stdout
        self.assertIn("--x 1 --thinking high", cmd)
        self.page.click(".tab.fixed[data-id=settings]")  # the new tab took the page
        self.page.click("#aiagents .aiag[data-ag=claude]")
        expect(pi).to_be_hidden()  # pi's options only on pi's card

    def test_server_terminal_in_settings(self) -> None:
        self.pick_pi()
        self.page.click("#aistart")
        expect(self.page.locator("#toasts")).to_contain_text("Starting sh")
        expect(self.page.locator("#aistate")).to_have_text("Starting")
        term = self.page.locator("#aiterm .term")
        expect(term).to_have_count(1)
        tid = self.page.evaluate("aiTid")
        self.page.wait_for_function(
            f"id => (() => {{ {SCREEN_JS} }})().includes('model-up')",
            arg=tid,
            timeout=15000,
        )
        self.assertTrue(self.page.evaluate("id => terms[id].tab.classList.contains('hide')", tid))  # not in the tab bar
        self.page.click(
            ".tab.fixed[data-id=dash]"
        )  # away and back: the terminal comes back into the section
        self.page.click(".tab.fixed[data-id=settings]")
        expect(term).to_have_count(1)
        self.page.reload()  # a page opened while it runs finds it too
        self.page.click(".tab.fixed[data-id=settings]")
        expect(self.page.locator("#aiterm .term")).to_have_count(1)
        expect(self.page.locator("#aistart")).to_have_text("Restart")
        self.page.click("#aistop")
        expect(self.page.locator("#aistate")).to_have_text("Stopped")

    def test_outside_server_states(self) -> None:
        s = self.outside()
        self.pick_pi()
        st = self.page.locator("#aistate")
        expect(st).to_have_text("Running")
        expect(self.page.locator("#aihint")).to_have_text("Started outside this dashboard: stop it there.")
        expect(self.page.locator("#aisrvkv li", has_text="Serves")).to_contain_text("m1, m2")
        expect(self.page.locator("#aistart")).to_be_disabled()
        expect(self.page.locator("#aistop")).to_be_disabled()
        for mode in ("loading", "slow"):  # answers 503, or accepts and does not answer in time
            s.mode = mode
            expect(st).to_have_text("Loading the model")
            s.mode = "up"
            expect(st).to_have_text("Running")

    def test_restart_with_port_taken(self) -> None:
        self.pick_pi()
        self.page.click("#aistart")
        expect(self.page.locator("#aistart")).to_have_text("Restart")
        self.outside()  # something else answers on the port now
        expect(self.page.locator("#aistate")).to_have_text("Running")
        self.page.click(
            "#aistart"
        )  # stops its own server, waits for the port, then refuses
        expect(self.page.locator("#toasts .toast.err")).to_contain_text(
            f"Port {self.ai_port} is in use", timeout=30000
        )

    def test_bad_arguments(self) -> None:
        self.pick_pi()
        f = self.page.locator("#aiform")
        self.unfold()
        f.locator("input[name=args]").fill("'unterminated")
        f.locator("[data-save]").click()
        expect(self.page.locator("#toasts")).to_contain_text("Saved")
        self.page.click("#aistart")
        expect(self.page.locator("#toasts .toast.err")).to_contain_text("Bad arguments")

    def test_claude_stops_local_server(self) -> None:
        self.pick_pi()
        self.page.click("#aistart")
        expect(self.page.locator("#aistart")).to_have_text("Restart")
        self.page.reload()  # the agent cards stay disabled after Start (see test_cards_enabled_after_start)
        self.page.click(".tab.fixed[data-id=settings]")
        self.page.click("#aiagents .aiag[data-ag=claude]")
        expect(self.page.locator("#toasts")).to_contain_text(
            "Local model server stopped."
        )
        expect(self.page.locator("#aiacct")).to_be_visible()

    def test_cards_enabled_after_start(self) -> None:
        self.pick_pi()
        self.page.click("#aistart")
        expect(self.page.locator("#aistart")).to_have_text("Restart")
        expect(self.page.locator("#aiagents .aiag[data-ag=claude]")).to_be_enabled(timeout=5000)

    def test_save_restarts_running_server(self) -> None:
        self.pick_pi()
        self.page.click("#aistart")
        self.unfold()
        expect(self.page.locator("#aiform [data-save]")).to_have_text(
            "Save and restart"
        )
        self.page.locator("#aiform input[name=args]").fill(
            "-c 'echo model-two; sleep 60'"
        )
        self.page.locator("#aiform [data-save]").click()
        expect(self.page.locator("#toasts")).to_contain_text("Starting sh")
        self.page.wait_for_function(  # a new server terminal: aiTid moves to it
            f"() => {{ const id = aiTid; return terms[id] && (() => {{ {SCREEN_JS} }})().includes('model-two'); }}",
            timeout=15000,
        )

    def test_pi_tab_gets_context(self) -> None:
        self.pick_pi()
        self.unfold()
        self.page.locator("#aiform input[name=args]").fill("-c 8192")
        self.page.locator("#aiform [data-save]").click()
        expect(self.page.locator("#toasts")).to_contain_text("Saved")
        res = self.page.evaluate(
            "post('/agent', {kind: 'free', name: ''}).then(r => (handle(r), r))"
        )
        self.assertIn("Started pi", res["toast"]["title"])
        cmd = subprocess.run(
            [
                "tmux",
                "-L",
                self.d.sock,
                "list-panes",
                "-a",
                "-F",
                "#{pane_start_command}",
            ],
            capture_output=True,
            text=True,
            check=False,
        ).stdout
        self.assertRegex(cmd, r'ctx\\*"?: 8192')  # DASHBOARD_AI={... "ctx": 8192 ...}, quoted by tmux
        self.assertIn(f"127.0.0.1:{self.ai_port}/v1", cmd)


class AccountTest(OwnDashTest):
    """The Claude account rows come from `claude auth status`; a fresh dashboard per case (the answer is cached)."""

    def account(self, script: str):
        self.addCleanup(fake("claude", script))
        page = self.open(self.dash())
        page.click(".tab.fixed[data-id=settings]")
        expect(page.locator("#aiacct")).to_be_visible()
        return page.locator("#aiacctbody")

    def test_logged_in(self) -> None:
        kv = self.account(
            "#!/bin/sh\necho '"
            + json.dumps(
                {
                    "loggedIn": True,
                    "email": "dev@example.com",
                    "orgName": "Acme",
                    "subscriptionType": "max",
                    "authMethod": "claude.ai",
                    "apiProvider": "firstParty",
                    "loginExpiresAt": "2030-01-02T03:04:05Z",
                }
            )
            + "'\n"
        )
        expect(kv.locator(".aibar")).to_contain_text("Logged in")
        expect(kv.locator(".aibar")).to_contain_text("dev@example.com")
        expect(kv.locator(".aisum")).to_contain_text("Acme · max plan")
        expect(kv.locator(".aisum")).to_contain_text("login valid until")
        expect(kv.locator(".aisum")).to_contain_text("2030")
        expect(kv.page.locator(".aiag[data-ag=claude] .ast")).to_have_text("ready")
        expect(kv.page.locator(".aiag[data-ag=claude] .sub")).to_have_text("cloud · max plan")
        kv.locator("details summary").click()  # the rest is folded
        for k, v in (("Login method", "claude.ai"), ("Provider", "firstParty")):
            expect(kv.locator("li", has_text=k)).to_contain_text(v)

    def test_unreadable_answer(self) -> None:
        kv = self.account("#!/bin/sh\necho 'boom: no json'\nexit 3\n")
        expect(kv).to_contain_text("Not logged in")
        expect(kv).to_contain_text("boom: no json")
