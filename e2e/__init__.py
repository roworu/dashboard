"""E2E harness: the real dashboard with one throwaway project (WS, slug "ws"), driven by Chromium (Playwright).

One server and one browser for the whole run. The server gets a temp HOME, its own tmux socket prefix and fake
claude / pi / gh / docker / podman on PATH, so nothing reaches the network or the user's tmux and agents.
Servers run from a copy of the code made at start, so edits during a run do not restart them (watch_self).
Run: e2e/run.sh (the files in parallel; it makes .venv here with Playwright and Chromium), or after it:
PLAYWRIGHT_BROWSERS_PATH=.venv/ms-playwright .venv/bin/python -m unittest discover -s e2e -t .
E2E_JS_COVERAGE=1 also measures which lines of the page's own JS ran (block coverage over all tests) and writes
the lines that never ran to e2e-js-coverage.txt. Coverage is taken when the browser context closes: call track()
before registering ctx.close, and lines that ran just before a page reload or navigation are lost (they show as
not run). E2E_PY_COVERAGE=1 (after `uv pip install --python .venv coverage`) runs the servers under
coverage.py (branches) and writes their report to e2e-py-coverage.txt.
Tests change what a tool answers with fake(name, script); the fakes are scripts in BIN, first on the servers' PATH."""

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

SRC = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp(prefix="dashboard-e2e-")).resolve()  # macOS: /var is a link to /private/var, and the code resolves paths
HOME, WS, BIN, CODE = TMP / "home", TMP / "ws", TMP / "bin", TMP / "code"
DATA = HOME / "Notes" / "dashboard" / "ws"  # the project's folder in the store: its tasks, pages and AGENTS.md
shutil.copytree(SRC, CODE, symlinks=True, ignore=shutil.ignore_patterns("tests", "e2e", "assets", "__pycache__", ".*cache", ".coverage"))
if (SRC / "assets").exists():
    (CODE / "assets").symlink_to(SRC / "assets")  # fonts: big, read only
SOCKET = f"dash-e2e-{os.getpid()}"  # [terminals] tmux_socket: the project's tabs run on <SOCKET>-ws
# Fake agent. It re-execs as `claude` / `pi` (tmux reads argv[0], so the tab gets an agent status) and redraws the
# screen like a TUI: prints its args, then echoes each line; "busy" shows Claude's working line for 3 s without a
# child process, "ask" its question. Like Claude Code it writes its status to ~/.claude/sessions/<pid>.json.
AS = TMP / "as"  # bash copies named like the agents: tmux shows a process's own name (macOS ignores exec -a)
FAKE_AGENT = r"""#!/bin/bash
[ -z "$FAKE_AS" ] && FAKE_AS=1 exec "@AS@/$(basename "$0")" "$0" "$@"
case "$1 $2" in "mcp list"|"auth status") echo "{}"; exit 0;; esac
st() { mkdir -p "$HOME/.claude/sessions"; printf '{"pid": %d, "status": "%s"}' $$ "$1" > "$HOME/.claude/sessions/$$.json"; }
st idle
echo "fake-agent $*"
while IFS= read -r l; do
  printf '\033[2J\033[H'
  case "$l" in
    busy) st busy; printf '✻ Thinking… (1s · esc to interrupt)'; end=$((SECONDS + 3)); while ((SECONDS < end)); do :; done
          printf '\r\033[2Kdone\n'; st idle;;
    ask) st waiting; echo "Do you want to proceed?";;
    *) st idle; echo "got: $l";;
  esac
done
""".replace("@AS@", str(AS))
FAKE_FAIL = "#!/bin/sh\necho 'not available in e2e' >&2\nexit 1\n"
PICK = TMP / "pick"  # the folder the fake folder picker (zenity) answers; none: cancelled
FAKE_PICK = f"#!/bin/sh\n[ -s '{PICK}' ] || exit 1\ncat '{PICK}'\n"
PY_COV = TMP / "pycov"
TIMING = "[timing]\nwatch_every = 0.3\nstatus_every = 0.3\nsession_stop = 1\noutside_every = 0.5\n"  # short waits: see defaults.toml


