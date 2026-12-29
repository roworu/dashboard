"""Dashboard core: config, projects, shared helpers, extension loading, HTTP server and self-reload.

Usage: dashboard.py [folder] [port]: one server for every project (dash/projects.py); a folder given is opened as one.
Config, later wins: defaults.toml (here), ~/.config/dashboard/config.toml; every project shares it.
~/.config/dashboard/icons/ holds link favicons; ~/.local/state/dashboard/state.json the choices made in the page.
Extensions are modules in dash/ext/, listed in `extensions`; dash/ext/__init__.py says what one can define."""

import html
import importlib
import json
import os
import re
import secrets
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import tomllib

TOOLS = Path(__file__).resolve().parent.parent  # the folder with dashboard.py, defaults.toml, vendor/
VENDOR = TOOLS / "vendor"
_args = sys.argv[1:]
PORT = int(next((a for a in _args if a.isdigit()), os.environ.get("DASHBOARD_PORT") or 8765))
FOLDER = next((a for a in _args if not a.isdigit()), "")  # a folder to open as a project at start
CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "dashboard"  # config.toml, projects.json, icons/
STATE_DIR = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "dashboard"  # state.json, logs
CONFIGS = [TOOLS / "defaults.toml", CONFIG_DIR / "config.toml"]  # later wins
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
LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]"}


# ---- projects: the open ones, slug -> folder. Paths of tasks and pages are "<slug>/<path in the project>". ----
# The MCP server of an agent tab sees one project with slug "": its paths are plain paths in that project (single()).
PROJECTS: dict[str, Path] = {}


def slug_of(folder: Path) -> str:
    """The folder name as a slug: lower case, dashes (tmux socket, store folder, container labels)."""
    return re.sub(r"[^a-z0-9]+", "-", folder.name.lower()).strip("-") or "root"


def single(folder: str | Path) -> None:
    """Serve one project with plain paths (the MCP server, tests)."""
    PROJECTS.clear()
    HOMES.clear()
    PROJECTS[""] = Path(folder).expanduser().resolve()


def ident(slug: str) -> str:
    """A project's name for tmux sockets, labels and the store: its slug, or the folder slug in single mode."""
    return slug or slug_of(PROJECTS[""])


def join(slug: str, rest: str) -> str:
    """A project path: "<slug>/<rest>", or rest alone in single mode."""
    return f"{slug}/{rest}" if slug else rest


def split(rel: str) -> tuple[str, str]:
    """(slug, path in the project) of a project path; ValueError for an unknown project."""
    if "" in PROJECTS:
        return "", rel
    slug, _, rest = rel.partition("/")
    if slug not in PROJECTS:
        raise ValueError(f"unknown project: {slug}")
    return slug, rest


# ---- each project's data (tasks, pages, agent rules) lives in its folder in the store, never in the project ----
STORE = CFG.get("work", {}).get("store", "")  # [work] store; "" = CONFIG_DIR/store
SAVED = STATE_DIR / "store.json"  # the store folder saved in Settings, machine-wide; over [work] store
HOST = socket.gethostname()
HOMES: dict[str, Path] = {}  # slug -> its folder in the store (home())


def saved_store() -> str:
    """The store folder saved in Settings, "" if none."""
    try:
        return str(json.loads(SAVED.read_text())["store"])
    except (OSError, ValueError, KeyError, TypeError):
        return ""


def store() -> str:
    """The store folder: the one saved in Settings, else [work] store, else ~/.config/dashboard/store."""
    return saved_store() or STORE or str(CONFIG_DIR / "store")


def store_home(root: Path) -> Path:
    """A project's folder in the store: <store>/<folder name>, -2, -3... if another project on this machine has it.

    The .workspace mark lists "<host> <path>" per machine, so the same project on another machine (the store synced
    between them) shares the folder."""
    base = Path(store()).expanduser()
    me = f"{HOST} {root}"
    slug = slug_of(root)
    n = 1
    while True:
        home = base / (slug if n == 1 else f"{slug}-{n}")
        mark = home / ".workspace"
        old = mark.read_text() if mark.exists() else ""
        lines = [l for l in old.splitlines() if l.strip()]
        if me in lines or all(l.split(" ", 1)[0] != HOST for l in lines):
            text = "\n".join(lines if me in lines else [*lines, me]) + "\n"
            if text != old:  # the store may be synced: write only on a change
                home.mkdir(parents=True, exist_ok=True)
                mark.write_text(text)
            return home
        n += 1


