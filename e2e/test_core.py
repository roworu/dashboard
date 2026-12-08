import json
import os
import re
import signal
import socket
import subprocess
import time
import unittest
import urllib.error
import urllib.request
import uuid
from pathlib import Path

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
    server,
    track,
    write,
)

GIT = ["git", "-c", "user.name=e2e", "-c", "user.email=e2e@example.com"]


def free_port() -> int:
    """A free TCP port on 127.0.0.1."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def http(
    url: str, data: bytes | None = None, headers: dict | None = None
) -> tuple[int, bytes]:
    """(status, body) of a request."""
    req = urllib.request.Request(
        url,
        data=data,
        headers=headers or {},
        method="POST" if data is not None else "GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def git(*args: str, cwd: Path = CODE) -> str:
    """Run git in a folder; return its output."""
    return subprocess.run(
        [*GIT, *args], cwd=cwd, capture_output=True, text=True, check=True
    ).stdout.strip()


def up(url: str) -> bool:
    """True if a dashboard answers at url."""
    try:
        urllib.request.urlopen(url + "/whoami", timeout=1).close()
        return True
    except OSError:
        return False


def wait(cond, timeout: float = 30) -> None:
    """Poll cond() until true."""
    end = time.time() + timeout
    while not cond():
        if time.time() > end:
            raise AssertionError("condition not met in time")
        time.sleep(0.1)


class Dash:
    """A dashboard process of its own (for tests that stop, restart or break it)."""

    n = 0

    def __init__(
        self,
        ws: Path,
        config: str = "",
        home: Path | None = None,
        env: dict | None = None,
        port: int = 0,
    ) -> None:
        Dash.n += 1
        self.ws, self.home = ws, home or ws.parent / "home"
        self.sock = f"dash-e2e-core-{os.getpid()}-{Dash.n}"
        write(
            ws / ".dashboard" / "config.toml",
            config + f'[terminals]\ntmux_socket = "{self.sock}"\n',
        )
        self.home.mkdir(parents=True, exist_ok=True)
        self.port = port or free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        self.env = {
            **os.environ,
            "HOME": str(self.home),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "XDG_STATE_HOME": str(self.home / ".local" / "state"),
            "PATH": f"{BIN}:{os.environ['PATH']}",
            "DASHBOARD_HUB_PORT": str(free_port()),
            **(env or {}),
        }
        for k in (
            "TMUX",
            *(() if env and "DASHBOARD_STATE" in env else ("DASHBOARD_STATE",)),
        ):
            self.env.pop(k, None)
        self.logf = ws.parent / f"server-{Dash.n}.log"
        self.start()

    def start(self) -> None:
        """Start the process and wait until it answers."""
        log = open(self.logf, "a")  # noqa: SIM115 (the child keeps it)
        self.proc = subprocess.Popen(
            [*python(), str(CODE / "dashboard.py"), str(self.ws), str(self.port)],
            cwd=self.ws,
            env=self.env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        log.close()
        wait(lambda: up(self.url) or self.proc.poll() is not None, 20)
        if not up(self.url):
            raise RuntimeError("dashboard did not start:\n" + self.log())

    def stop(self, sig: int = signal.SIGTERM) -> None:
        """Stop the process (SIGINT keeps its tmux tabs, like Ctrl+C)."""
        if self.proc.poll() is None:
            self.proc.send_signal(sig)
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()

    def close(self) -> None:
        """Stop it and its tmux server."""
        self.stop()
        subprocess.run(
            ["tmux", "-L", self.sock, "kill-server"], capture_output=True, check=False
        )
        Path(f"/tmp/tmux-{os.getuid()}/{self.sock}").unlink(missing_ok=True)

    def log(self) -> str:
        return self.logf.read_text()


class OwnDashTest(unittest.TestCase):
    """Base: a browser page on a dashboard of this test's own."""

    def dash(self, name: str = "ws", **kw) -> Dash:
        d = Dash(
            TMP / f"core-{self._testMethodName}-{uuid.uuid4().hex[:6]}" / name, **kw
        )
        self.addCleanup(d.close)
        return d

    def open(self, d: Dash):
        ctx = browser().new_context(viewport={"width": 1400, "height": 900})
        page = ctx.new_page()
        track(page)
        self.addCleanup(ctx.close)
        self.errors: list[str] = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.goto(d.url + "/")
        return page

    def tearDown(self) -> None:
        self.assertEqual(
            getattr(self, "errors", []), [], "JavaScript errors on the page"
        )


