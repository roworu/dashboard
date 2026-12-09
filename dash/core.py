"""Dashboard core: config, shared helpers, extension loading, HTTP server and self-reload.

Usage: dashboard.py [workspace] [port]; the workspace defaults to the current folder.
Config, later wins: defaults.toml (here), ~/.config/dashboard/config.toml, <workspace>/.dashboard/config.toml.
<workspace>/.dashboard/ also holds icons/ (link favicons) and state.json (choices made in the page).
Extensions are modules in dash/ext/, listed in `extensions`; dash/ext/__init__.py says what one can define."""

import html
import importlib
import json
import os
import re
import secrets
import signal
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from dash import hub

TOOLS = Path(__file__).resolve().parent.parent  # the folder with dashboard.py, defaults.toml, vendor/
VENDOR = TOOLS / "vendor"
_args = sys.argv[1:]
PORT = int(next((a for a in _args if a.isdigit()), 8765))
ROOT = Path(next((a for a in _args if not a.isdigit()), ".")).expanduser().resolve()  # the workspace
WS_DIR = ROOT / ".dashboard"  # workspace overrides: config.toml, icons/, state.json
RULES = WS_DIR / "AGENTS.md"  # workspace rules: agent tabs get them in their system prompt (not in the folder)
CONFIGS = [  # later wins
    TOOLS / "defaults.toml",
    Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "dashboard" / "config.toml",
    WS_DIR / "config.toml",
]
ASSETS_HOME = TOOLS / "assets"  # terminal fonts: run.sh downloads them here (not kept in git)
FONTS = ["JetBrainsMonoNerdFontMono-Regular.ttf", "JetBrainsMonoNerdFontMono-Bold.ttf",
         "HackNerdFontMono-Regular.ttf", "HackNerdFontMono-Bold.ttf"]


def merge(a: dict, b: dict) -> dict:
    """b over a; tables merge, everything else (lists too) is replaced."""
    out = dict(a)
    for k, v in b.items():
        out[k] = merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


CFG: dict = {}
for _f in CONFIGS:
    if _f.is_file():
        CFG = merge(CFG, tomllib.loads(_f.read_text()))
NAME = CFG.get("name") or ROOT.name
SLUG = re.sub(r"[^a-z0-9]+", "-", ROOT.name.lower()).strip("-") or "root"  # per-workspace names (tmux socket, labels)
LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]"}


def conf(module: str) -> dict:
    """Config table of an extension module (by its __name__ or short name)."""
    return CFG.get(module.rsplit(".", 1)[-1], {})


def enabled(name: str) -> bool:
    """True if the extension is listed in the config."""
    return name in CFG.get("extensions", [])


def local_host(h: str | None) -> bool:
    """True if the Host header names this machine; any port, so an ssh -L tunnel works. Blocks DNS rebinding."""
    return re.sub(r":\d+$", "", h or "") in LOCAL_HOSTS
CACHE_TTL = 120  # seconds; gh and `claude mcp list` / `pi mcp list` are slow
# Lines holding a credential-looking value are never sent to the page (the access checklist had some).
# Matches values, not words: `token: x`, long mixed-case runs, long hex, known token prefixes. URLs are skipped.
SECRET_RES = [
    re.compile(r"(token|secret|password|passwd|pwd|api[_-]?key|\bpat)\s*[:=]\s*\S{6,}", re.IGNORECASE),
    re.compile(r"(?=[A-Za-z0-9+=]*\d)(?=[A-Za-z0-9+=]*[a-z])(?=[A-Za-z0-9+=]*[A-Z])[A-Za-z0-9+=]{20,}"),
    re.compile(r"\b[a-fA-F0-9]{32,}\b"),
    re.compile(r"\b(gh[pousr]_|github_pat_|xox[bpas]-|AKIA)[A-Za-z0-9_]{10,}"),
]
URL = re.compile(r"https?://\S+")


