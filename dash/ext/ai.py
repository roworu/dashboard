"""AI agent: a Settings section that picks the agent for all AI actions and shows each agent's state.
Claude: the logged-in account. Other agents use a local OpenAI-compatible model server at http://127.0.0.1:<port>/v1,
always as model `local-model`. The server is a command and its arguments (presets per os in `[ai]`): the section edits,
starts and stops it, with its output in a terminal inside the section; a change restarts it. Agent tabs started here get
the server as their provider, with the context from the arguments (pi: templates/pi-dashboard.ts). Needs `terminals`."""

import json
import os
import re
import shlex
import shutil
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dash.core import (
    AGENTS,
    PROJECTS,
    STATE_DIR,
    TOOLS,
    Source,
    agent,
    cached,
    conf,
    run,
    set_setting,
    setting,
    toast,
)
from dash.ext import terminals

CONF = conf(__name__)
OS = "macos" if sys.platform == "darwin" else "linux"
PORT = int(CONF.get("port", 9932))
MODEL_ID = "local-model"  # the id agents ask for; the arguments must serve the model under it
MODELS: list[dict] = CONF.get(OS, [])  # presets: {cmd, args}
CTX = re.compile(r"(?:^|\s)(?:-c|--ctx-size|--max-model-len)[\s=](\d+)")  # the context, passed on to the agents
# The server is one per machine, so its settings are too (state.json is per workspace).
SETTINGS_FILE = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "dashboard" / "ai.json"
TAG = "ai:server"
ACCOUNT_AGENTS = ("claude",)  # agents with their own cloud account; the rest use the local server
PI_EXT = TOOLS / "templates" / "pi-dashboard.ts"
PI_LEVELS = ("minimal", "low", "medium", "high", "xhigh", "max")
MCP_FILE = STATE_DIR / "mcp.json"  # the agents' last MCP lists (mcp_last)
MCP_TTL = 300  # seconds before the MCP view checks the lists again
_mcp = {"busy": False}  # a check runs
_mcp_lock = threading.Lock()


def installed(cmd: str) -> bool:
    """True if the program is on PATH (or its path is executable)."""
    return bool(cmd.strip() and shutil.which(os.path.expanduser(cmd.strip())))


def ctx(s: dict) -> int | None:
    """The context size in the arguments (-c, --ctx-size, --max-model-len), if any."""
    m = CTX.search(s.get("args", ""))
    return int(m[1]) if m else None


def model_name(args: str) -> str:
    """Short model name from server arguments (-hf org/Name-GGUF:QUANT, -m path/file.gguf, --model x); "" if none."""
    try:
        a = shlex.split(args)
    except ValueError:
        return ""
    v = next((a[i + 1] for i, x in enumerate(a[:-1]) if x in ("-hf", "--hf-repo", "-m", "--model")), "")
    repo, _, quant = v.partition(":")
    name = re.sub(r"(?i)-gguf$|\.gguf$", "", Path(repo).name)
    return f"{name} · {quant}" if name and quant else name


def preset_label(p: dict) -> str:
    """A preset as people read it: model and context, else its command."""
    n = ctx(p)
    return " · ".join(x for x in (model_name(p.get("args", "")) or p.get("cmd", ""), n and f"{n // 1024}k context") if x)


def saved() -> dict:
    """The settings file: {cmd, args} of the server, presets (once edited) and pi options."""
    try:
        d = json.loads(SETTINGS_FILE.read_text())
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def write(**kv) -> None:
    """Change keys of the settings file; None removes one."""
    d = {k: v for k, v in (saved() | kv).items() if v is not None}
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(json.dumps(d, indent=2) + "\n")


def presets() -> list[dict]:
    """Server presets {name, cmd, args}: the saved list once edited in the page, else [ai] <os> from the config."""
    p = saved().get("presets")
    return p if isinstance(p, list) else MODELS


def settings() -> dict:
    """Saved server settings over the first preset: {cmd, args}."""
    d, base = saved(), (presets() or [{}])[0]
    return {k: str(d.get(k, base.get(k, ""))) for k in ("cmd", "args")}


def pi_options() -> dict:
    """pi options for its tabs: thinking levels the model takes ([] = pi's own), default level, extra arguments; saved over [pi]."""
    pc, d = conf("pi"), saved().get("pi") or {}
    return {"thinking": [x for x in d.get("thinking", pc.get("thinking", [])) if x in PI_LEVELS],
            "level": d.get("level", "") if d.get("level", "") in PI_LEVELS else "", "args": str(d.get("args", ""))}


def server_term() -> terminals.Term | None:
    """The newest server terminal of this dashboard, running or exited."""
    ts = [t for t in terminals.TERMS.values() if t.tag == TAG]
    return max(ts, key=lambda t: t.id) if ts else None