class RequestTest(unittest.TestCase):
    """The HTTP edges of a workspace server: host check, token, unknown routes, bad bodies, static files."""

    def setUp(self) -> None:
        self.url = server().url
        self.token = re.search(
            r'let TOKEN = "([^"]+)"', http(self.url + "/")[1].decode()
        )[1]

    def post(
        self, path: str, body: bytes = b"{}", headers: dict | None = None
    ) -> tuple[int, bytes]:
        return http(self.url + path, body, {"X-Token": self.token, **(headers or {})})

    def test_host_check(self) -> None:
        self.assertEqual(http(self.url + "/", headers={"Host": "evil.example"})[0], 403)
        self.assertEqual(
            self.post("/item/raw", headers={"Host": "evil.example:80"})[0], 403
        )
        self.assertEqual(
            http(self.url + "/whoami", headers={"Host": "localhost:1234"})[0], 200
        )  # an ssh -L tunnel

    def test_token(self) -> None:
        code, body = http(self.url + "/item/raw", b"{}", {"X-Token": "stale"})
        self.assertEqual(code, 403)
        self.assertIn(b"stale page", body)
        self.assertEqual(http(self.url + "/events?token=stale")[0], 404)

    def test_unknown_and_bad(self) -> None:
        self.assertEqual(http(self.url + "/no/such/route")[0], 404)
        self.assertEqual(self.post("/no/such/action")[0], 404)
        code, body = self.post("/item/raw", b"{not json")
        self.assertEqual(
            (code, json.loads(body)["toast"]["title"]), (200, "request failed")
        )
        res = json.loads(
            self.post("/agent", json.dumps({"kind": "nope", "name": "x"}).encode())[1]
        )
        self.assertEqual(res["toast"]["kind"], "err")
        self.assertIn("unknown kind", res["toast"]["title"])
        res = json.loads(
            self.post("/boards/save", json.dumps({"boards": "nope"}).encode())[1]
        )
        self.assertEqual(res["toast"]["title"], "Boards not saved")

    def test_static_and_data(self) -> None:
        code, body = http(self.url + "/vendor/gridstack-all.js")
        self.assertEqual(code, 200)
        self.assertGreater(len(body), 1000)
        self.assertEqual(http(self.url + "/vendor/../defaults.toml")[0], 404)
        self.assertEqual(http(self.url + "/vendor/not-listed.js")[0], 404)
        d = json.loads(
            http(self.url + "/data?src=links.links&opts=%7Bbad")[1]
        )  # unreadable options: the defaults
        self.assertNotIn("error", d)
        self.assertEqual(
            json.loads(http(self.url + "/data?src=gone.thing")[1])["error"],
            "unknown source gone.thing",
        )

    def test_events_stream(self) -> None:
        with urllib.request.urlopen(
            f"{self.url}/events?token={self.token}", timeout=10
        ) as r:
            self.assertEqual(r.headers["Content-Type"], "text/event-stream")
            self.assertEqual(r.readline(), b"event: hello\n")
            self.assertTrue(r.readline().startswith(b'data: {"build"'))