def home(slug: str) -> Path:
    """A project's data folder: its tasks, pages and agent rules (found once, then kept)."""
    if slug not in HOMES:
        HOMES[slug] = store_home(PROJECTS[slug])
    return HOMES[slug]


PROMPTS_DIR = TOOLS / "prompts"  # defaults: agent rules (AGENTS.md) and the first messages of agent tabs (<kind>.md)


def prompt_file(name: str) -> Path:
    """A prompt's file in the store, <store>/prompts/<name>: the default from prompts/ is copied there when missing, and
    again when the default changed and the copy was not edited (.defaults.json: the text each copy started from)."""
    own = Path(store()).expanduser() / "prompts" / name
    marks = own.parent / ".defaults.json"
    try:
        default = (PROMPTS_DIR / name).read_text()
        seen = json.loads(marks.read_text()) if marks.is_file() else {}
        if not own.is_file() or (own.read_text() == seen.get(name) and default != seen.get(name)):
            own.parent.mkdir(parents=True, exist_ok=True)
            own.write_text(default)
        if seen.get(name) != default and own.read_text() == default:
            marks.write_text(json.dumps(seen | {name: default}, indent=2) + "\n")
    except (OSError, ValueError):
        return own if own.is_file() else PROMPTS_DIR / name
    return own


def prompt(name: str, /, **values: str) -> str:
    """A prompt's text with its $values filled in (unknown ones stay as they are)."""
    from string import Template

    return Template(prompt_file(name).read_text()).safe_substitute(values).strip()


def path(rel: str) -> Path:
    """The file of a project path: "<slug>/<path in its store folder>"."""
    slug, rest = split(rel)
    return home(slug) / rest if rest else home(slug)


def rel(p: Path) -> str:
    """The project path of a file in a project's store folder (as given, or resolved)."""
    for slug in sorted(PROJECTS, key=lambda s: -len(str(home(s)))):
        for root in dict.fromkeys((home(slug), home(slug).resolve())):
            try:
                return join(slug, p.relative_to(root).as_posix()) if p != root else slug
            except ValueError:
                continue
    raise ValueError(f"not in a project: {p}")


def project_of(p: Path | str | None) -> str | None:
    """The slug of the open project a folder is in (the deepest), None if none."""
    if not p:
        return None
    p = Path(p).resolve()
    hits = [(len(str(r)), s) for s, r in list(PROJECTS.items()) if p == r.resolve() or r.resolve() in p.parents]
    return max(hits)[1] if hits else None


def notes_file(slug: str) -> Path:
    """A project's notes for its agent tabs (optional), added below the main prompt: agent-notes.md in its store folder."""
    return home(slug) / "agent-notes.md"


def rules(slug: str) -> Path:
    """The system prompt file of a project's agent tabs: a copy made at each tab start (work.agent_rules), outside the project."""
    return STATE_DIR / "agent-prompts" / f"{ident(slug)}.md"


def mcp_server(slug: str) -> dict:
    """The dashboard's own MCP server (tasks and notes of one project, dash/mcp.py) as an mcp.json entry."""
    return {"command": sys.executable, "args": [str(TOOLS / "dashboard.py"), "--mcp", str(PROJECTS[slug])]}


def conf(module: str) -> dict:
    """Config table of an extension module (by its __name__ or short name)."""
    return CFG.get(module.rsplit(".", 1)[-1], {})


def enabled(name: str) -> bool:
    """True if the extension is listed in the config."""
    return name in CFG.get("extensions", [])


def local_host(h: str | None) -> bool:
    """True if the Host header names this machine; any port, so an ssh -L tunnel works. Blocks DNS rebinding."""
    return re.sub(r":\d+$", "", h or "") in LOCAL_HOSTS