def probe() -> tuple[str, list[str]]:
    """("up", served model ids), ("loading", []) while the port answers without a model list, or ("down", [])."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/v1/models", timeout=1) as r:
            return "up", [m.get("id", "") for m in json.load(r).get("data", [])]
    except urllib.error.HTTPError:
        return "loading", []
    except TimeoutError:
        return "loading", []
    except (OSError, ValueError):
        return "down", []


def claude_account(fresh: bool = False) -> dict:
    """`claude auth status`: logged in, email, org, plan."""
    def get() -> dict:
        code, out = run(["claude", "auth", "status", "--json"], timeout=15)
        try:
            d = json.loads(out)
        except ValueError:
            return {"loggedIn": False, "error": out[-300:] or f"exit {code}"}
        return {k: d.get(k) for k in ("loggedIn", "email", "orgName", "subscriptionType", "authMethod", "apiProvider", "loginExpiresAt")}
    return cached("ai-claude-account", get, fresh) if shutil.which("claude") else {"loggedIn": False, "error": "claude is not installed"}


def status(q: dict) -> dict:
    """The agent, every agent's state (the Claude account, the local model server), and the server's settings, for the AI section."""
    ag = agent()
    d = {"agent": ag and ag.name,
         "agents": [{"name": a.name, "label": a.label, "installed": bool(shutil.which(a.name)), "icon": a.icon, "color": a.color,
                     "local": a.name not in ACCOUNT_AGENTS, "tools": bool(a.tools)} for a in AGENTS.values()],
         "mcp_off": setting("mcp_off", [])}
    if any(not a["local"] for a in d["agents"]):
        d["account"] = claude_account("fresh" in q)
    if all(not a["local"] for a in d["agents"]):
        return d
    t, (st, served), s = server_term(), probe(), settings()
    if st == "down" and t:
        st = "exited" if t.code is not None else "starting"
    return d | {
        "state": st, "served": served, "term": t and t.id, "elsewhere": st in ("up", "loading") and not (t and t.code is None),
        "settings": s, "presets": [p | {"label": p.get("name") or preset_label(p)} for p in presets()],
        "pi": pi_options() if "pi" in AGENTS else None, "levels": PI_LEVELS, "url": f"http://127.0.0.1:{PORT}/v1", "os": OS,
        "ok": installed(s["cmd"]), "model": model_name(s["args"]), "ctx": ctx(s), "port": PORT,
    }


def stop() -> dict:
    """Stop this dashboard's server (closes its terminal) and wait until the port is free."""
    t = server_term()
    for old in [x for x in terminals.TERMS.values() if x.tag == TAG]:
        terminals.term_close(old.id)
    if t and t.code is None:
        for _ in range(int(conf("timing").get("server_stop", 15) * 4)):
            if probe()[0] == "down":
                break
            time.sleep(0.25)
    return {}


def start_server() -> dict:
    """Start (or restart) the server with the saved settings in a terminal tagged ai:server."""
    s = settings()
    if not s["cmd"]:
        return toast("err", "No command", f"set one in Settings → AI agent, or add presets to [ai] {OS} in the dashboard config")
    if not installed(s["cmd"]):
        return toast("err", f"{s['cmd']} is not installed")
    try:
        args = [os.path.expanduser(a) for a in shlex.split(s["args"])]
    except ValueError as e:
        return toast("err", "Bad arguments", str(e))
    stop()
    if probe()[0] != "down":
        return toast("err", f"Port {PORT} is in use", "a server started outside this dashboard runs there: stop it first")
    if not PROJECTS:
        return toast("err", "Open a project first", "the server runs in a hidden tab of the first project")
    terminals.spawn("local model", Path.home(), [os.path.expanduser(s["cmd"]), *args], name="local model", tag=TAG, project=next(iter(PROJECTS)))
    return toast("info", f"Starting {s['cmd']}", f"agents ask for {MODEL_ID} on port {PORT}")


def save(q: dict) -> dict:
    """Save the command and its arguments; restart the server if this dashboard runs it."""
    s = {k: str(q.get(k, "")).strip() for k in ("cmd", "args")}
    if not s["cmd"] or any("\n" in v or len(v) > 2000 for v in s.values()):
        return toast("err", "Command is required; values are one line each")
    write(**s)
    t = server_term()
    return start_server() if t and t.code is None else toast("info", "Saved", "used on the next start")


def save_presets(q: dict) -> dict:
    """Replace the presets with the page's list: {name, cmd, args} each; a command is required."""
    ps = q.get("presets")
    if not isinstance(ps, list) or len(ps) > 50:
        return toast("err", "Presets not saved", "expected a list of up to 50")
    out = [{k: str(p.get(k, "")).strip() for k in ("name", "cmd", "args")} for p in ps if isinstance(p, dict)]
    if any(not p["cmd"] or any("\n" in v or len(v) > 2000 for v in p.values()) for p in out) or len(out) != len(ps):
        return toast("err", "Presets not saved", "each needs a command; values are one line each")
    write(presets=out)
    return toast("ok", f"Saved {len(out)} preset{'s' * (len(out) != 1)}")