class UnknownSourceTest(PageTest):
    """A panel whose source is gone (extension removed) shows why."""

    def test_panel_shows_error(self) -> None:
        f = WS / ".dashboard" / "boards.json"
        old = f.read_text() if f.exists() else None
        self.addCleanup(
            lambda: f.write_text(old) if old is not None else f.unlink(missing_ok=True)
        )
        f.write_text(
            json.dumps(
                {
                    "boards": [
                        {
                            "id": "dash",
                            "title": "Dashboard",
                            "icon": "layout",
                            "panels": [
                                {
                                    "id": "gone-1",
                                    "src": "gone.thing",
                                    "x": 0,
                                    "y": 0,
                                    "w": 4,
                                    "h": 4,
                                }
                            ],
                        }
                    ]
                }
            )
        )
        self.page.reload()
        expect(self.page.locator(".grid-stack-item[gs-id=gone-1]")).to_contain_text(
            "No source gone.thing: its extension is not enabled."
        )


class CodeChangeTest(PageTest):
    """The server restarts on changed code, refuses broken code, and the page follows."""

    def starts(self) -> int:
        """How many times the shared server printed its start line."""
        return (TMP / "server.log").read_text().count(f"http://127.0.0.1:{self.srv.port}")

    def restarted(self, before: int) -> None:
        """Wait until the shared server started again after `before` starts, and answers."""
        wait(lambda: self.starts() > before and up(self.srv.url), 60)

    def wait_back(self) -> None:
        wait(lambda: up(self.srv.url), 60)
        self.page.wait_for_function(
            "fetch('/whoami').then(r => r.ok).catch(() => false)", timeout=60000
        )

    def test_broken_code_then_fixed(self) -> None:
        f = CODE / "dash" / "ext" / "links.py"
        good = f.read_text()
        self.addCleanup(self.wait_back)
        self.addCleanup(lambda: f.read_text() == good or f.write_text(good))
        task = (
            WS
            / ".dashboard"
            / "tasks"
            / "open"
            / f"2026-12-01_code-{uuid.uuid4().hex[:6]}.md"
        )
        write(task, "---\nstatus: todo\n---\n# Code change task\n\n- [ ] a\n")
        self.addCleanup(task.unlink, missing_ok=True)
        f.write_text(good + "\ndef broken(:\n")
        toasts = self.page.locator("#toasts")
        expect(toasts).to_contain_text(
            "Dashboard code changed but does not load", timeout=60000
        )
        self.page.click(".tab.fixed[data-id=settings]")
        self.page.locator("#setpage .setsec", has_text="Dashboard server").locator(
            "button", has_text="Restart now"
        ).click()
        expect(toasts).to_contain_text(
            "Not restarted: the code does not load", timeout=60000
        )
        # an open editor holds the page: it says so instead of reloading
        self.page.reload()
        self.page.click(".tab.fixed[data-id=dash]")
        self.page.locator(".kcard", has_text="Code change task").click()
        self.page.locator("#tdetail [data-ract=edit]").click()
        expect(self.page.locator("#tdetail textarea.ed")).to_be_visible()
        f.write_text(good)
        expect(toasts).to_contain_text(
            "Dashboard code changed: restarting", timeout=60000
        )
        expect(toasts).to_contain_text("Dashboard was updated", timeout=60000)
        expect(self.page.locator("#tdetail textarea.ed")).to_be_visible()

    def test_update_button(self) -> None:
        bare = TMP / f"bare-{uuid.uuid4().hex[:6]}.git"
        subprocess.run(
            ["git", "clone", "-q", "--bare", str(CODE), str(bare)], check=True
        )
        url = git("remote", "get-url", "origin")
        head = git("rev-parse", "HEAD")
        if git("status", "--porcelain", "defaults.toml"):
            self.skipTest("defaults.toml has local changes in the code copy")
        defaults = (CODE / "defaults.toml").read_text()

        def restore() -> None:  # the copy as it was; a changed defaults.toml restarts the server once more
            git("remote", "set-url", "origin", url)
            if git("rev-parse", "HEAD") == head:
                return
            before = self.starts()
            git("reset", "-q", "--mixed", head)  # keeps the copy's working tree
            (CODE / "defaults.toml").write_text(defaults)
            self.restarted(before)

        self.addCleanup(restore)
        git("remote", "set-url", "origin", str(bare))
        ver = self.page.locator("#dver")
        old = ver.inner_text()
        toasts = self.page.locator("#toasts")
        ver.click()
        expect(toasts.locator(".toast", has_text="Up to date")).to_contain_text(old)
        git("remote", "set-url", "origin", str(TMP / "no-such-remote.git"))
        ver.click()
        expect(toasts.locator(".toast.err")).to_contain_text("Update failed")
        git("remote", "set-url", "origin", str(bare))
        work = TMP / f"work-{uuid.uuid4().hex[:6]}"
        subprocess.run(["git", "clone", "-q", str(bare), str(work)], check=True)
        with open(work / "defaults.toml", "a") as f:  # a code file: the server restarts on it
            f.write("# an update that lands from the remote\n")
        git("add", ".", cwd=work)
        git("commit", "-q", "-m", "e2e update", cwd=work)
        git("push", "-q", cwd=work)
        new = git("log", "-1", "--format=%h %cs", cwd=work)
        ver.click()
        expect(toasts.locator(".toast", has_text="Updated")).to_contain_text(
            f"{old} → {new}"
        )
        expect(self.page.locator("#dver")).to_have_text(
            new, timeout=60000
        )  # restarted on the new code, page reloaded