COV_RUN = """import os, runpy, sys
import coverage
cov = coverage.Coverage(data_file=sys.argv[1], data_suffix=True, branch=True, source=[sys.argv[2]])
cov.start()
_execv = os.execv
def execv(*a):  # a self-reload replaces the process: save first
    cov.stop(); cov.save(); _execv(*a)
os.execv = execv
sys.argv = sys.argv[3:]
try:
    runpy.run_path(sys.argv[0], run_name="__main__")
finally:
    cov.stop(); cov.save()
"""


def python() -> list[str]:
    """The command that runs a dashboard (dashboard.py and its args follow); under coverage with E2E_PY_COVERAGE."""
    if not os.environ.get("E2E_PY_COVERAGE"):
        return [sys.executable]
    run = write(PY_COV / "run.py", COV_RUN)
    return [sys.executable, str(run), str(PY_COV / ".coverage"), str(CODE / "dash")]


def fake(name: str, script: str) -> callable:
    """Replace the fake tool `name` in BIN with a script; returns a function that puts the old one back."""
    path = BIN / name
    old = path.read_text() if path.exists() else None
    write(path, script, exe=True)
    return lambda: write(path, old, exe=True) if old is not None else path.unlink(missing_ok=True)


def py_report() -> None:
    """Combine the servers' coverage data and write the report."""
    if not PY_COV.is_dir():
        return
    cov = [sys.executable, "-m", "coverage"]
    subprocess.run([*cov, "combine", f"--data-file={PY_COV}/.coverage", str(PY_COV)], capture_output=True, check=False)
    r = subprocess.run([*cov, "report", "-m", "-i", f"--data-file={PY_COV}/.coverage"], capture_output=True, text=True, check=False)
    out = r.stdout.replace(str(CODE) + "/", "")
    (SRC / "e2e-py-coverage.txt").write_text(out)
    print(out.strip().splitlines()[-1] if out.strip() else r.stderr, f"\nserver coverage: {SRC / 'e2e-py-coverage.txt'}", file=sys.stderr)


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


AS.mkdir(parents=True)
for _n in ("claude", "pi"):  # written once: a test's fake() set before the first server() stays
    write(BIN / _n, FAKE_AGENT, exe=True)
    shutil.copyfile("/bin/bash", AS / _n)
    (AS / _n).chmod(0o755)
    if sys.platform == "darwin":  # a copied system binary runs only signed again
        subprocess.run(["codesign", "-f", "-s", "-", str(AS / _n)], capture_output=True, check=True)
for _n in ("gh", "docker", "podman"):
    write(BIN / _n, FAKE_FAIL, exe=True)
for _n in ("zenity", "osascript"):  # never the real picker (macOS: osascript)
    write(BIN / _n, FAKE_PICK, exe=True)


def tmux(*args: str) -> subprocess.CompletedProcess:
    """Run tmux on the test socket."""
    return subprocess.run(["tmux", "-L", f"{SOCKET}-ws", *args], capture_output=True, text=True, check=False)


class Server:
    """The dashboard process under test."""

    def __init__(self) -> None:
        write(HOME / ".config" / "dashboard" / "config.toml", f'[terminals]\ntmux_socket = "{SOCKET}"\n' + TIMING)
        write(WS / "README.md", "e2e project\n")  # not empty: VS Code checks the folder mount on a folder with files
        self.port = free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        env = {**os.environ, "HOME": str(HOME), "XDG_CONFIG_HOME": str(HOME / ".config"),
               "XDG_STATE_HOME": str(HOME / ".local" / "state"), "PATH": f"{BIN}:{os.environ['PATH']}"}
        env.pop("DASHBOARD_TOKEN", None)
        env.pop("TMUX", None)
        self.log = open(TMP / "server.log", "w")  # noqa: SIM115 (open for the whole run)
        self.proc = subprocess.Popen([*python(), str(CODE / "dashboard.py"), str(WS), str(self.port)],
                                     cwd=WS, env=env, stdout=self.log, stderr=subprocess.STDOUT)
        for _ in range(100):
            try:
                with urllib.request.urlopen(self.url + "/projects", timeout=1) as r:
                    if any(p["path"] == str(WS) and p["open"] for p in json.load(r)):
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
        Path(f"/tmp/tmux-{os.getuid()}/{SOCKET}-ws").unlink(missing_ok=True)  # kill-server leaves the socket file
        self.log.close()