def is_secret(line: str) -> bool:
    """True if the line holds a credential-looking value."""
    line = URL.sub("", line)
    return any(r.search(line) for r in SECRET_RES)

LINK = re.compile(r"\[([^\]]+)\]\((\S+?)(?:\s+\"[^\"]*\")?\)")
CHECK = re.compile(r"^(\s*[-*] \[)([ xX])(\]\s*)(.*)$")
# Per-run token required on every action: stops other web pages from using this server.
TOKEN = secrets.token_urlsafe(16)
# No prompts from git or ssh: a fetch must fail, not hang.
GIT_ENV = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "SSH_ASKPASS_REQUIRE": "never"}
_cache: dict[str, tuple[float, object]] = {}
def run(cmd: list[str], cwd: Path | None = None, timeout: int = 60) -> tuple[int, str]:
    """Run a command without a tty, return (exit code, stdout+stderr)."""
    try:
        p = subprocess.run(
            cmd,
            cwd=cwd,
            env=GIT_ENV,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            start_new_session=True,
        )
        return p.returncode, (p.stdout + p.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)


def cached(key: str, fn, fresh: bool):
    """Return fn() result, reusing it for CACHE_TTL seconds."""
    hit = _cache.get(key)
    if hit and not fresh and time.time() - hit[0] < CACHE_TTL:
        return hit[1]
    val = fn()
    _cache[key] = (time.time(), val)
    return val



def esc(s: object) -> str:
    """HTML-escape any value."""
    return html.escape(str(s))


def toast(kind: str, title: str, body: str = "", **extra) -> dict:
    """Action result shown as a notice on the page."""
    return {"toast": {"kind": kind, "title": title, "body": body}, **extra}


def ago(ts: float) -> str:
    """Short 'N min ago' text."""
    m = int(time.time() - ts) // 60
    return "just now" if m < 1 else f"{m} min ago" if m < 60 else f"{m // 60} h ago"


def span(sec: float) -> str:
    """A duration as '40 s', '12 min', '5 h' or '3 days'."""
    return (f"{round(sec)} s" if sec < 90 else f"{round(sec / 60)} min" if sec < 5400
            else f"{round(sec / 3600)} h" if sec < 172800 else f"{round(sec / 86400)} days")


def clean(text: str) -> str:
    """Drop lines that look like secrets."""
    return "\n".join(l for l in text.splitlines() if not is_secret(l))


def inline(text: str) -> str:
    """Escape text, turn markdown links and URLs into anchors."""
    out, pos = [], 0
    for m in LINK.finditer(text):
        out.append(esc(text[pos : m.start()]))
        out.append(f'<a href="{esc(m[2])}" target=_blank>{esc(m[1])}</a>')
        pos = m.end()
    out.append(esc(text[pos:]))
    s = "".join(out)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", s)
    s = re.sub(
        r"(?<![\w\"'/=])(https?://[^\s<>\"')]+)",
        r"<a href='\1' target=_blank>\1</a>",
        s,
    )
    return s


def form(
    action: str,
    label: str,
    prompt_box: bool = False,
    primary: bool = False,
    **fields: str,
) -> str:
    """Small form; the page script posts it as JSON with the token."""
    hidden = "".join(
        f"<input type=hidden name={k} value='{esc(v)}'>" for k, v in fields.items()
    )
    box = (
        "<input name=extra placeholder='extra instructions (optional)'>"
        if prompt_box
        else ""
    )
    cls = " class=primary" if primary else ""
    return f"<form action={action} class=act>{hidden}{box}<button{cls}>{label}</button></form>"


