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
    TIMING,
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
    """A dashboard process of its own (for tests that stop, restart or break it), with ws as its project."""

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
        self.sock = f"dash-e2e-core-{os.getpid()}-{Dash.n}"  # tmux_socket: the project's tabs run on <sock>-<folder>
        self.tmux_sock = f"{self.sock}-{re.sub(r'[^a-z0-9]+', '-', ws.name.lower()).strip('-')}"
        write(
            self.home / ".config" / "dashboard" / "config.toml",
            config + f'[terminals]\ntmux_socket = "{self.sock}"\n' + TIMING,
        )
        ws.mkdir(parents=True, exist_ok=True)
        self.data = self.home / "Notes" / "dashboard" / re.sub(r"[^a-z0-9]+", "-", ws.name.lower()).strip("-")  # its store folder
        self.port = port or free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        self.env = {
            **os.environ,
            "HOME": str(self.home),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "XDG_STATE_HOME": str(self.home / ".local" / "state"),
            "PATH": f"{BIN}:{os.environ['PATH']}",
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
        """Stop the process; its tmux tabs keep running."""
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
            ["tmux", "-L", self.tmux_sock, "kill-server"], capture_output=True, check=False
        )
        Path(f"/tmp/tmux-{os.getuid()}/{self.tmux_sock}").unlink(missing_ok=True)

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
    """The HTTP edges of the server: host check, token, unknown routes, bad bodies, static files."""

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

    def test_static_and_data(self) -> None:
        code, body = http(self.url + "/vendor/xterm.js")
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
        f.write_text(good + "\ndef broken(:\n")
        msg = self.page.locator("#msg")
        expect(msg).to_contain_text(
            "Dashboard code changed but does not load", timeout=60000
        )
        self.page.click("#bar a[data-v=settings]")
        self.page.click("[data-setpane=about]")
        self.page.evaluate("say(null)")  # the notice would cover the button
        self.page.locator(".form label", has_text="Server").locator(
            "button", has_text="Restart"
        ).click()
        expect(msg).to_contain_text("Not restarted: the code does not load")
        self.page.evaluate("window.e2eMark = 1")
        f.write_text(good)
        expect(msg).to_contain_text("Dashboard code changed: restarting", timeout=60000)
        self.page.wait_for_function(
            "!window.e2eMark", timeout=60000
        )  # back on the new code: the page reloaded itself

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
        old = self.page.evaluate("VERSION")
        self.page.click("#bar a[data-v=settings]")
        self.page.click("[data-setpane=about]")
        ver = self.page.locator(".form label", has_text="Version").locator("button", has_text="Update")
        msg = self.page.locator("#msg")
        ver.click()
        expect(msg).to_contain_text("Up to date")
        expect(msg).to_contain_text(old)
        git("remote", "set-url", "origin", str(TMP / "no-such-remote.git"))
        ver.click()  # enabled again after the answer
        expect(self.page.locator("#msg.err")).to_contain_text("Update failed")
        git("remote", "set-url", "origin", str(bare))
        work = TMP / f"work-{uuid.uuid4().hex[:6]}"
        subprocess.run(["git", "clone", "-q", str(bare), str(work)], check=True)
        with open(work / "defaults.toml", "a") as f:  # a code file: the server restarts on it
            f.write("# an update that lands from the remote\n")
        git("add", ".", cwd=work)
        git("commit", "-q", "-m", "e2e update", cwd=work)
        git("push", "-q", cwd=work)
        new = git("log", "-1", "--format=%h %cd", "--date=format:%Y-%m-%d %H:%M", cwd=work)
        msg.click()  # the error stays up and covers the button
        ver.click()
        expect(msg).to_contain_text("Updated")
        expect(msg).to_contain_text(f"{old} → {new}")
        self.page.wait_for_function(
            "v => VERSION === v", arg=new, timeout=60000
        )  # restarted on the new code, page reloaded