class ProcessTest(OwnDashTest):
    """Starting and stopping a dashboard: Ctrl+C, a stale page, state that cannot be restored."""

    def test_ctrl_c_and_stale_page(self) -> None:
        d = self.dash()
        page = self.open(d)
        expect(page.locator("#wsname")).to_have_text("ws")
        page.click(".tab.fixed[data-id=settings]")
        restart = page.locator("#setpage .setsec", has_text="Dashboard server").locator(
            "button", has_text="Restart now"
        )
        d.stop(signal.SIGINT)
        self.assertIn("stopped; tabs keep running in tmux", d.log())
        restart.click()  # nobody answers
        expect(page.locator("#toasts .toast.err")).to_contain_text(
            "dashboard not reachable"
        )
        d.start()  # a fresh process: a new token, so the open page is stale
        restart.click()
        expect(page.locator("#toasts .toast.err").first).to_contain_text("HTTP 403")
        expect(page.locator("#toasts .toast.err").first).to_contain_text("stale page")

    def test_bad_saved_state(self) -> None:
        d = self.dash(env={"DASHBOARD_STATE": str(TMP / "no-such-state.json")})
        self.assertIn("could not restore state", d.log())

    def test_without_terminals(self) -> None:
        d = self.dash(config='extensions = ["work", "settings"]\n')
        page = self.open(d)
        self.assertIsNone(page.evaluate("AGENT"))
        task = d.ws / ".dashboard" / "tasks" / "open" / "2026-12-01_solo.md"
        write(task, "# Solo task\n\n- [ ] a\n")
        page.reload()
        page.locator(".kcard", has_text="Solo task").click()
        expect(page.locator("#tdetail .reader")).to_be_visible()
        expect(page.locator("#tdetail [data-ract=agent]")).to_have_count(
            0
        )  # no agent: no agent button


class StoreTest(OwnDashTest):
    """Tasks and docs live in the shared store; a same-named workspace elsewhere gets its own folder."""

    def test_same_name_gets_own_store(self) -> None:
        main = HOME / "Notes" / "dashboard" / "ws"
        self.assertEqual((WS / ".dashboard" / "tasks").resolve(), main / "tasks")
        d = self.dash("ws", home=HOME)
        home = (d.ws / ".dashboard" / "tasks").resolve().parent
        self.addCleanup(subprocess.run, ["rm", "-rf", str(home)], check=False)
        self.assertNotEqual(home, main)
        self.assertRegex(home.name, r"^ws-\d+$")
        self.assertEqual((home / ".workspace").read_text().strip(), str(d.ws))
        d.stop()
        for x in (
            "tasks",
            "docs",
            "repos",
        ):  # links gone: the next start finds its own store folder again
            (d.ws / ".dashboard" / x).unlink()
        d.start()
        self.assertEqual((d.ws / ".dashboard" / "tasks").resolve().parent, home)
