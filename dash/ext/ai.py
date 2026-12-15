"""AI agent: a Settings section that picks the agent for all AI actions and shows each agent's state (Claude: the
logged-in account). Each agent has a command line for its new tabs, with env vars before it, e.g.
`PI_OFFLINE=1 pi --thinking high`; models and providers are set in each agent's own settings.
The MCP view lists the agents' own MCP servers, and adds servers to dashboard tabs by flag per tab (on or off per
agent): the agents' own config is not changed."""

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
    forget,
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
MCP_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")  # pi takes only these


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
    forget("ai.mcp")  # the MCP view shows the change at once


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
    forget("ai.mcp")
    return toast("info", f"Dashboard tools {'on' if on else 'off'} for {AGENTS[name].label}", "New tabs get it; open tabs keep what they have.")


def mcp_own() -> dict:
    """MCP servers added in the MCP view for dashboard tabs: {name: mcp.json entry}."""
    m = saved().get("mcp")
    return m if isinstance(m, dict) else {}


def mcp_hidden() -> dict:
    """Added servers turned off in an agent's dashboard tabs: {agent: [server names]}."""
    h = saved().get("mcp_hidden")
    return h if isinstance(h, dict) else {}


def mcp_line(e: dict, wrap: bool = False) -> str:
    """An mcp.json entry as one command line: env vars, program, args; or its URL. wrap: a new line before each option."""
    a = [f"{k}={v}" for k, v in e.get("env", {}).items()] + [e.get("command", ""), *e.get("args", [])]
    return e.get("url") or "".join((" \\\n  " if wrap and x.startswith("-") else " ") + shlex.quote(x) for x in a)[1:]


def mcp_add(q: dict) -> dict:
    """Add an MCP server to new dashboard tabs: a command line (env vars, program, args; lines may end in \\) or an http(s) URL."""
    name, line = str(q.get("name", "")).strip(), str(q.get("cmd", "")).replace("\\\n", " ").strip()
    if not MCP_NAME.fullmatch(name) or name == "dashboard":
        return toast("err", "Bad name", "letters, digits, - and _; not dashboard")
    if len(line) > 4000:
        return toast("err", "Server not added", "up to 4000 characters")
    if re.match(r"https?://\S+$", line):
        e = {"type": "http", "url": line}
    else:
        try:
            env, argv = split(line)
        except ValueError as ex:
            return toast("err", "Bad command", str(ex))
        if not argv:
            return toast("err", "Server not added", "add the program after the env vars")
        e = {"command": argv[0], "args": argv[1:]} | ({"env": dict(x.split("=", 1) for x in env)} if env else {})
    write(mcp=mcp_own() | {name: e})
    return toast("ok", f"MCP server {name} added", "New dashboard tabs get it; open tabs keep what they have.")


def mcp_del(name: str) -> dict:
    """Remove an MCP server added in the MCP view."""
    write(mcp={k: v for k, v in mcp_own().items() if k != name} or None,
          mcp_hidden={a: v for a, ns in mcp_hidden().items() if (v := [n for n in ns if n != name])} or None)
    return toast("info", f"MCP server {name} removed", "New dashboard tabs do not get it.")


def mcp_use(name: str, server: str, on: bool) -> dict:
    """Turn an added server on or off in an agent's new dashboard tabs."""
    ag = AGENTS.get(name)
    if not ag or not ag.tools or server not in mcp_own():
        return toast("err", f"{name} cannot turn {server} off")
    h = mcp_hidden()
    ns = [n for n in h.get(name, []) if n != server] + ([] if on else [server])
    write(mcp_hidden={a: v for a, v in (h | {name: ns}).items() if v} or None)
    return toast("info", f"{server} {'on' if on else 'off'} in {ag.label} tabs", "New tabs get it; open tabs keep what they have.")


def agent_mcp(name: str) -> dict:
    """For a new tab: the servers added in the MCP view that are on for the agent."""
    off = mcp_hidden().get(name, [])
    return {k: v for k, v in mcp_own().items() if k not in off}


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
    (checking: the page asks again). The dashboard server and the own ones (mcp_own) are passed per tab, so the CLIs
    do not list them; hidden: added servers off in the agent's dashboard tabs."""
    ags = [a for a in AGENTS.values() if a.mcp and installed(a.name)]
    if not ags:
        return {"empty": "No installed agent lists MCP servers."}
    last = mcp_last()
    with _mcp_lock:
        if not _mcp["busy"] and (fresh or time.time() - last.get("at", 0) > MCP_TTL):
            _mcp["busy"] = True
            threading.Thread(target=mcp_check, args=(ags,), daemon=True).start()
    off, res, hid = setting("mcp_off", []), last.get("agents", {}), mcp_hidden()
    return {"at": last.get("at", 0), "checking": _mcp["busy"], "own": [{"name": k, "line": mcp_line(e), "text": mcp_line(e, True)}
                                                                   for k, e in mcp_own().items()],
            "agents": [{"name": a.name, "label": a.label, "hidden": hid.get(a.name, []), "tools": bool(a.tools)}
                       | ({"dashboard": a.name not in off} if a.tools else {})
                       | ({"error": r} if isinstance(r, str) else {"servers": r} if a.name in res else {})
                       for a in ags for r in [res.get(a.name)]]}


SOURCES = {
    "mcp": Source(lambda o: mcp_servers(o["fresh"]), every=1),  # MCP servers of each agent: the last list, checked in the background
}
GET = {"/ai/status": status}
POST = {"/ai/agent": lambda q: terminals.use_agent(str(q.get("agent", ""))), "/ai/cmd": save_cmd,
        "/ai/mcp": lambda q: mcp_set(str(q.get("agent", "")), bool(q.get("on"))),
        "/ai/mcp/add": mcp_add, "/ai/mcp/del": lambda q: mcp_del(str(q.get("name", ""))),
        "/ai/mcp/use": lambda q: mcp_use(str(q.get("agent", "")), str(q.get("server", "")), bool(q.get("on")))}
