"""AI agent: a Settings section that picks the agent for all AI actions and shows each agent's state (Claude: the
logged-in account). Each agent has a command line for its new tabs, with env vars before it, e.g.
`PI_OFFLINE=1 pi --thinking high`; models and providers are set in each agent's own settings."""

import json
import os
import re
import shlex
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dash.core import (
    AGENTS,
    STATE_DIR,
    Source,
    agent,
    cached,
    run,
    set_setting,
    setting,
    toast,
)
from dash.ext import terminals

# Agent commands are per machine, like the agents' own settings (state.json is per workspace).
SETTINGS_FILE = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "dashboard" / "ai.json"
ENV = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")  # a leading NAME=value of a command line
MCP_FILE = STATE_DIR / "mcp.json"  # the agents' last MCP lists (mcp_last)
MCP_TTL = 300  # seconds before the MCP view checks the lists again
_mcp = {"busy": False}  # a check runs
_mcp_lock = threading.Lock()


def installed(cmd: str) -> bool:
    """True if the program is on PATH (or its path is executable)."""
    return bool(cmd.strip() and shutil.which(os.path.expanduser(cmd.strip())))


def saved() -> dict:
    """The settings file: {commands: {agent: command line}}."""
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


def commands() -> dict:
    """The saved command line of each agent: {name: "ENV=1 prog --flag"}."""
    c = saved().get("commands")
    return c if isinstance(c, dict) else {}


def split(line: str) -> tuple[list[str], list[str]]:
    """A command line as (["NAME=value", ...], [program, args...]); raises ValueError on bad quotes."""
    a = shlex.split(line)
    n = next((i for i, x in enumerate(a) if not ENV.match(x)), len(a))
    return a[:n], a[n:]


def status(q: dict) -> dict:
    """The agent, every agent's state and command line (the Claude account), for the AI section."""
    ag, cs = agent(), commands()
    d = {"agent": ag and ag.name,
         "agents": [{"name": a.name, "label": a.label, "installed": bool(shutil.which(a.name)), "icon": a.icon, "color": a.color,
                     "account": a.name == "claude", "tools": bool(a.tools), "cmd": str(cs.get(a.name, ""))} for a in AGENTS.values()],
         "mcp_off": setting("mcp_off", [])}
    if "claude" in AGENTS:
        d["account"] = claude_account("fresh" in q)
    return d


def save_cmd(q: dict) -> dict:
    """Save an agent's command line for its new tabs; empty goes back to the plain program."""
    name, line = str(q.get("agent", "")), str(q.get("cmd", "")).strip()
    if name not in AGENTS:
        return toast("err", f"Unknown agent {name}")
    if "\n" in line or len(line) > 2000:
        return toast("err", "Command not saved", "one line, up to 2000 characters")
    try:
        _, argv = split(line)
    except ValueError as e:
        return toast("err", "Bad command", str(e))
    if line and not argv:
        return toast("err", "Command not saved", "add the program after the env vars")
    write(commands={k: v for k, v in (commands() | {name: line}).items() if v})
    return toast("ok", f"{AGENTS[name].label} command saved", "New tabs get it; open tabs keep what they have.")


def mcp_set(name: str, on: bool) -> dict:
    """Give new tabs of an agent the dashboard's MCP server (the default), or not."""
    if name not in AGENTS or not AGENTS[name].tools:
        return toast("err", f"{name} cannot get the dashboard tools")
    off = [n for n in setting("mcp_off", []) if n != name] + ([] if on else [name])
    set_setting("mcp_off", off)
    return toast("info", f"Dashboard tools {'on' if on else 'off'} for {AGENTS[name].label}", "New tabs get it; open tabs keep what they have.")


def agent_cmd(name: str, cmd: list[str]) -> list[str]:
    """Run a new agent tab with its saved command line: env vars, then the program and its flags before the dashboard's."""
    line = commands().get(name)
    if not line:
        return cmd
    try:
        env, argv = split(line)
    except ValueError:
        return cmd
    if not argv:
        return cmd
    out = [os.path.expanduser(argv[0]), *argv[1:], *cmd[1:]]
    return ["/usr/bin/env", *env, *out] if env else out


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
POST = {"/ai/agent": lambda q: terminals.use_agent(str(q.get("agent", ""))), "/ai/cmd": save_cmd,
        "/ai/mcp": lambda q: mcp_set(str(q.get("agent", "")), bool(q.get("on")))}