def render_md(rows: list[tuple[int, str]]) -> str:
    """Small markdown renderer; checkboxes carry their file line number. Secret lines are hidden."""
    out: list[str] = []
    mode = None  # None, "ul", "pre" or "table"
    tags = {
        "ul": ("<ul>", "</ul>"),
        "pre": ("<pre>", "</pre>"),
        "table": ("<table>", "</table>"),
    }

    def switch(new: str | None) -> None:
        nonlocal mode
        if mode != new:
            out.append(tags[mode][1] if mode else "")
            out.append(tags[new][0] if new else "")
            mode = new

    for i, l in rows:
        if l.strip().startswith("```"):
            switch(None if mode == "pre" else "pre")
            continue
        if is_secret(l):
            if mode != "pre":
                switch(None)
            out.append(
                "🔒 line hidden (looks like a secret)\n"
                if mode == "pre"
                else "<p class=meta>🔒 line hidden (looks like a secret)</p>"
            )
            continue
        if mode == "pre":
            out.append(esc(l) + "\n")
        elif m := CHECK.match(l):
            switch("ul")
            on = m[2] in "xX"
            out.append(
                f"<li class='chk{' checked' if on else ''}'><label><input type=checkbox data-line={i}"
                f"{' checked' if on else ''}> {inline(m[4])}</label></li>"
            )
        elif m := re.match(r"^\s*(?:[-*]|\d+\.)\s+(.*)$", l):
            switch("ul")
            out.append(f"<li>{inline(m[1])}</li>")
        elif l.lstrip().startswith("|"):
            if not re.match(r"^\s*\|[\s:|-]+\|\s*$", l):  # skip the |---| row
                switch("table")
                cells = l.strip().strip("|").split("|")
                out.append(
                    "<tr>"
                    + "".join(f"<td>{inline(c.strip())}</td>" for c in cells)
                    + "</tr>"
                )
        elif m := re.match(r"^(#{1,6})\s+(.*)$", l):
            switch(None)
            if len(m[1]) > 1:  # the H1 is the card title
                lvl = min(len(m[1]) + 2, 6)
                out.append(f"<h{lvl}>{inline(m[2])}</h{lvl}>")
        elif not l.strip():
            switch(None)
        else:
            switch(None)
            out.append(f"<p>{inline(l)}</p>")
    switch(None)
    return "".join(out)


# ---- targets: what an agent tab or an editor opens for a kind of thing (repo, PR, task, ...) ----


@dataclass
class Target:
    cwd: Path | None  # None: no local folder (e.g. a PR whose repo is not cloned)
    title: str  # tab title
    prompt: str = ""  # first message for the agent
    name: str = ""  # agent session name and tab title, if not title
    args: tuple[str, ...] = ()  # extra arguments for the agent command (e.g. --resume <id>)


TARGETS = {"root": lambda name: Target(ROOT, ROOT.name)}  # kind -> fn(name) -> Target; raise ValueError if unknown


def target(kind: str, name: str) -> Target:
    """Resolve a kind and name to a Target; ValueError if unknown."""
    if kind not in TARGETS:
        raise ValueError(f"unknown kind: {kind}")
    return TARGETS[kind](name)


# ---- coding agents (Claude Code, pi, ...): each is an extension with AGENT = Agent(...) ----


@dataclass
class Agent:
    name: str  # extension name, e.g. "claude"
    label: str  # shown on buttons, e.g. "Claude"
    cmd: Callable[[str, str], list[str]]  # (title, prompt) -> command that starts it in a terminal tab
    commands: tuple[str, ...]  # foreground process names (tmux pane_current_command) while it runs
    busy: str = ""  # regex on the screen while it works ("" = unknown)
    ask: str = ""  # regex on the screen while it waits for you
    shells: str = ""  # regex on the command line of its child processes that run tool commands (background shells, monitors)
    subagents: str = ""  # regex on the screen; each matching line is a subagent it runs
    icon: str = ""  # svg path for its tabs and buttons
    color: str = ""  # its icon color
    resume: tuple[str, ...] = ()  # args that continue its newest session in the folder (moving a session started outside)
    rules: tuple[str, ...] = ()  # args that add the RULES file to its system prompt; "{}" = the file
    mcp: Callable[[], list[dict] | str] | None = None  # its MCP servers [{name, ok, detail}], or an error text (ai.py block)
    tools: Callable[[dict], list[str]] | None = None  # args that add the dashboard's MCP server (MCP_SERVER) for one run