def save_pi(q: dict) -> dict:
    """Save the pi options; new pi tabs get them."""
    th, level, args = q.get("thinking", []), str(q.get("level", "")), str(q.get("args", "")).strip()
    if not isinstance(th, list) or any(x not in PI_LEVELS for x in th) or level not in ("", *PI_LEVELS) or "\n" in args:
        return toast("err", "pi options not saved", "unknown thinking level, or arguments on more than one line")
    try:
        shlex.split(args)
    except ValueError as e:
        return toast("err", "Bad arguments", str(e))
    write(pi={"thinking": [x for x in PI_LEVELS if x in th], "level": level, "args": args})
    return toast("ok", "pi options saved", "New pi tabs get them.")


def use(name: str) -> dict:
    """Make `name` the agent for all AI actions; one that does not use the local server stops it."""
    res = terminals.use_agent(name)
    t = server_term()
    if name in ACCOUNT_AGENTS and t and t.code is None:
        stop()
        res["toast"]["body"] = "Local model server stopped."
    return res


def mcp_set(name: str, on: bool) -> dict:
    """Give new tabs of an agent the dashboard's MCP server (the default), or not."""
    if name not in AGENTS or not AGENTS[name].tools:
        return toast("err", f"{name} cannot get the dashboard tools")
    off = [n for n in setting("mcp_off", []) if n != name] + ([] if on else [name])
    set_setting("mcp_off", off)
    return toast("info", f"Dashboard tools {'on' if on else 'off'} for {AGENTS[name].label}", "New tabs get it; open tabs keep what they have.")


def reset() -> dict:
    """Forget the saved command and arguments (back to the first preset); presets and pi options stay."""
    write(cmd=None, args=None)
    t = server_term()
    return start_server() if t and t.code is None else toast("info", "Settings reset")


def agent_cmd(name: str, cmd: list[str]) -> list[str]:
    """Give a pi tab the server as its provider (context from the arguments, then [pi] `model`) and the pi options."""
    if name != "pi":
        return cmd
    n, po = ctx(settings()), pi_options()
    url, label = f"http://127.0.0.1:{PORT}/v1", MODEL_ID
    model = {"thinkingLevelMap": {k: k if k in po["thinking"] else None for k in PI_LEVELS}} if po["thinking"] else {}
    m = {"url": url, "id": MODEL_ID, "name": label, "ctx": n, "model": model | conf("pi").get("model", {})}
    extra = [*shlex.split(po["args"]), *(["--thinking", po["level"]] if po["level"] else [])]
    return ["/usr/bin/env", f"DASHBOARD_AI={json.dumps(m)}", cmd[0], "-e", str(PI_EXT), "--model", f"dashboard/{MODEL_ID}", *extra, *cmd[1:]]


def mcp_last() -> dict:
    """The last answer of the agents' MCP lists: {at, agents: {name: servers or error text}}, kept over restarts."""
    try:
        return json.loads(MCP_FILE.read_text())
    except (OSError, ValueError):
        return {}


def mcp_check(ags: list) -> None:
    """Ask the agents for their MCP servers, all at once (each CLI connects to every server: slow), and keep the answer."""
    try:
        with ThreadPoolExecutor(len(ags)) as ex:
            res = list(ex.map(lambda a: a.mcp(), ags))
        MCP_FILE.parent.mkdir(parents=True, exist_ok=True)
        MCP_FILE.write_text(json.dumps({"at": time.time(), "agents": {a.name: r for a, r in zip(ags, res)}}))
    finally:
        _mcp["busy"] = False


def mcp_servers(fresh: bool = False) -> dict:
    """MCP servers of each installed agent that lists them (web/ai.js draws them), and whether its tabs get the dashboard's own one.
    Answers at once with the last list; a fresh one, or one older than MCP_TTL, starts a new check in the background
    (checking: the page asks again). The dashboard server is passed per tab, so the CLIs do not list it."""
    ags = [a for a in AGENTS.values() if a.mcp and installed(a.name)]
    if not ags:
        return {"empty": "No installed agent lists MCP servers."}
    last = mcp_last()
    with _mcp_lock:
        if not _mcp["busy"] and (fresh or time.time() - last.get("at", 0) > MCP_TTL):
            _mcp["busy"] = True
            threading.Thread(target=mcp_check, args=(ags,), daemon=True).start()
    off, res = setting("mcp_off", []), last.get("agents", {})
    return {"at": last.get("at", 0), "checking": _mcp["busy"],
            "agents": [{"name": a.name, "label": a.label} | ({"dashboard": a.name not in off} if a.tools else {})
                       | ({"error": r} if isinstance(r, str) else {"servers": r} if a.name in res else {})
                       for a in ags for r in [res.get(a.name)]]}


SOURCES = {
    "mcp": Source(lambda o: mcp_servers(o["fresh"]), every=1),  # MCP servers of each agent: the last list, checked in the background
}
GET = {"/ai/status": status}
POST = {"/ai/start": lambda q: start_server(), "/ai/stop": lambda q: stop(), "/ai/settings": save, "/ai/reset": lambda q: reset(), "/ai/agent": lambda q: use(str(q.get("agent", ""))),
        "/ai/mcp": lambda q: mcp_set(str(q.get("agent", "")), bool(q.get("on"))), "/ai/presets": save_presets, "/ai/pi": save_pi}
