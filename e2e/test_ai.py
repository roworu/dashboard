import json
import subprocess
import threading
import time
import unittest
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
    """Settings → AI provider on a dashboard of its own: presets, the server terminal, outside servers, errors."""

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

    def outside(self) -> ModelServer:
        s = ModelServer(self.ai_port)
        self.addCleanup(s.close)
        return s

    def test_presets_fill_form(self) -> None:
        self.pick_pi()
        f = self.page.locator("#aiform")
        expect(f.locator("input[name=cmd]")).to_have_value(
            "sh"
        )  # nothing saved: the first preset
        expect(f.locator("input[name=args]")).to_have_value(
            "-c 'echo model-up; sleep 60'"
        )
        expect(self.page.locator("#aiurl")).to_contain_text(
            f"sh · http://127.0.0.1:{self.ai_port}/v1 · model local-model"
        )
        f.locator("[data-preset]").select_option("1")
        expect(f.locator("input[name=cmd]")).to_have_value("sleep")
        expect(f.locator("input[name=args]")).to_have_value("61 -c 4096")
        f.locator("[data-preset]").select_option("")  # the hint row: fields stay
        expect(f.locator("input[name=cmd]")).to_have_value("sleep")
        f.locator("[data-save]").click()
        expect(self.page.locator("#toasts")).to_contain_text("Saved")
        expect(self.page.locator("#aiurl")).to_contain_text("sleep ·")
        f.locator("[data-reset]").click()
        expect(f.locator("input[name=cmd]")).to_have_value("sh")

    def test_server_terminal_in_settings(self) -> None:
        self.pick_pi()
        self.page.click("#aistart")
        expect(self.page.locator("#toasts")).to_contain_text("Starting sh")
        expect(self.page.locator("#aistate")).to_have_text("starting")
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
        expect(self.page.locator("#aistate")).to_have_text("stopped")

    def test_outside_server_states(self) -> None:
        s = self.outside()
        self.pick_pi()
        st = self.page.locator("#aistate")
        expect(st).to_have_text("running (outside this dashboard)")
        expect(self.page.locator("#aiurl")).to_contain_text("(serves m1, m2)")
        expect(self.page.locator("#aistart")).to_be_disabled()
        expect(self.page.locator("#aistop")).to_be_disabled()
        for mode in ("loading", "slow"):  # answers 503, or accepts and does not answer in time
            s.mode = mode
            expect(st).to_have_text("loading (outside this dashboard)")
            s.mode = "up"
            expect(st).to_have_text("running (outside this dashboard)")

    def test_restart_with_port_taken(self) -> None:
        self.pick_pi()
        self.page.click("#aistart")
        expect(self.page.locator("#aistart")).to_have_text("Restart")
        self.outside()  # something else answers on the port now
        expect(self.page.locator("#aistate")).to_have_text("running")
        self.page.click(
            "#aistart"
        )  # stops its own server, waits for the port, then refuses
        expect(self.page.locator("#toasts .toast.err")).to_contain_text(
            f"Port {self.ai_port} is in use", timeout=30000
        )

    def test_bad_arguments(self) -> None:
        self.pick_pi()
        f = self.page.locator("#aiform")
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

    # BUG: dash/ext/ai.py aiAct() disables the agent cards; aiLoad() only redraws them when their HTML changes,
    # so after Start (or Stop, Save, Reset) they stay disabled until the page reloads.
    @unittest.expectedFailure
    def test_cards_enabled_after_start(self) -> None:
        self.pick_pi()
        self.page.click("#aistart")
        expect(self.page.locator("#aistart")).to_have_text("Restart")
        expect(self.page.locator("#aiagents .aiag[data-ag=claude]")).to_be_enabled(timeout=5000)

    def test_save_restarts_running_server(self) -> None:
        self.pick_pi()
        self.page.click("#aistart")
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
        return page.locator("#aiacctkv")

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
        for k, v in (
            ("Account", "dev@example.com"),
            ("Organization", "Acme"),
            ("Plan", "max"),
            ("Login", "claude.ai"),
            ("Provider", "firstParty"),
            ("Login expires", "2030"),
        ):
            expect(kv.locator("li", has_text=k).first).to_contain_text(v)

    def test_unreadable_answer(self) -> None:
        kv = self.account("#!/bin/sh\necho 'boom: no json'\nexit 3\n")
        expect(kv).to_contain_text("Not logged in")
        expect(kv).to_contain_text("boom: no json")