# The dashboard's own MCP server (tasks and notes, dash/mcp.py) as an mcp.json entry; agent tabs get it through Agent.tools.
MCP_SERVER = {"command": sys.executable, "args": [str(TOOLS / "dashboard.py"), "--mcp", str(ROOT)]}


AGENTS: dict[str, Agent] = {}  # from the loaded extensions, in config order


# ---- data sources: what a panel on a board shows (dash/boards.py, page.py draws them) ----


@dataclass
class Source:
    title: str  # panel title and name in the Add panel list
    fn: Callable[[dict], dict]  # options -> data for the visualization (see page.py VIZ); options["fresh"]: skip caches
    viz: str = "list"  # how it is drawn: stat, list, table, bars, html, or one an extension's JS adds (hooks.viz)
    board: str = ""  # board it starts on when there is no boards.json yet ("dash"); "" = only via Add panel
    w: int = 4  # size in grid cells: 12 columns, rows of 40 px
    h: int = 6
    every: int = 15  # seconds between refreshes while its board is shown; 0 = the visualization loads by itself
    options: dict = field(default_factory=dict)  # name -> default; the panel editor shows one input per option
    about: str = ""  # one line in the Add panel list
    single: bool = False  # at most one panel (the visualization uses fixed element ids)
    order: int = 50  # place on a default board: lower first, then extension order


SOURCES: dict[str, Source] = {}  # "<extension>.<key>" -> Source
_data_cache: dict[str, tuple[float, dict]] = {}


def source_data(src: str, opts: dict, fresh: bool = False) -> dict:
    """Data of a source for one panel; options are cast to the types of their defaults, unknown ones dropped."""
    s = SOURCES.get(src)
    if not s:
        return {"error": f"unknown source {src}"}
    o = {}
    for k, default in s.options.items():
        v = opts.get(k, default)
        try:
            o[k] = v if isinstance(default, str | list) and isinstance(v, type(default)) else type(default)(v)
        except (TypeError, ValueError):
            o[k] = default
    key = src + json.dumps(o, sort_keys=True)
    hit = _data_cache.get(key)
    if hit and not fresh and time.time() - hit[0] < max(1, s.every - 1):
        return hit[1]
    try:
        d = s.fn({**o, "fresh": fresh})
    except Exception as e:  # noqa: BLE001 (one broken source must not break the page)
        d = {"error": repr(e)}
    _data_cache[key] = (time.time(), d)
    return d


def forget(src: str) -> None:
    """Drop the cached data of a source, so the next panel load runs it (after an action that changed it)."""
    for k in [k for k in _data_cache if k.startswith(src + "{")]:
        del _data_cache[k]


def agent() -> Agent | None:
    """The agent every AI action uses: picked in the page, else config `agent`, else the first one; None without terminals."""
    if not enabled("terminals") or not AGENTS:
        return None
    return AGENTS.get(setting("agent", "")) or AGENTS.get(CFG.get("agent", "")) or next(iter(AGENTS.values()))


# ---- settings changed in the page; kept in a file that is not code, so a change does not restart the server ----
STATE_FILE = WS_DIR / "state.json"


def setting(key: str, default=None):
    """A saved page setting."""
    try:
        return json.loads(STATE_FILE.read_text()).get(key, default)
    except (OSError, ValueError):
        return default


def set_setting(key: str, value) -> None:
    """Save a page setting."""
    try:
        d = json.loads(STATE_FILE.read_text())
    except (OSError, ValueError):
        d = {}
    d[key] = value
    STATE_FILE.parent.mkdir(exist_ok=True)
    STATE_FILE.write_text(json.dumps(d, indent=2) + "\n")


# ---- events to the page: one condition wakes every open event stream ----

COND = threading.Condition()
_state = {"version": 0}
NOTICES: list[dict] = []  # toasts pushed to every open page


