"""E2E harness: the real dashboard on a throwaway workspace, driven by Chromium (Playwright).

One server and one browser for the whole run. The server gets a temp HOME, its own tmux socket and fake
claude / pi / gh / docker / podman on PATH, so nothing reaches the network or the user's tmux and agents.
Run: uv run --no-project --with playwright python -m unittest discover -s e2e -t .
(once: uv run --no-project --with playwright python -m playwright install chromium)"""

import atexit
import json
import os
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

from playwright.sync_api import Page, expect, sync_playwright

CODE = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp(prefix="dashboard-e2e-"))
HOME, WS, BIN = TMP / "home", TMP / "ws", TMP / "bin"
SOCKET = f"dash-e2e-{os.getpid()}"
# Fake agent: prints its args, echoes each line; "busy" shows Claude's working line for 2 s, "ask" a question.
FAKE_AGENT = r"""#!/usr/bin/env bash
case "$1 $2" in "mcp list"|"auth status") echo "{}"; exit 0;; esac
echo "fake-agent $*"
while IFS= read -r l; do
  case "$l" in
    busy) echo "✻ Thinking… (1s · esc to interrupt)"; sleep 2; echo "done";;
    ask) echo "Do you want to proceed?";;
    exit) exit 0;;
    *) echo "got: $l";;
  esac
done
"""
FAKE_FAIL = "#!/bin/sh\necho 'not available in e2e' >&2\nexit 1\n"


def free_port() -> int:
    """A free TCP port on 127.0.0.1."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def write(path: Path, text: str, exe: bool = False) -> Path:
    """Write a file, making its folder; exe makes it executable."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    if exe:
        path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


def tmux(*args: str) -> subprocess.CompletedProcess:
    """Run tmux on the test socket."""
    return subprocess.run(["tmux", "-L", SOCKET, *args], capture_output=True, text=True, check=False)


class Server:
    """The dashboard process under test."""

    def __init__(self) -> None:
        for name in ("claude", "pi"):
            write(BIN / name, FAKE_AGENT, exe=True)
        for name in ("gh", "docker", "podman"):
            write(BIN / name, FAKE_FAIL, exe=True)
        write(WS / ".dashboard" / "config.toml", f'[terminals]\ntmux_socket = "{SOCKET}"\n')
        HOME.mkdir(parents=True, exist_ok=True)
        self.port = free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        env = {**os.environ, "HOME": str(HOME), "XDG_CONFIG_HOME": str(HOME / ".config"),
               "XDG_STATE_HOME": str(HOME / ".local" / "state"), "PATH": f"{BIN}:{os.environ['PATH']}",
               "DASHBOARD_HUB_PORT": str(free_port())}
        env.pop("DASHBOARD_STATE", None)
        env.pop("TMUX", None)
        self.log = open(TMP / "server.log", "w")  # noqa: SIM115 (open for the whole run)
        self.proc = subprocess.Popen([sys.executable, str(CODE / "dashboard.py"), str(WS), str(self.port)],
                                     cwd=WS, env=env, stdout=self.log, stderr=subprocess.STDOUT)
        for _ in range(100):
            try:
                with urllib.request.urlopen(self.url + "/whoami", timeout=1) as r:
                    if json.load(r)["root"] == str(WS):
                        return
            except OSError:
                time.sleep(0.1)
        self.stop()
        raise RuntimeError("dashboard did not start:\n" + (TMP / "server.log").read_text())

    def stop(self) -> None:
        """End the server and the test tmux server."""
        self.proc.terminate()
        try:
            self.proc.wait(10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        tmux("kill-server")
        self.log.close()


_server: Server | None = None
_pw = _browser = None


def server() -> Server:
    """The shared server, started on first use."""
    global _server
    if not _server:
        _server = Server()
    return _server


def browser():
    """The shared Chromium, started on first use."""
    global _pw, _browser
    if not _browser:
        _pw = sync_playwright().start()
        _browser = _pw.chromium.launch()
    return _browser


@atexit.register
def _cleanup() -> None:
    if _browser:
        _browser.close()
        _pw.stop()
    if _server:
        _server.stop()
    shutil.rmtree(TMP, ignore_errors=True)


class PageTest(unittest.TestCase):
    """Base: a fresh browser page on the dashboard per test; fails on page JS errors."""

    def setUp(self) -> None:
        self.srv = server()
        self.ctx = browser().new_context(viewport={"width": 1400, "height": 900})
        self.page: Page = self.ctx.new_page()
        self.errors: list[str] = []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.page.goto(self.srv.url + "/")
        self.addCleanup(self.ctx.close)

    def tearDown(self) -> None:
        self.assertEqual(self.errors, [], "JavaScript errors on the page")

    def post(self, path: str, body: dict | None = None) -> dict:
        """POST an action the way the page does (with its token)."""
        return self.page.evaluate("([p, b]) => post(p, b)", [path, body or {}])


__all__ = ["CODE", "HOME", "WS", "PageTest", "expect", "server", "tmux", "write"]
