"""Claude Code: the agent for terminal tabs, its MCP servers, and agent sessions running outside the dashboard."""

import contextlib
import json
import os
import re
import signal
import sys
import time
from pathlib import Path

from dash.core import AGENTS, Agent, Target, ago, cached, conf, run, toast

CONF = conf(__name__)
# Screen while busy: "● Working… (19s · ↓ 1.2k tokens)" at a line start; a numbered menu when it asks.
# Only line starts: the same words in output on the screen (diffs, logs) must not count.
AGENT = Agent(
    name="claude",
    label="Claude",
    cmd=lambda title, prompt: ["claude", *CONF.get("args", []), "-n", title] + ([prompt] if prompt else []),
    commands=("claude",),
    busy=CONF.get("busy", r"^\S \S+… \(\d"),
    ask=CONF.get("ask", r"^\s*Do you want to|^\s*❯ \d+\. "),
    rules=("--append-system-prompt-file", "{}"),
    tools=lambda s: ["--mcp-config", json.dumps({"mcpServers": s})],  # added to the user's servers, this run only
    # a deny rule per server; tool names have "_" for other characters ("claude.ai Gmail" -> mcp__claude_ai_Gmail__*)
    hide=lambda names: ["--disallowedTools", ",".join("mcp__" + re.sub(r"[^A-Za-z0-9_-]", "_", n) for n in names)],
    shells=r"/\.claude/shell-snapshots/",  # each Bash/Monitor tool command: bash -c 'source <snapshot> ...'
    subagents=CONF.get("subagents", r"^(?:  |❯ )[●◯] \S+  \S"),  # list under the prompt: "  ◯ general-purpose  Sleep test agent ..." (❯ = selected); not "  ● main"
    icon="M12 2v20M2 12h20M4.9 4.9l14.2 14.2M19.1 4.9L4.9 19.1",
    color="#d97757",
)


def mcp_servers() -> list[dict] | str:
    """MCP servers from `claude mcp list` ("name: command args - ✓ Connected"), or its output if none parse.
    id: its full name; st: ok, auth (needs a login) or bad; where: its command or address, or "claude.ai" for a connector of the account."""
    code, raw = run(["claude", "mcp", "list"], timeout=90)
    out = []
    for l in raw.splitlines():
        head, sep, state = l.rpartition(" - ")
        name, colon, where = head.partition(": ")
        if sep and colon:
            st = "ok" if "Connected" in state else "auth" if "auth" in state.lower() else "bad"
            web = name.startswith("claude.ai ")
            out.append({"name": name.removeprefix("claude.ai "), "id": name, "st": st, "detail": state.lstrip("✓✗!⚠ ").strip(),
                        "where": "claude.ai" if web else where.strip()})
    return out if out or (code == 0 and "No MCP servers" in raw) else raw


AGENT.mcp = mcp_servers


# ---- agent sessions started outside any dashboard (another terminal): listed, and moved into a tab on click ----
SESSIONS_DIR = Path.home() / ".claude" / "sessions"  # Claude Code writes <pid>.json per running session
TMUX_DIR = Path(os.environ.get("TMUX_TMPDIR") or "/tmp") / f"tmux-{os.getuid()}"
MOVED: dict[str, tuple[str, str, tuple[str, ...]]] = {}  # sid -> (cwd, name, resume args) of a stopped session


def dash_panes() -> set[int]:
    """Pane pids of dashboard tabs on every tmux socket, so tabs of other workspaces are not "outside" either."""
    pids = set()
    for sock in TMUX_DIR.glob("*"):
        out = run(["tmux", "-S", str(sock), "list-panes", "-a", "-F", "#{pane_pid} #{@title}"], timeout=5)[1]
        pids |= {int(p) for p, _, t in (l.partition(" ") for l in out.splitlines()) if p.isdigit() and t}  # @title = a dashboard tab
    return pids


def proc_cwd(pids: list[int]) -> dict[int, str]:
    """Current folder of each process."""
    if sys.platform != "darwin":
        out = {}
        for p in pids:
            with contextlib.suppress(OSError):
                out[p] = os.readlink(f"/proc/{p}/cwd")
        return out
    raw = run(["lsof", "-a", "-d", "cwd", "-Fn", "-p", ",".join(map(str, pids))])[1]
    return {int(p): n for p, n in re.findall(r"^p(\d+)\n(?:[^n].*\n)*n(.*)$", raw, re.MULTILINE)}


def secs(etime: str) -> int:
    """ps etime ([[dd-]hh:]mm:ss) in seconds."""
    d, _, hms = etime.rpartition("-")
    n = 0
    for x in hms.split(":"):
        n = n * 60 + int(x)
    return n + int(d or 0) * 86400


