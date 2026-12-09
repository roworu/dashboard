import json
import os
import random
import re
import signal
import socket
import subprocess
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from e2e import BIN, CODE, TMP, browser, expect, python, track, write

WS = "#bar a.ws"  # the workspace name, which opens the picker (#wspick)
SCREEN_JS = r"""const b = terms[id].term.buffer.active; let s = '';
  for (let i = 0; i < b.length; i++) { const l = b.getLine(i); s += (l.isWrapped || !i ? '' : '\n') + l.translateToString(true); }
  return s;"""


def free_port() -> int:
    """A free TCP port on 127.0.0.1."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def hub_port() -> int:
    """A free port below the ephemeral range, with free ports after it (the hub starts workspaces on the next ones,
    like 8765 and up; in the ephemeral range those could clash with other programs' outgoing connections)."""
    while True:
        p = random.randrange(20000, 28000)
        try:
            for q in range(p, p + 20):
                with socket.socket() as s:
                    s.bind(("127.0.0.1", q))
            return p
        except OSError:
            continue


def whoami(port: int) -> dict | None:
    """What serves 127.0.0.1:port, or None."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/whoami", timeout=1) as r:
            return json.load(r)
    except OSError:
        return None


def http(
    url: str, data: bytes | None = None, headers: dict | None = None
) -> tuple[int, bytes, dict]:
    """(status, body, headers) of a request; no redirects followed."""

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None

    req = urllib.request.Request(
        url,
        data=data,
        headers=headers or {},
        method="POST" if data is not None else "GET",
    )
    try:
        with urllib.request.build_opener(NoRedirect).open(req, timeout=60) as r:
            return r.status, r.read(), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(), dict(e.headers)


class HubTest(unittest.TestCase):
    """The hub (dashboard.py --hub) on a test port: open folders, use them at /<slug>/, stop and remove them."""

    def setUp(self) -> None:
        self.root = TMP / f"hub-{self._testMethodName}"
        self.home = self.root / "home"
        self.wss: list[Path] = []
        self.ws = self.make_ws(
            f"proj-{os.getpid()}",
            'name = "E2E Project"\n[[links.items]]\nname = "Example"\nurl = "https://example.com"\nnote = "a test link"\n',
        )
        self.slug = self.ws.name
        self.home.mkdir(parents=True, exist_ok=True)
        self.port = hub_port()
        self.url = f"http://127.0.0.1:{self.port}"
        env = {
            **os.environ,
            "HOME": str(self.home),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "XDG_STATE_HOME": str(self.home / ".local" / "state"),
            "PATH": f"{BIN}:{os.environ['PATH']}",
            "DASHBOARD_HUB_PORT": str(self.port),
        }
        env.pop("DASHBOARD_STATE", None)
        env.pop("TMUX", None)
        self.list = self.home / ".config" / "dashboard" / "workspaces.json"
        log = open(self.root / "hub.log", "w")  # noqa: SIM115 (closed in cleanup)
        hub = subprocess.Popen(
            [*python(), str(CODE / "dashboard.py"), "--hub"],
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        self.addCleanup(log.close)
        self.addCleanup(
            lambda: (hub.send_signal(signal.SIGINT), hub.wait(10))
        )  # SIGINT: its coverage is saved
        self.addCleanup(self.stop_all)
        end = time.time() + 15
        while not (whoami(self.port) or {}).get("hub"):
            if time.time() > end:
                self.fail("hub did not start:\n" + (self.root / "hub.log").read_text())
            time.sleep(0.1)
        self.ctx = browser().new_context(viewport={"width": 1400, "height": 900})
        self.page = self.ctx.new_page()
        track(self.page)  # before addCleanup, which keeps the close it sees now
        self.addCleanup(self.ctx.close)
        self.errors: list[str] = []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.page.on(
            "dialog", lambda d: d.accept()
        )  # stop and forget in the picker ask first
        self.page.goto(self.url + "/")

    def tearDown(self) -> None:
        self.assertEqual(self.errors, [], "JavaScript errors on the page")

    def make_ws(
        self, folder: str, config: str = "", parent: Path | None = None
    ) -> Path:
        """A workspace folder with its own tmux socket; its server and socket are stopped after the test."""
        ws = (parent or self.root) / folder
        sock = f"dash-e2e-hub-{os.getpid()}-{len(self.wss)}"
        write(
            ws / ".dashboard" / "config.toml",
            config + f'[terminals]\ntmux_socket = "{sock}"\n',
        )
        self.wss.append(ws)
        self.addCleanup(
            lambda: Path(f"/tmp/tmux-{os.getuid()}/{sock}").unlink(missing_ok=True)
        )
        self.addCleanup(
            subprocess.run,
            ["tmux", "-L", sock, "kill-server"],
            capture_output=True,
            check=False,
        )
        return ws

    def entries(self) -> list[dict]:
        try:
            return json.loads(self.list.read_text())["workspaces"]
        except (OSError, ValueError):
            return []

    def ws_port(self, ws: Path | None = None) -> int | None:
        return next(
            (w["port"] for w in self.entries() if w["path"] == str(ws or self.ws)), None
        )

    def stop_workspace(self, ws: Path | None = None) -> None:
        port = self.ws_port(ws)
        me = port and whoami(port)
        if me and me.get("root") == str(ws or self.ws):
            os.kill(me["pid"], signal.SIGTERM)
            end = time.time() + 10
            while whoami(port) and time.time() < end:
                time.sleep(0.1)

    def stop_all(self) -> None:
        for ws in self.wss:
            self.stop_workspace(ws)

    def open_ws(self, ws: Path | None = None, title: str = "E2E Project") -> None:
        ws = ws or self.ws
        self.page.goto(self.url + "/")
        self.page.fill("#p", str(ws))
        self.page.click("#f button")
        self.page.wait_for_url(
            re.compile(rf"{re.escape(self.url)}/[a-z0-9-]+/$"), timeout=30000
        )  # the server starts first
        expect(self.page.locator(WS)).to_contain_text(title)

    def token(self) -> str:
        return self.page.evaluate("TOKEN")

    def test_empty_list(self) -> None:
        expect(self.page.locator("#list")).to_contain_text("None yet")

    def test_open_missing_folder(self) -> None:
        self.page.fill("#p", str(TMP / "no-such-folder"))
        self.page.click("#f button")
        expect(self.page.locator("#msg")).to_contain_text("No such folder")

    def test_open_blank_does_nothing(self) -> None:
        self.page.fill("#p", "   ")
        self.page.click("#f button")
        expect(self.page.locator("#msg")).to_have_text("")

    def test_open_through_hub(self) -> None:
        self.open_ws()
        self.page.click("#bar a[data-v=links]")
        links = self.page.locator("#view a.lcard")
        expect(links).to_have_count(1)
        expect(links.locator("b")).to_have_text("Example")
        expect(links).to_have_attribute("href", "https://example.com")
        expect(links.locator(".dim")).to_have_text("a test link")
        # page actions go through the hub prefix: a POST works
        self.assertEqual(
            self.page.evaluate(
                "post('/side', {id: 0, view: ''}).then(r => JSON.stringify(r))"
            ),
            "{}",
        )
        self.assertTrue((self.ws / ".dashboard" / "state.json").exists())

    def test_prefix_rewrites_urls(self) -> None:
        self.open_ws()
        base = f"/{self.slug}"
        self.assertEqual(self.page.evaluate("BASE"), base)
        # stylesheets and scripts carry the prefix; links added later are rewritten when they appear
        expect(self.page.locator("link[rel=stylesheet]").first).to_have_attribute(
            "href", re.compile(rf"^{base}/vendor/")
        )
        self.page.evaluate("""() => { const a = document.createElement('a'); a.id = 'e2elink'; a.href = '/kb/file?path=x';
            const f = document.createElement('form'); f.id = 'e2eform'; f.setAttribute('action', '/x');
            document.body.append(a, f); }""")
        expect(self.page.locator("#e2elink")).to_have_attribute(
            "href", f"{base}/kb/file?path=x"
        )
        expect(self.page.locator("#e2eform")).to_have_attribute("action", f"{base}/x")
        self.page.evaluate(
            "document.getElementById('e2elink').setAttribute('href', '/other')"
        )
        expect(self.page.locator("#e2elink")).to_have_attribute("href", f"{base}/other")
        self.page.evaluate(
            "document.getElementById('e2elink').setAttribute('href', '//cdn.example/x')"
        )  # not a path
        expect(self.page.locator("#e2elink")).to_have_attribute(
            "href", "//cdn.example/x"
        )
        # fetch() of an absolute path goes to this workspace; one already prefixed is left alone
        self.assertEqual(
            self.page.evaluate(
                "fetch('/whoami').then(r => r.json()).then(d => d.root)"
            ),
            str(self.ws),
        )
        self.assertEqual(
            self.page.evaluate(
                f"fetch('{base}/whoami').then(r => r.json()).then(d => d.root)"
            ),
            str(self.ws),
        )

    def test_prefix_local_storage(self) -> None:
        other = self.make_ws(f"other-{os.getpid()}", 'name = "Other"\n')
        self.open_ws()
        dark = self.page.locator("html[data-theme=dark]")
        self.page.click("#bar a[data-v=settings]")
        self.page.click("[data-setpane=look]")
        self.page.select_option("select[data-set=theme]", "dark")
        expect(dark).to_have_count(1)
        keys = self.page.evaluate("Object.keys(localStorage)")
        self.assertIn(
            f"/{self.slug}:liteSettings", keys
        )  # stored under this workspace's prefix
        self.assertNotIn("liteSettings", keys)
        self.page.evaluate(
            "localStorage.setItem('e2e', '1'); localStorage.removeItem('e2e')"
        )
        self.assertNotIn(
            f"/{self.slug}:e2e", self.page.evaluate("Object.keys(localStorage)")
        )
        self.open_ws(
            other, "Other"
        )  # same browser origin, another workspace: its own settings
        expect(dark).to_have_count(0)
        self.page.goto(f"{self.url}/{self.slug}/")
        expect(dark).to_have_count(1)

    def test_redirect_and_referer(self) -> None:
        self.open_ws()
        code, _, h = http(f"{self.url}/{self.slug}")
        self.assertEqual((code, h.get("Location")), (301, f"/{self.slug}/"))
        # a stray absolute path from a workspace page goes to that workspace (Referer)
        ref = {"Referer": f"{self.url}/{self.slug}/"}
        code, body, h = http(f"{self.url}/vendor/xterm.css", headers=ref)
        self.assertEqual(code, 200)
        self.assertIn("text/css", h["Content-Type"])
        self.assertEqual(
            http(f"{self.url}/vendor/xterm.css")[0], 404
        )  # without it: the hub's own 404
        self.assertEqual(
            json.loads(http(f"{self.url}/whoami", headers=ref)[1]).get("hub"), True
        )  # hub routes stay
        code, body, _ = http(f"{self.url}/{self.slug}/whoami")
        self.assertEqual(json.loads(body)["root"], str(self.ws))

    def test_terminal_through_hub(self) -> None:
        self.open_ws()
        before = self.page.evaluate("Object.keys(terms)")
        self.page.click("#tabs [data-new=shell]")
        self.page.wait_for_function(
            "n => Object.keys(terms).length > n", arg=len(before)
        )
        tid = next(
            i for i in self.page.evaluate("Object.keys(terms)") if i not in before
        )
        self.page.evaluate("id => terms[id].term.focus()", tid)
        self.page.keyboard.type("echo hub-$((6*7))")
        self.page.keyboard.press(
            "Enter"
        )  # input is a POST through the hub, output comes back on the event stream
        self.page.wait_for_function(
            f"id => (() => {{ {SCREEN_JS} }})().includes('hub-42')",
            arg=tid,
            timeout=15000,
        )

    def test_ws_menu_back_to_hub(self) -> None:
        self.open_ws()
        self.page.click(WS)
        expect(self.page.locator("#wspick a.on")).to_contain_text("E2E Project")
        self.page.locator(
            "#wspick a.on"
        ).click()  # this workspace: nothing happens, the picker stays open
        self.page.click("#wspick [data-ws=hub]")
        self.page.wait_for_url(f"{self.url}/")
        expect(self.page.locator("#list .row")).to_have_count(1)

    def test_ws_menu_open_and_switch(self) -> None:
        other = self.make_ws(f"two-{os.getpid()}", 'name = "Two"\n')
        self.open_ws()
        self.page.click(WS)
        self.page.fill("#wspick [data-wsopen]", str(other))
        self.page.click("#wspick [data-ws=open]")
        self.page.wait_for_url(f"{self.url}/{other.name}/", timeout=30000)
        expect(self.page.locator(WS)).to_contain_text("Two")
        self.page.click(WS)  # back to the first through its row
        self.page.locator("#wspick a[data-ws=go]", has_text="E2E Project").click()
        self.page.wait_for_url(f"{self.url}/{self.slug}/")
        expect(self.page.locator(WS)).to_contain_text("E2E Project")

    def test_ws_menu_stop_and_forget_other(self) -> None:
        other = self.make_ws(f"three-{os.getpid()}", 'name = "Three"\n')
        self.open_ws(other, "Three")
        self.open_ws()
        self.page.click(WS)
        row = self.page.locator("#wspick .wsrow", has_text="Three")
        row.locator("[data-ws=stop]").click()
        expect(self.page.locator("#msg")).to_contain_text("Stopped Three")
        end = time.time() + 10
        while whoami(self.ws_port(other)) and time.time() < end:
            time.sleep(0.1)
        self.assertIsNone(
            whoami(self.ws_port(other))
        )  # the picker stays open with its rows redrawn
        self.page.locator("#wspick .wsrow", has_text="Three").locator(
            "[data-ws=forget]"
        ).click()
        expect(self.page.locator("#msg")).to_contain_text("Removed Three")
        self.assertNotIn(str(other), [w["path"] for w in self.entries()])

    def test_ws_menu_stop_this_one(self) -> None:
        self.open_ws()
        port = self.ws_port()
        self.page.click(WS)
        self.page.locator("#wspick .wsrow", has_text="E2E Project").locator(
            "[data-ws=stop]"
        ).click()
        self.page.wait_for_url(
            f"{self.url}/"
        )  # the server stops itself: back to the hub list
        end = time.time() + 10
        while whoami(port) and time.time() < end:
            time.sleep(0.1)
        self.assertIsNone(whoami(port))
        expect(
            self.page.locator("#list .row", has_text="E2E Project").locator(".dot.on")
        ).to_have_count(0)

    def test_stop_and_remove(self) -> None:
        self.open_ws()
        self.page.goto(self.url + "/")
        row = self.page.locator("#list .row", has_text="E2E Project")
        expect(row.locator(".dot.on")).to_have_count(1)
        expect(row).to_contain_text(f"/{self.slug}/")
        port = self.ws_port()
        row.locator("[data-a=stop]").click()
        expect(self.page.locator("#msg")).to_have_text("Stopped E2E Project")
        expect(row.locator(".dot.on")).to_have_count(
            0, timeout=12000
        )  # the list polls every 5 s
        self.assertIsNone(whoami(port))
        row.locator("[data-a=forget]").click()
        expect(self.page.locator("#msg")).to_have_text("Removed E2E Project")
        expect(self.page.locator("#list")).to_contain_text("None yet")

    def test_stop_not_running(self) -> None:
        self.open_ws()
        self.stop_workspace()
        self.page.goto(self.url + "/")
        row = self.page.locator("#list .row", has_text="E2E Project")
        expect(row.locator(".dot.on")).to_have_count(0)
        # a row still showing Stop after its server ended (the list polls every 5 s)
        self.page.evaluate("p => act('stop', p)", str(self.ws))
        expect(self.page.locator("#msg")).to_have_text("Not running")

    def test_row_click_starts_stopped_workspace(self) -> None:
        self.open_ws()
        self.stop_workspace()
        self.page.goto(self.url + "/")
        row = self.page.locator("#list .row", has_text="E2E Project")
        expect(row.locator(".dot.on")).to_have_count(0)
        row.locator(".nm").click()
        self.page.wait_for_url(f"{self.url}/{self.slug}/", timeout=30000)
        expect(self.page.locator(WS)).to_contain_text("E2E Project")

    def test_open_running_again(self) -> None:
        self.open_ws()
        port = self.ws_port()
        self.open_ws()  # already running: the same server
        self.assertEqual(self.ws_port(), port)

    def test_visit_starts_stopped_workspace(self) -> None:
        self.open_ws()
        self.stop_workspace()
        self.page.goto(
            f"{self.url}/{self.slug}/"
        )  # the hub starts it on the first request
        expect(self.page.locator(WS)).to_contain_text("E2E Project", timeout=30000)

    def test_slugs_names_and_missing(self) -> None:
        a = self.make_ws("same", parent=self.root / "a")
        b = self.make_ws("same", 'name = "Second same"\n', parent=self.root / "b")
        r = self.make_ws("workspaces", parent=self.root / "c")
        h = self.make_ws("inhome", parent=self.home)
        gone = self.root / "gone"
        write(
            self.list,
            json.dumps(
                {
                    "workspaces": [
                        {"path": str(p), "port": 0} for p in (a, b, r, h, gone)
                    ]
                }
            ),
        )
        self.page.reload()
        rows = self.page.locator("#list .row")
        expect(rows).to_have_count(5)
        expect(rows.nth(0)).to_contain_text("/same/")
        expect(rows.nth(1)).to_contain_text("Second same")
        expect(rows.nth(1)).to_contain_text("/same-2/")
        expect(rows.nth(2)).to_contain_text(
            "/workspaces-2/"
        )  # a hub route is never a slug
        expect(rows.nth(3)).to_contain_text("~/inhome")
        expect(rows.nth(4)).to_contain_text("folder missing")
        rows.nth(1).locator(".nm").click()
        self.page.wait_for_url(f"{self.url}/same-2/", timeout=30000)
        expect(self.page.locator(WS)).to_contain_text("Second same")

    def test_port_taken_gets_new_port(self) -> None:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            s.listen()
            taken = s.getsockname()[1]
            write(
                self.list,
                json.dumps({"workspaces": [{"path": str(self.ws), "port": taken}]}),
            )
            self.open_ws()
        self.assertNotEqual(self.ws_port(), taken)

    def test_broken_workspace(self) -> None:
        bad = self.make_ws(f"bad-{os.getpid()}")
        (bad / ".dashboard" / "config.toml").write_text(
            "this is = = not toml\n"
        )  # the server exits at once
        self.page.fill("#p", str(bad))
        self.page.click("#f button")
        expect(self.page.locator("#msg")).to_contain_text(
            "Dashboard did not start", timeout=30000
        )
        code, body, _ = http(
            f"{self.url}/{bad.name}/"
        )  # a visit tries again, then answers 502
        self.assertEqual(code, 502)
        self.assertIn(b"Dashboard did not start", body)

    def test_requests_refused(self) -> None:
        self.assertEqual(http(self.url + "/", headers={"Host": "evil.example"})[0], 403)
        self.assertEqual(
            http(self.url + "/workspaces/open", b"{}", {"Host": "evil.example"})[0], 403
        )
        self.assertEqual(http(self.url + "/workspaces/open", b"{}")[0], 403)  # no token
        self.assertEqual(
            http(self.url + "/nope", b"{}", {"X-Token": self.token()})[0], 403
        )
        self.assertEqual(http(self.url + "/nope")[0], 404)
        code, body, _ = http(
            self.url + "/workspaces/open", b"not json", {"X-Token": self.token()}
        )
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["toast"]["title"], "request failed")
        self.assertEqual(json.loads(http(self.url + "/workspaces")[1]), [])