class ProcessTest(OwnDashTest):
    """Starting and stopping a dashboard: Ctrl+C, a stale page, state that cannot be restored."""

    def test_ctrl_c_and_stale_page(self) -> None:
        d = self.dash()
        page = self.open(d)
        expect(page.locator("#tabs .proj[data-proj=ws] .pn")).to_have_text("ws")
        page.click("#bar a[data-v=settings]")
        page.click("[data-setpane=about]")
        restart = page.locator(".form label", has_text="Server").locator(
            "button", has_text="Restart"
        )
        d.stop(signal.SIGINT)
        self.assertIn("stopped; tabs keep running in tmux", d.log())
        restart.click()  # nobody answers
        expect(page.locator("#msg.err")).to_contain_text("dashboard not reachable")
        d.start()  # a fresh process: a new token, so the open page is stale
        restart.click()
        expect(page.locator("#msg.err")).to_contain_text("HTTP 403")
        expect(page.locator("#msg.err")).to_contain_text("stale page")

    def test_tabs_come_back_after_stop(self) -> None:
        """Ctrl+C or kill -9 stops the server, not the tabs: the next start attaches every tab again, the same
        process with its id, name, description, times, parent and screen."""
        d = self.dash()
        page = self.open(d)
        info = """() => Object.fromEntries(Object.entries(terms).map(([i, t]) => [i, {name: t.name, desc: t.desc, born: t.born,
          active: t.active, agent: t.agent, session: t.session, parent: t.parent, cwd: t.cwd}]))"""
        screen = """id => { const b = terms[id].term.buffer.active; let s = '';
          for (let i = 0; i < b.length; i++) s += b.getLine(i).translateToString(true) + '\\n'; return s; }"""

        def new_tab(act) -> str:
            before = set(page.evaluate("Object.keys(terms)"))
            act()
            page.wait_for_function("n => Object.keys(terms).some(i => !n.includes(i))", arg=list(before), timeout=15_000)
            return next(i for i in page.evaluate("Object.keys(terms)") if i not in before)

        def type_line(tid: str, text: str) -> None:
            page.locator(f"#tabs a.tab[data-v='term:{tid}']").click()
            page.evaluate("id => terms[id].term.focus()", tid)
            page.keyboard.type(text)
            page.keyboard.press("Enter")

        def wait_screen(tid: str, text: str) -> None:
            page.wait_for_function(f"([id, want]) => terms[id] && ({screen})(id).includes(want)", arg=[tid, text], timeout=30_000)

        def pane_pid(tid: str) -> str:
            return subprocess.run(["tmux", "-L", d.tmux_sock, "display-message", "-p", "-t", f"tab-{tid}", "#{pane_pid}"],
                                  capture_output=True, text=True, check=False).stdout.strip()

        shell = new_tab(lambda: page.click("[data-term-new=shell]"))
        agent = new_tab(lambda: page.click("[data-term-new=agent]"))
        child = new_tab(lambda: page.evaluate("p => post('/agent', p)", {"kind": "free", "project": "ws", "parent": f"tab-{agent}"}))
        page.evaluate("id => post('/term/rename', {id: +id, name: 'my shell'})", shell)
        page.evaluate("id => post('/term/describe', {id: +id, desc: 'checks the restart'})", agent)
        type_line(shell, "echo pre-$((50+5))")
        wait_screen(shell, "pre-55")
        type_line(agent, "hello")
        wait_screen(agent, "got: hello")
        page.wait_for_function("ids => ids.every(i => terms[i]?.born) && terms[ids[0]].active && terms[ids[1]].active"
                               " && terms[ids[0]].name === 'my shell' && terms[ids[1]].desc", arg=[shell, agent, child], timeout=15_000)
        want, pids = page.evaluate(info), {t: pane_pid(t) for t in (shell, agent, child)}
        self.assertEqual(want[shell]["name"], "my shell")
        self.assertEqual(want[agent]["desc"], "checks the restart")
        self.assertEqual((want[agent]["agent"], want[child]["parent"]), ("claude", f"tab-{agent}"))
        self.assertTrue(all(pids.values()))

        for sig in (signal.SIGINT, signal.SIGKILL):
            with self.subTest(signal=sig.name):
                d.stop(sig)
                self.assertFalse(up(d.url))
                if sig == signal.SIGINT:
                    self.assertIn("stopped; tabs keep running in tmux", d.log())
                self.assertEqual({t: pane_pid(t) for t in pids}, pids)  # the tabs' programs still run
                d.start()
                page = self.open(d)  # the old page's token is stale
                page.wait_for_function("ids => ids.every(i => terms[i]?.born)", arg=list(pids), timeout=15_000)
                self.assertEqual(page.evaluate(info), want)
                self.assertEqual({t: pane_pid(t) for t in pids}, pids)
                page.locator(f"#tabs a.tab[data-v='term:{shell}']").click()
                wait_screen(shell, "pre-55")  # tmux kept the screen
                type_line(shell, f"echo {sig.name}-$((50+6))")
                wait_screen(shell, f"{sig.name}-56")
                type_line(agent, f"after {sig.name}")
                wait_screen(agent, f"got: after {sig.name}")
                want = page.evaluate(info)  # typing moved the last message time

    def test_bad_saved_state(self) -> None:
        d = self.dash(env={"DASHBOARD_STATE": str(TMP / "no-such-state.json")})
        self.assertIn("could not restore state", d.log())

    def test_without_terminals(self) -> None:
        d = self.dash(config='extensions = ["work"]\n')
        page = self.open(d)
        self.assertIsNone(page.evaluate("AGENT"))
        task = d.data / "tasks" / "open" / "2026-12-01_solo.md"
        write(task, "# Solo task\n\n- [ ] a\n")
        page.reload()
        page.click("#bar a[data-v=tasks]")
        card = page.locator("#view details.card", has_text="Solo task")
        card.locator("summary").click()
        expect(card.locator(".cb")).to_be_visible()
        expect(card.locator("[data-work-agent]")).to_have_count(0)  # no agent: no agent button


class StoreTest(OwnDashTest):
    """Tasks and docs live in the shared store; a same-named project elsewhere on this machine gets its own folder."""

    def test_same_name_gets_own_store(self) -> None:
        main = HOME / "Notes" / "dashboard" / "ws"
        self.assertEqual((main / ".workspace").read_text().strip(), f"{socket.gethostname()} {WS}")
        self.assertFalse((WS / ".dashboard").exists())  # nothing of the dashboard in the project folder
        store = HOME / "Notes" / "dashboard"
        before = set(store.iterdir())
        d = self.dash("ws", config=f'[work]\nstore = "{store}"\n')  # the shared server's store
        (home,) = set(store.iterdir()) - before
        self.addCleanup(subprocess.run, ["rm", "-rf", str(home)], check=False)
        self.assertRegex(home.name, r"^ws-\d+$")
        self.assertEqual((home / ".workspace").read_text().strip(), f"{socket.gethostname()} {d.ws}")
        d.stop()
        d.start()  # the next start finds its own store folder again
        self.assertEqual(set(store.iterdir()) - before, {home})