def outside() -> list[dict]:
    """Live interactive agent sessions whose process is not a dashboard tab (or a shell in one), newest first."""
    procs = {}  # pid -> (ppid, tty, seconds running, argv)
    for l in run(["ps", "-axo", "pid=,ppid=,tty=,etime=,args="])[1].splitlines():
        f = l.split(None, 4)
        if len(f) == 5 and f[0].isdigit():
            procs[int(f[0])] = (int(f[1]), f[2].strip("?"), secs(f[3]), f[4].split())
    now = time.time()
    found = []
    for f in SESSIONS_DIR.glob("*.json"):
        try:
            d = json.loads(f.read_text())
            pid = int(d["pid"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if d.get("kind") == "interactive" and d.get("sessionId") and pid in procs and "claude" in " ".join(procs[pid][3]):
            found.append({"agent": "claude", "pid": pid, "sid": d["sessionId"], "name": d.get("name") or d["sessionId"][:8],
                          "status": d.get("status") or "?", "cwd": d.get("cwd", ""), "args": ("--resume", d["sessionId"]),
                          "since": d.get("updatedAt", d.get("startedAt", 0)) / 1000, "started": d.get("startedAt", 0) / 1000})
    others = {}  # pid -> agent: other agents' terminal apps (a tty; not their background servers or child processes)
    def runs(argv: list[str], name: str) -> bool:
        names = [Path(x).name for x in argv[:2]]
        return names[:1] == [name] or names == ["node", name]

    for pid, (ppid, tty, _, argv) in procs.items():
        ag = next((a for a in AGENTS.values() if a.resume and runs(argv, a.name)), None)
        if ag and tty and not runs(procs.get(ppid, (0, "", 0, []))[3], ag.name):
            others[pid] = ag
    cwds = proc_cwd(list(others)) if others else {}
    for pid, ag in others.items():
        if pid in cwds:
            start = now - procs[pid][2]
            found.append({"agent": ag.name, "pid": pid, "sid": f"{ag.name}:{pid}", "name": Path(cwds[pid]).name, "status": "?",
                          "cwd": cwds[pid], "args": ag.resume, "since": start, "started": start})
    if not found:
        return []
    panes = dash_panes()
    return sorted((d for d in found if d["pid"] not in panes and procs[d["pid"]][0] not in panes), key=lambda d: -d["since"])


def outside_json(_q: dict) -> list[dict]:
    """Outside sessions for the tab bar footer."""
    home = str(Path.home())
    return [{"sid": d["sid"], "agent": d["agent"], "name": d["name"], "status": d["status"],
             "cwd": d["cwd"].replace(home, "~", 1), "started": ago(d["started"])} for d in outside()]


def gone(pid: int) -> bool:
    """True once pid has exited; a zombie (exited, not yet reaped by its parent) counts as gone."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] == "Z"
    except (OSError, IndexError):  # no /proc (macOS): ps shows the state
        return run(["ps", "-o", "stat=", "-p", str(pid)], timeout=5)[1].startswith("Z")


def stop_outside(sid: str) -> dict:
    """Stop an outside session's process (TERM, wait up to [timing] session_stop) so it can be resumed here."""
    d = next((x for x in outside() if x["sid"] == sid), None)
    if not d:
        return toast("err", "Session not found", "It ended, or it is already in a tab of a dashboard.")
    pid = d["pid"]
    os.kill(pid, signal.SIGTERM)
    for _ in range(int(conf("timing").get("session_stop", 5) * 10)):
        time.sleep(0.1)
        if gone(pid):
            MOVED[sid] = (d["cwd"], d["name"], d["args"])
            return {"ok": True}
    return toast("err", "Session did not stop", f"pid {pid} still runs; close it in its terminal and try again.")


def resume_target(sid: str) -> Target:
    """A stopped outside session: its folder, name and resume args."""
    if sid not in MOVED:
        raise ValueError(f"unknown session: {sid}")
    cwd, name, args = MOVED.pop(sid)
    return Target(Path(cwd), name, args=args)


TARGETS = {"claude-session": resume_target}
OUTSIDE_EVERY = conf("timing").get("outside_every", 5)
GET = {"/claude/outside": lambda q: cached("outside", lambda: outside_json(q), False, ttl=OUTSIDE_EVERY * 0.8)}  # every open page asks each OUTSIDE_EVERY s
POST = {"/claude/stop": lambda q: stop_outside(str(q.get("sid", "")))}