CACHE_TTL = 120  # seconds; gh and `claude mcp list` are slow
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
def run(cmd: list[str], cwd: Path | None = None, timeout: int = 60, env: dict[str, str] | None = None) -> tuple[int, str]:
    """Run a command without a tty, return (exit code, stdout+stderr); env adds variables."""
    try:
        p = subprocess.run(
            cmd,
            cwd=cwd,
            env=GIT_ENV | (env or {}),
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


def cached(key: str, fn, fresh: bool, ttl: float = CACHE_TTL):
    """Return fn() result, reusing it for ttl seconds."""
    hit = _cache.get(key)
    if hit and not fresh and time.time() - hit[0] < ttl:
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


def clean(text: str) -> str:
    """Drop lines that look like secrets."""
    return "\n".join(l for l in text.splitlines() if not is_secret(l))


def inline(text: str) -> str:
    """Escape text, turn markdown links and URLs into anchors."""
    out, pos = [], 0
    for m in LINK.finditer(text):
        out.append(esc(text[pos : m.start()]))
        safe = re.match(r"(https?:|mailto:|/|#)", m[2], re.IGNORECASE)  # no javascript: or data: links from PR or page text
        out.append(f'<a href="{esc(m[2])}" target=_blank>{esc(m[1])}</a>' if safe else esc(m[0]))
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
                f"<li class='chk{' checked' if on else ''}'><label><input type=checkbox data-md-line={i}"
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


def root_target(name: str) -> Target:
    """A project's folder (name = its slug)."""
    if name not in PROJECTS:
        raise ValueError(f"unknown project: {name}")
    return Target(PROJECTS[name], PROJECTS[name].name)


TARGETS = {"root": root_target}  # kind -> fn(name) -> Target; raise ValueError if unknown


def target(kind: str, name: str) -> Target:
    """Resolve a kind and name to a Target; ValueError if unknown."""
    if kind not in TARGETS:
        raise ValueError(f"unknown kind: {kind}")
    return TARGETS[kind](name)


# ---- coding agents (Claude Code, Codex, ACP agents): extensions with AGENT = Agent(...) or AGENT_LIST = [Agent(...)] ----


@dataclass
class Agent:
    name: str  # its id, e.g. "claude"
    label: str  # shown on buttons, e.g. "Claude"
    make: Callable | None = None  # (agents.Ctx, agents.Link) -> agents.Adapter: runs a chat's turns (dash/agents/)
    program: tuple[str, ...] = ()  # the programs it is, looked for on PATH and where installers put programs
    icon: str = ""  # svg path for its tabs and buttons
    color: str = ""  # its icon color
    modes: tuple[str, ...] = ()  # the permission modes its chats offer (what it asks before a tool)
    how: str = ""  # how it is signed in, for Settings ("Claude plan")
    login: str = ""  # what signs it in, run in a shell tab ("claude auth login")
    recommended: bool = False  # offered even where it is not installed (Claude Code, Codex)
    mcp: Callable[[], list[dict] | str] | None = None  # its MCP servers [{name, st, detail, where}], or an error text (ai.py)
    models: Callable | None = None  # (agents.Ctx) -> [agents.model_entry(...)]: what the account offers; raises RpcError if it cannot say


AGENTS: dict[str, Agent] = {}  # from the loaded extensions, in config order


# ---- data sources: the data of a page view, at /data?src=<extension>.<key> ----


@dataclass
class Source:
    fn: Callable[[dict], dict]  # options -> data for the view; options["fresh"]: skip caches
    every: int = 15  # seconds the data is cached


SOURCES: dict[str, Source] = {}  # "<extension>.<key>" -> Source
_data_cache: dict[str, tuple[float, dict]] = {}


def source_data(src: str, fresh: bool = False) -> dict:
    """Data of a source, cached for its `every` seconds."""
    s = SOURCES.get(src)
    if not s:
        return {"error": f"unknown source {src}"}
    hit = _data_cache.get(src)
    if hit and not fresh and time.time() - hit[0] < max(1, s.every - 1):
        return hit[1]
    try:
        d = s.fn({"fresh": fresh})
    except Exception as e:  # noqa: BLE001 (one broken source must not break the page)
        d = {"error": repr(e)}
    _data_cache[src] = (time.time(), d)
    return d


def forget(src: str) -> None:
    """Drop the cached data of a source, so the next panel load runs it (after an action that changed it)."""
    _data_cache.pop(src, None)


def agent() -> Agent | None:
    """The agent every AI action uses: picked in the page, else config `agent`, else the first one; None without agents."""
    if not AGENTS:
        return None
    return AGENTS.get(setting("agent", "")) or AGENTS.get(CFG.get("agent", "")) or next(iter(AGENTS.values()))


# ---- settings changed in the page; kept in a file that is not code, so a change does not restart the server ----
STATE_FILE = STATE_DIR / "state.json"
_setting_lock = threading.Lock()  # requests run on many threads: a read-modify-write must not lose another's change


def setting(key: str, default=None):
    """A saved page setting."""
    try:
        return json.loads(STATE_FILE.read_text()).get(key, default)
    except (OSError, ValueError):
        return default


def set_setting(key: str, value) -> None:
    """Save a page setting."""
    with _setting_lock:
        try:
            d = json.loads(STATE_FILE.read_text())
        except (OSError, ValueError):
            d = {}
        d[key] = value
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = STATE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, indent=2) + "\n")
        tmp.replace(STATE_FILE)  # setting() never reads a half-written file