def bump() -> None:
    """Wake event streams; call with COND held."""
    _state["version"] += 1
    COND.notify_all()


def notify(kind: str, title: str, body: str = "") -> None:
    """Show a toast on every open page."""
    with COND:
        NOTICES.append({"kind": kind, "title": title, "body": body})
        bump()


# ---- extensions ----

EXTS: list = []  # loaded extension modules, in config order
GET: dict = {}  # path -> fn(query dict) -> JSON value, or (bytes, content type)
POST: dict = {}  # path -> fn(body dict) -> result dict (toast, reload, ...)
STATIC = {f"fonts/{f}": "font/ttf" for f in FONTS} | {"gridstack-all.js": "text/javascript", "gridstack.min.css": "text/css"}  # files served under /vendor/: path -> content type
STATIC_DIRS = [WS_DIR, VENDOR, ASSETS_HOME]  # searched in this order (workspace icons win)


def static_file(rel: str) -> Path | None:
    """The first existing file for a /vendor/ path."""
    return next((p for d in STATIC_DIRS if (p := d / rel).is_file()), None) if rel in STATIC else None


def short(m) -> str:
    """Short name of an extension module."""
    return m.__name__.rsplit(".", 1)[-1]


def hook(name: str) -> list:
    """The attribute `name` of every loaded extension that has it, in config order."""
    return [getattr(m, name) for m in EXTS if hasattr(m, name)]


def load() -> None:
    """Import the extensions listed in the config and collect their routes, targets and files."""
    for name in CFG.get("extensions", []):
        EXTS.append(importlib.import_module(f"dash.ext.{name}"))
    for m in EXTS:
        GET.update(getattr(m, "GET", {}))
        POST.update(getattr(m, "POST", {}))
        TARGETS.update(getattr(m, "TARGETS", {}))
        STATIC.update(getattr(m, "STATIC", {}))
        if hasattr(m, "AGENT"):
            AGENTS[m.AGENT.name] = m.AGENT
        SOURCES.update({f"{short(m)}.{k}": v for k, v in getattr(m, "SOURCES", {}).items()})
    from dash import boards  # needs SOURCES

    GET.update(boards.GET)
    POST.update(boards.POST)


# ---- self reload: exec the new code, keep the terminals ----

SELF = TOOLS / "dashboard.py"
STATE_ENV = "DASHBOARD_STATE"


def code_files() -> list[Path]:
    """Files whose change restarts the server."""
    return [SELF, *CONFIGS, *sorted((TOOLS / "dash").rglob("*.py"))]


def build() -> str:
    """Code version: newest mtime of the code files. The page reloads itself when it changes."""
    return str(max(p.stat().st_mtime for p in code_files() if p.exists()))


BUILD = build()


WEB_DIRS = [ROOT / Path(d).expanduser() for d in [conf("ui").get("dir")] if d] + [TOOLS / "web"]  # page files: [ui] dir first


def web_build() -> str:
    """Page version: newest mtime of the page files. A change there reloads open pages, not the server."""
    return str(max((p.stat().st_mtime for d in WEB_DIRS for p in d.rglob("*") if p.is_file()), default=0))


WEB = web_build()


def check_code() -> str | None:
    """Load the current code in a separate python and render the page; return the error, if any."""
    snippet = (
        "import importlib.util, sys; sys.argv = ['x', '0']; "
        f"spec = importlib.util.spec_from_file_location('d', {str(SELF)!r}); "
        "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); m.selfcheck()"
    )
    code, out = run([sys.executable, "-c", snippet], ROOT, timeout=60)
    return out[-2000:] if code else None


def selfcheck() -> None:
    """Render the page and run each extension's cheap check; raises on a broken extension."""
    from dash import page

    page.shell_html()
    for f in hook("check"):
        f()