_server: Server | None = None
_pw = _browser = None


JS_COV: dict[str, bool] = {}  # line text of the pages' inline scripts (any page) -> ran in some test
JS_COV_FILE = SRC / "e2e-js-coverage.txt"


def track(page: Page) -> None:
    """With E2E_JS_COVERAGE, record block coverage of the page's inline scripts until its context closes."""
    if not os.environ.get("E2E_JS_COVERAGE"):
        return
    cdp = page.context.new_cdp_session(page)
    scripts: dict[str, str] = {}  # inline script id -> page url
    cdp.on("Debugger.scriptParsed", lambda e: e["url"].startswith("http") and not e["url"].endswith(".js")
           and scripts.__setitem__(e["scriptId"], e["url"]))
    for m in ("Profiler.enable", "Debugger.enable"):
        cdp.send(m)
    cdp.send("Profiler.startPreciseCoverage", {"callCount": True, "detailed": True})

    def take() -> None:
        try:
            res = cdp.send("Profiler.takePreciseCoverage")["result"]
        except Exception:  # noqa: BLE001 (page already gone)
            return
        for sc in res:
            if sc["scriptId"] not in scripts:
                continue
            try:
                src = cdp.send("Debugger.getScriptSource", {"scriptId": sc["scriptId"]})["scriptSource"]
            except Exception:  # noqa: BLE001
                continue
            ranges = sorted((r for f in sc["functions"] for r in f["ranges"]), key=lambda r: r["startOffset"] - r["endOffset"])
            ran = bytearray(len(src))  # innermost range wins: paint the biggest first
            for r in ranges:
                ran[r["startOffset"]:r["endOffset"]] = (b"\1" if r["count"] else b"\0") * (r["endOffset"] - r["startOffset"])
            lines, pos = JS_COV, 0
            for line in src.split("\n"):
                text = line.strip()
                if text and not text.startswith(("let PROJECTS", "//")):  # the consts line differs per server state
                    lines[text] = lines.get(text, False) or any(ran[pos + i] for i, c in enumerate(line) if not c.isspace())
                pos += len(line) + 1

    orig = page.context.close
    page.context.close = lambda *a, **k: (take(), orig(*a, **k))[1]


def js_report() -> None:
    """Write the JS lines no test ran, with a summary."""
    miss = [t for t, ok in JS_COV.items() if not ok]
    n = len(JS_COV)
    head = f"page JS: {n - len(miss)}/{n} lines ran ({100 * (n - len(miss)) // max(n, 1)}%)"
    JS_COV_FILE.write_text("\n".join([head, *(f"  {t[:240]}" for t in miss)]) + "\n")
    print(head, f"\nuncovered lines: {JS_COV_FILE}", file=sys.stderr)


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
    if JS_COV:
        js_report()
    if _browser:
        _browser.close()
        _pw.stop()
    if _server:
        _server.stop()
    py_report()
    shutil.rmtree(TMP, ignore_errors=True)


class PageTest(unittest.TestCase):
    """Base: a fresh browser page on the dashboard per test; fails on page JS errors."""

    def setUp(self) -> None:
        self.srv = server()
        self.ctx = browser().new_context(viewport={"width": 1400, "height": 900})
        self.page: Page = self.ctx.new_page()
        track(self.page)
        self.errors: list[str] = []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.page.goto(self.srv.url + "/")
        self.addCleanup(self.ctx.close)

    def tearDown(self) -> None:
        self.assertEqual(self.errors, [], "JavaScript errors on the page")

    def fake(self, name: str, script: str) -> None:
        """Replace a fake tool for this test only."""
        self.addCleanup(fake(name, script))

    def post(self, path: str, body: dict | None = None) -> dict:
        """POST an action the way the page does (with its token)."""
        return self.page.evaluate("([p, b]) => post(p, b)", [path, body or {}])


__all__ = ["PICK", "BIN", "CODE", "FAKE_AGENT", "free_port", "HOME", "SRC", "TMP", "WS", "browser", "fake", "python", "PageTest", "expect", "server", "tmux", "track", "write"]