# ---- events to the page: one condition wakes every open event stream ----

COND = threading.Condition()
_state = {"version": 0, "notes": 0}  # notes: notices sent so far
NOTICES: deque[tuple[int, dict]] = deque(maxlen=100)  # the newest toasts pushed to every open page, with their number


def bump() -> None:
    """Wake event streams; call with COND held."""
    _state["version"] += 1
    COND.notify_all()


def notify(kind: str, title: str, body: str = "") -> None:
    """Show a toast on every open page."""
    with COND:
        _state["notes"] += 1
        NOTICES.append((_state["notes"], {"kind": kind, "title": title, "body": body}))
        bump()


# ---- extensions ----

EXTS: list = []  # loaded extension modules, in config order
GET: dict = {}  # path -> fn(query dict) -> JSON value, or (bytes, content type)
POST: dict = {}  # path -> fn(body dict) -> result dict (toast, reload, ...)
STATIC = {f"fonts/{f}": "font/ttf" for f in FONTS}  # files served under /vendor/: path -> content type
STATIC_DIRS = [CONFIG_DIR, VENDOR, ASSETS_HOME]  # searched in this order (your icons win)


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
    from dash import projects  # noqa: F401 (its routes)

    for name in CFG.get("extensions", []):
        EXTS.append(importlib.import_module(f"dash.ext.{name}"))
    for m in EXTS:
        GET.update(getattr(m, "GET", {}))
        POST.update(getattr(m, "POST", {}))
        TARGETS.update(getattr(m, "TARGETS", {}))
        STATIC.update(getattr(m, "STATIC", {}))
        if hasattr(m, "AGENT"):
            AGENTS[m.AGENT.name] = m.AGENT
        for ag in getattr(m, "AGENT_LIST", []):
            AGENTS[ag.name] = ag
        SOURCES.update({f"{short(m)}.{k}": v for k, v in getattr(m, "SOURCES", {}).items()})
    GET["/data"] = lambda q: source_data(q.get("src", [""])[0], "fresh" in q)


# ---- self reload: exec the new code, keep the terminals ----

SELF = TOOLS / "dashboard.py"
TOKEN_ENV = "DASHBOARD_TOKEN"  # the token over a self-reload, so open pages keep working
SERVER_FILE = STATE_DIR / "server.json"  # port and token of the running server, for the MCP server's tab_new (mode 600)


def code_files() -> list[Path]:
    """Files whose change restarts the server."""
    return [SELF, *CONFIGS, *sorted((TOOLS / "dash").rglob("*.py"))]


def build() -> str:
    """Code version: newest mtime of the code files. The page reloads itself when it changes."""
    return str(max(p.stat().st_mtime for p in code_files() if p.exists()))


BUILD = build()


WEB_DIRS = [Path(d).expanduser() for d in [conf("ui").get("dir")] if d] + [TOOLS / "web"]  # page files: [ui] dir first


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
    code, out = run([sys.executable, "-c", snippet], TOOLS, timeout=60)
    return out[-2000:] if code else None