def exec_self() -> None:
    """Save extension state (terminals) to a temp file and replace this process with a fresh copy of the code.

    exec keeps the PID, so child processes stay our children, and fds marked inheritable survive.
    The new process reads the file in restore()."""
    with COND:
        state = {"token": TOKEN, "ext": {short(m): m.save_state() for m in EXTS if hasattr(m, "save_state")}}
        fd, path = tempfile.mkstemp(prefix="dashboard-state-", suffix=".json")  # mode 600
        with os.fdopen(fd, "w") as f:
            json.dump(state, f)
        os.environ[STATE_ENV] = path
        sys.stdout.flush()
        os.execv(sys.executable, sys.orig_argv)  # same interpreter flags and args


def restore() -> None:
    """Take over the token and the extension state saved by exec_self() in the previous process."""
    global TOKEN
    path = os.environ.pop(STATE_ENV, None)
    if not path:
        return
    try:
        with open(path) as f:
            state = json.load(f)
        os.unlink(path)
        TOKEN = state["token"]  # open pages keep working
        saved = state.get("ext") or {"terminals": state}  # the one-file dashboard saved terminals at the top level
        for m in EXTS:
            if short(m) in saved and hasattr(m, "restore_state"):
                m.restore_state(saved[short(m)])
    except (OSError, ValueError, KeyError) as e:
        print(f"could not restore state: {e}")


def reload_server() -> dict:
    """Restart on the current code if it loads; terminals survive."""
    err = check_code()
    if err:
        return toast("err", "Not restarted: the code does not load", err)
    threading.Timer(0.3, exec_self).start()  # let this response go out first
    return toast("info", "Restarting dashboard…", "Terminals are kept. The page reloads when it is back.")


def version() -> str:
    """The code's git commit and date, e.g. "9014dfc 2026-12-08"; empty outside a git clone."""
    code, out = run(["git", "log", "-1", "--format=%h %cs"], TOOLS, timeout=5)
    return out.strip() if code == 0 else ""


def update() -> dict:
    """Pull the code (fast-forward only); watch_self() then restarts on it."""
    old = version()
    code, out = run(["git", "pull", "--ff-only", "--quiet"], TOOLS, timeout=60)
    if code:
        return toast("err", "Update failed", out[-1000:])
    new = version()
    return toast("info", "Up to date", new) if new == old else toast("info", "Updated", f"{old} → {new}. The page reloads when it is back.")


def watch_self() -> None:
    """Restart when a code file changes and stays unchanged for 2 s (e.g. after Claude edits it); reload pages on a web/ change."""
    global WEB
    last = build()
    while True:
        time.sleep(2)
        if (w := web_build()) != WEB:
            with COND:
                WEB = w
                bump()
        m = build()
        if m == last:
            continue
        time.sleep(2)
        if build() != m:
            continue  # still being edited
        last = m
        err = check_code()
        if err:
            notify("err", "Dashboard code changed but does not load: not restarted", err)
            continue
        notify("info", "Dashboard code changed: restarting", "Terminals are kept.")
        time.sleep(0.5)
        exec_self()


# ---- HTTP ----


