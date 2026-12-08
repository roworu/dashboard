"""Helpers for e2e tests that need a dashboard of their own (own config, HOME or code) and no network."""

import os
import re
import shutil
import socket
import subprocess
import sys
import time
import unittest
import urllib.request
from pathlib import Path

from e2e import BIN, CODE, TMP, browser, python, track, write

EXTERNAL = re.compile(
    r"^https?://(?!127\.0\.0\.1[:/]|localhost[:/])"
)  # avatars, GitHub links: never fetched


def free_port() -> int:
    """A free TCP port on 127.0.0.1."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def offline(ctx) -> None:
    """Abort every request that leaves this machine (avatars, links opened in new pages)."""
    ctx.route(EXTERNAL, lambda r: r.abort())


def wait_url(url: str, timeout: float = 20) -> bool:
    """True once url answers."""
    end = time.time() + timeout
    while time.time() < end:
        try:
            urllib.request.urlopen(url, timeout=1).close()
            return True
        except OSError:
            time.sleep(0.1)
    return False


class Dash:
    """A dashboard process with its own workspace, HOME and tmux socket; config is extra TOML for the workspace."""

    def __init__(
        self,
        name: str,
        config: str = "",
        code: Path = CODE,
        hub_port: int | None = None,
        setup=None,
    ) -> None:
        self.root = TMP / f"own-{name}"
        self.home, self.ws = self.root / "home", self.root / "ws"
        self.sock = f"dash-e2e-{name}-{os.getpid()}"
        write(
            self.ws / ".dashboard" / "config.toml",
            f'{config}\n[terminals]\ntmux_socket = "{self.sock}"\n[ai]\nport = {free_port()}\n',  # top-level keys first
        )
        self.home.mkdir(parents=True, exist_ok=True)
        if setup:
            setup(self)
        self.port = free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        self.hub_port = hub_port or free_port()
        env = {
            **os.environ,
            "HOME": str(self.home),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "XDG_STATE_HOME": str(self.home / ".local" / "state"),
            "PATH": f"{BIN}:{os.environ['PATH']}",
            "DASHBOARD_HUB_PORT": str(self.hub_port),
        }
        env.pop("DASHBOARD_STATE", None)
        env.pop("TMUX", None)
        self.log = open(self.root / "server.log", "w")  # noqa: SIM115 (open while it runs)
        cmd = (
            python() if code == CODE else [sys.executable]
        )  # coverage only knows the shared code copy
        self.proc = subprocess.Popen(
            [*cmd, str(code / "dashboard.py"), str(self.ws), str(self.port)],
            cwd=self.ws,
            env=env,
            stdout=self.log,
            stderr=subprocess.STDOUT,
        )
        if not wait_url(self.url + "/whoami"):
            self.stop()
            raise RuntimeError(
                "dashboard did not start:\n" + (self.root / "server.log").read_text()
            )

    def stop(self) -> None:
        """End it and its tmux server."""
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        subprocess.run(
            ["tmux", "-L", self.sock, "kill-server"], capture_output=True, check=False
        )
        Path(f"/tmp/tmux-{os.getuid()}/{self.sock}").unlink(missing_ok=True)
        self.log.close()


class OwnPageTest(unittest.TestCase):
    """Base: a page on the class's own dashboard (cls.dash, made in setUpClass); fails on page JS errors."""

    dash: Dash

    @classmethod
    def tearDownClass(cls) -> None:
        cls.dash.stop()

    def setUp(self) -> None:
        self.ctx = browser().new_context(viewport={"width": 1400, "height": 900})
        offline(self.ctx)
        self.page = self.ctx.new_page()
        track(self.page)
        self.errors: list[str] = []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.page.goto(self.dash.url + "/")
        self.addCleanup(self.ctx.close)

    def tearDown(self) -> None:
        self.assertEqual(self.errors, [], "JavaScript errors on the page")

    def post(self, path: str, body: dict | None = None) -> dict:
        """POST an action the way the page does (with its token)."""
        return self.page.evaluate("([p, b]) => post(p, b)", [path, body or {}])


def code_with(name: str, files: dict[str, str]) -> Path:
    """A copy of the code the servers run, plus extra files (e.g. a probe extension in dash/ext)."""
    dst = TMP / f"code-{name}"
    if not dst.exists():
        shutil.copytree(CODE, dst, symlinks=True)
    for rel, text in files.items():
        write(dst / rel, text)
    return dst