def selfcheck() -> None:
    """Render the page and run each extension's cheap check; raises on a broken extension."""
    from dash import page

    page.shell_html()
    for f in hook("check"):
        f()


def exec_self() -> None:
    """Stop what the extensions run for this process (terminals: tmux attach clients) and replace it with a fresh copy
    of the code; the tabs live on in tmux. The new process takes over the token in restore()."""
    with COND:
        for f in hook("stop"):
            f()
        os.environ[TOKEN_ENV] = TOKEN
        sys.stdout.flush()
        os.execv(sys.executable, sys.orig_argv)  # same interpreter flags and args


def restore() -> None:
    """Take over the token of the process before a self-reload."""
    global TOKEN
    TOKEN = os.environ.pop(TOKEN_ENV, "") or TOKEN


def reload_server() -> dict:
    """Restart on the current code if it loads; terminals survive."""
    err = check_code()
    if err:
        return toast("err", "Not restarted: the code does not load", err)
    threading.Timer(0.3, exec_self).start()  # let this response go out first
    return toast("info", "Restarting dashboard…", "Terminals are kept. The page reloads when it is back.")


def version() -> str:
    """The code's git commit and its date and time, e.g. "9014dfc 2026-12-08 14:32"; empty outside a git clone."""
    code, out = run(["git", "log", "-1", "--format=%h %cd", "--date=format:%Y-%m-%d %H:%M"], TOOLS, timeout=5)
    return out.strip() if code == 0 else ""


GIT_LOCK = threading.Lock()  # one git at a time on the dashboard's own code: two fetches at once fight over its refs and lock files
GIT_WHY = [  # what git says -> what it means here and what to do; the first line that fits
    ("would be overwritten", "Local changes in the dashboard code are in the way. Commit, stash or discard them there."),
    ("not possible to fast-forward", "The dashboard code has commits the remote lacks, so it cannot fast-forward. Rebase or reset it there."),
    ("no upstream", "The dashboard code's branch follows no remote branch. Fix: git branch --set-upstream-to=origin/main"),
    ("does not point to a branch", "The dashboard code is on a detached HEAD. Check out its branch there."),
    (".lock", "Another git is working in the dashboard code (or died and left a lock). Try again in a moment."),
    ("dubious ownership", "Git does not trust the dashboard code's folder (safe.directory)."),
    ("could not read username", "GitHub wants a login. Sign in once (gh auth login), then try again."),
    ("authentication failed", "GitHub refused the login. Sign in again (gh auth login)."),
    ("resolve host", "GitHub cannot be reached. Check the network."),
    ("unable to access", "GitHub cannot be reached. Check the network."),
    ("timed out", "GitHub did not answer in time. Try again."),
]


def git_why(out: str) -> str:
    """A failed git's output in plain words, the end of the output under it."""
    low = out.lower()
    why = next((w for k, w in GIT_WHY if k in low), "")
    return f"{why}\n\n{out.strip()[-400:]}".strip() if why else out.strip()[-600:] or "git failed"


def fetch_code() -> str:
    """Fetch the one branch the code follows (not every branch and tag of the remote), giving up on a stalled link; "" if done, else why not."""
    code, out = run(["git", "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"], TOOLS, timeout=5)
    if code:
        return git_why(out)
    remote, _, branch = out.partition("/")
    quiet = ["-c", "gc.auto=0", "-c", "maintenance.auto=false", "-c", "http.lowSpeedLimit=1000", "-c", "http.lowSpeedTime=15"]  # no gc or stall inside a click
    code, out = run(["git", *quiet, "fetch", "--quiet", "--no-tags", "--no-recurse-submodules", remote, f"+refs/heads/{branch}:refs/remotes/{remote}/{branch}"], TOOLS, timeout=30)
    return git_why(out) if code else ""