class Handler(BaseHTTPRequestHandler):
    def send(self, code: int, body: bytes, ctype: str) -> None:
        """Send a complete response."""
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        """Page, panel, extension GET routes, static files and the event stream."""
        from dash import page

        if not local_host(self.headers.get("Host")):
            self.send_error(403)
            return
        path, _, qs = self.path.partition("?")
        q = urllib.parse.parse_qs(qs)
        if path == "/":  # behind the hub at /<slug>/: the hub names the prefix
            base = self.headers.get("X-Forwarded-Prefix") or ""
            base = base if re.fullmatch(r"/[a-z0-9-]+", base) else ""
            self.send(200, page.shell_html(base).encode(), "text/html; charset=utf-8")
        elif path in GET or path in hub.GET:
            r = {**hub.GET, **GET}[path](q)  # JSON, or (bytes, content type) for a raw file
            self.send(200, *r) if isinstance(r, tuple) else self.send(200, json.dumps(r).encode(), "application/json")
        elif path == "/whoami":  # the hub and other workspaces check which folder this port serves
            self.send(200, json.dumps({"root": str(ROOT), "pid": os.getpid()}).encode(), "application/json")
        elif path == "/events" and secrets.compare_digest(q.get("token", [""])[0], TOKEN):
            self.events()
        elif path.startswith("/vendor/") and (f := static_file(path[8:])):
            self.send(200, f.read_bytes(), STATIC[path[8:]])
        else:
            self.send_error(404)

    def events(self) -> None:
        """Server-sent events from the extensions (terminal output, editors) and notices, until the browser disconnects."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        client: dict = {}  # per-connection state the extensions keep (what this page already has)
        seen = -1
        with COND:
            note = len(NOTICES)  # only notices from now on
            web = WEB
        try:
            self.wfile.write(f"event: hello\ndata: {json.dumps({'build': BUILD, 'web': web})}\n\n".encode())
            while True:
                with COND:
                    COND.wait_for(lambda s=seen: _state["version"] != s, timeout=15)
                    seen = _state["version"]
                    msgs = [x for f in hook("sse") for x in f(client)] + [("notice", n) for n in NOTICES[note:]]
                    note = len(NOTICES)
                    if WEB != web:  # web/ changed: the page reloads
                        web = WEB
                        msgs.append(("hello", {"build": BUILD, "web": web}))
                out = "".join(f"event: {ev}\ndata: {json.dumps(d)}\n\n" for ev, d in msgs) or ": ping\n\n"
                self.wfile.write(out.encode())
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            return

    def do_POST(self) -> None:
        """JSON actions; each needs the page token."""
        if not local_host(self.headers.get("Host")):
            self.send_error(403)
            return
        if not secrets.compare_digest(self.headers.get("X-Token", ""), TOKEN):
            self.send_error(403, "stale page, reload it")
            return
        size = int(self.headers.get("Content-Length") or 0)
        try:
            q = json.loads(self.rfile.read(size) or b"{}")
            routes = {**hub.POST, **POST, "/reload": lambda q: reload_server(), "/update": lambda q: update()}
            if self.path not in routes:
                self.send_error(404)
                return
            res = routes[self.path](q)
        except (ValueError, KeyError, TypeError, OSError) as e:
            res = toast("err", "request failed", str(e))
        self.send(200, json.dumps(res).encode(), "application/json")

    def log_message(self, *args) -> None:
        pass


def shutdown(*_) -> None:
    """SIGTERM (Stop in the dashboard picker): run each extension's shutdown (end tabs, editors), then exit."""
    for f in hook("shutdown"):
        try:
            f()
        except Exception as e:  # noqa: BLE001 (one failing extension must not keep the rest running)
            print(f"shutdown failed: {e!r}", flush=True)
    raise SystemExit(0)


def main() -> None:
    """Restore state, start the extensions' background work and serve."""
    restore()
    signal.signal(signal.SIGTERM, shutdown)
    print(f"{NAME}: http://127.0.0.1:{PORT}  ({time.strftime('%H:%M:%S')})", flush=True)
    hub.register(str(ROOT), PORT)
    for f in hook("start"):
        f()
    for loops in hook("THREADS"):
        for fn in loops:
            threading.Thread(target=fn, daemon=True).start()
    threading.Thread(target=watch_self, daemon=True).start()
    try:
        Server(("127.0.0.1", PORT), Handler).serve_forever()
    except KeyboardInterrupt:  # tmux tabs keep running; the next start attaches to them again
        print("\nstopped; tabs keep running in tmux and come back on the next start", flush=True)


class Server(ThreadingHTTPServer):
    def handle_error(self, request, client_address) -> None:
        """One line per failed request; a page that went away (closed tab, reload) is not an error."""
        e = sys.exc_info()[1]
        if not isinstance(e, ConnectionError):
            print(f"request failed: {e!r}", flush=True)