def update_check() -> dict:
    """Fetch the code's remote: the commits it has that this code lacks (newest first, "<hash> <date time> <subject>")."""
    if not GIT_LOCK.acquire(blocking=False):
        return {"error": "An update is running."}
    try:
        if why := fetch_code():
            return {"error": why}
        code, out = run(["git", "log", "--format=%h %cd %s", "--date=format:%Y-%m-%d %H:%M", "HEAD..@{u}"], TOOLS, timeout=5)
        return {"error": git_why(out)} if code else {"new": out.splitlines()}
    finally:
        GIT_LOCK.release()


def update() -> dict:
    """Pull the code (fast-forward only). "restart" says the Python code changed: the page then restarts the server (watch_self would too, later)."""
    if not GIT_LOCK.acquire(blocking=False):
        return toast("err", "Update failed", "Another update is running.")
    try:
        old, built = version(), build()
        # Merge @{u}, not FETCH_HEAD as `git pull` does: a fetch running at once adds its lines there ("Cannot fast-forward to multiple branches").
        why = fetch_code()
        if not why:
            code, out = run(["git", "merge", "--ff-only", "--quiet", "@{u}"], TOOLS, timeout=60)
            why = git_why(out) if code else ""
        if why:
            return toast("err", "Update failed", why)
        new = version()
        if new == old:
            return toast("info", "Up to date", new)
        return toast("info", "Updated", f"{old} → {new}. The page reloads when it is back.", restart=build() != built)
    finally:
        GIT_LOCK.release()


def watch_self() -> None:
    """Restart when a code file changes and stays unchanged for [timing] watch_every (e.g. after Claude edits it); reload pages on a web/ change."""
    global WEB
    last, every = build(), conf("timing").get("watch_every", 2)
    while True:
        time.sleep(every)
        if (w := web_build()) != WEB:
            with COND:
                WEB = w
                bump()
        m = build()
        if m == last:
            continue
        time.sleep(every)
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
        if path == "/":
            self.send(200, page.shell_html().encode(), "text/html; charset=utf-8")
        elif path in GET:
            r = GET[path](q)  # JSON, or (bytes, content type) for a raw file
            self.send(200, *r) if isinstance(r, tuple) else self.send(200, json.dumps(r).encode(), "application/json")
        elif path == "/events" and secrets.compare_digest(q.get("token", [""])[0], TOKEN):
            self.events()
        elif path.startswith("/vendor/") and (f := static_file(path[8:])):
            self.send(200, f.read_bytes(), STATIC[path[8:]])
        else:
            self.send_error(404)

    def events(self) -> None:
        """Server-sent events from the projects, the extensions (terminal output, editors) and notices, until the browser disconnects."""
        from dash import projects

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        client: dict = {}  # per-connection state the extensions keep (what this page already has)
        seen = -1
        with COND:
            note = _state["notes"]  # only notices from now on
            web = WEB
        try:
            self.wfile.write(f"event: hello\ndata: {json.dumps({'build': BUILD, 'web': web})}\n\n".encode())
            while True:
                with COND:
                    COND.wait_for(lambda s=seen: _state["version"] != s, timeout=15)
                    seen = _state["version"]
                    msgs = projects.sse(client) + [x for f in hook("sse") for x in f(client)] + [("notice", n) for i, n in NOTICES if i > note]
                    note = _state["notes"]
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
            routes = {**POST, "/reload": lambda q: reload_server(), "/update": lambda q: update(), "/update/check": lambda q: update_check()}
            if self.path not in routes:
                self.send_error(404)
                return
            res = routes[self.path](q)
        except (ValueError, KeyError, TypeError, OSError) as e:
            res = toast("err", "request failed", str(e))
        self.send(200, json.dumps(res).encode(), "application/json")

    def log_message(self, *args) -> None:
        pass


def main() -> None:
    """Take over the token, open the projects, start the extensions' background work and serve. SIGTERM, like Ctrl+C,
    keeps the tabs: closing a project in the page ends them."""
    from dash import projects

    restore()
    SERVER_FILE.parent.mkdir(parents=True, exist_ok=True)
    SERVER_FILE.unlink(missing_ok=True)
    with os.fdopen(os.open(SERVER_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        json.dump({"port": PORT, "token": TOKEN}, f)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    print(f"dashboard: http://127.0.0.1:{PORT}  ({time.strftime('%H:%M:%S')})", flush=True)
    projects.start(FOLDER)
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
