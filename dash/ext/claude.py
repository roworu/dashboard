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
# Screen while busy: "● Working… (19s · ↓ 1.2k tokens)" at a line start, the "(" may start with a status text
# ("● Working… (Running make scan-all… · 8s · …)"); a numbered menu when it asks.
# Only line starts: the same words in output on the screen (diffs, logs) must not count.
AGENT = Agent(
    name="claude",
    label="Claude",
    # No "-n": a named session gets no ai-title, the title Claude Code makes itself (the tab's description).
    cmd=lambda title, prompt: ["claude", *CONF.get("args", [])] + ([prompt] if prompt else []),
    commands=("claude",),
    busy=CONF.get("busy", r"^\S \S+… \("),
    ask=CONF.get("ask", r"^\s*Do you want to|^\s*❯ \d+\. "),
    rules=("--append-system-prompt-file", "{}"),
    tools=lambda s: ["--mcp-config", json.dumps({"mcpServers": s})],  # added to the user's servers, this run only
    shells=r"/\.claude/shell-snapshots/",  # each Bash/Monitor tool command: bash -c 'source <snapshot> ...'
    subagents=CONF.get("subagents", r"^(?:  |❯ )[●◯] \S+  \S"),  # list under the prompt: "  ◯ general-purpose  Sleep test agent ..." (❯ = selected); not "  ● main"
    title=lambda pid: session_title(pid),
    retitle=lambda pid: session_retitle(pid),
    icon="M12 2v20M2 12h20M4.9 4.9l14.2 14.2M19.1 4.9L4.9 19.1",
    color="#d97757",
)


def mcp_servers() -> list[dict] | str:
    """MCP servers from `claude mcp list` ("name: command args - ✓ Connected"), or its output if none parse.
    st: ok, auth (needs a login) or bad; where: its command or address, or "claude.ai" for a connector of the account."""
    code, raw = run(["claude", "mcp", "list"], timeout=90)
    out = []
    for l in raw.splitlines():
        head, sep, state = l.rpartition(" - ")
        name, colon, where = head.partition(": ")
        if sep and colon:
            st = "ok" if "Connected" in state else "auth" if "auth" in state.lower() else "bad"
            web = name.startswith("claude.ai ")
            out.append({"name": name.removeprefix("claude.ai "), "st": st, "detail": state.lstrip("✓✗!⚠ ").strip(),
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


# ---- chat history: Claude Code keeps each chat as ~/.claude/projects/<folder>/<session id>.jsonl; searched and resumed ----
CHATS_DIR = Path.home() / ".claude" / "projects"
_chats: dict[Path, tuple[float, int, dict | None]] = {}  # file -> (mtime, size, chat): a file is read again only once it changes


def chat_read(f: Path) -> dict | None:
    """A chat file: session id, folder, name, first prompt and its lines of text (your prompts, the agent's answers;
    no thinking, tool calls or tool output)."""
    cwd, name, lines, first = "", "", [], ""
    with f.open(errors="replace") as fh:
        for raw in fh:
            if '"custom-title"' in raw or '"type":"user"' in raw or '"type":"assistant"' in raw:
                try:
                    d = json.loads(raw)
                except ValueError:
                    continue
                t = d.get("type")
                if t == "custom-title":
                    name = d.get("customTitle") or name
                elif t in ("user", "assistant") and not d.get("isSidechain") and not d.get("isMeta"):
                    cwd = d.get("cwd") or cwd
                    c = (d.get("message") or {}).get("content")
                    texts = [c] if isinstance(c, str) else [x.get("text", "") for x in c or [] if isinstance(x, dict) and x.get("type") == "text"]
                    for x in texts:
                        if x.lstrip().startswith("<"):  # slash command wrappers, system reminders
                            continue
                        first = first or (x.strip().splitlines() or [""])[0] if t == "user" else first
                        lines += [l.strip() for l in x.splitlines() if l.strip()]
    return {"sid": f.stem, "cwd": cwd, "name": name, "first": first[:120], "lines": lines} if lines and cwd else None


def chats() -> list[tuple[float, dict]]:
    """Every chat (mtime, chat), newest first."""
    out = []
    for f in CHATS_DIR.glob("*/*.jsonl"):
        try:
            st = f.stat()
            old = _chats.get(f)
            if not old or old[:2] != (st.st_mtime, st.st_size):
                old = _chats[f] = (st.st_mtime, st.st_size, chat_read(f))
        except OSError:
            continue
        if old[2]:
            out.append((old[0], old[2]))
    return sorted(out, key=lambda x: -x[0])


def chat_search(q: str, limit: int = 20) -> dict:
    """Chats with every word of q: {hits: [{sid, name, first, cwd, when, line, n}]}; ones with a line holding all the
    words first, then ones with the words over several lines; newest first in each. line: the newest that matches."""
    words = q.lower().split()
    if not words:
        return {"hits": []}
    home, hits = str(Path.home()), []
    for mtime, c in chats():
        lines = [l for l in c["lines"] if all(w in l.lower() for w in words)]
        if lines or all(any(w in l.lower() for l in c["lines"]) for w in words):
            hits.append({"sid": c["sid"], "name": c["name"], "first": c["first"], "cwd": c["cwd"].replace(home, "~", 1),
                         "when": ago(mtime), "line": (lines[-1] if lines else "")[:200], "n": len(lines)})
    return {"hits": sorted(hits, key=lambda h: not h["n"])[:limit]}


def chat_open(sid: str) -> dict:
    """Open a chat: show its tab if it runs in one, else resume it in a new tab; one running outside stays there."""
    from dash.ext import terminals  # loaded by then; at import time it may not be

    live = next((d for d in outside() if d["sid"] == sid), None)
    if live:
        return toast("warn", "This chat runs in another terminal", "Move it in from the \"outside\" button under the tabs, or close it there.")
    for f in SESSIONS_DIR.glob("*.json"):
        with contextlib.suppress(OSError, ValueError, KeyError, TypeError):
            d = json.loads(f.read_text())
            if d.get("sessionId") == sid and not gone(int(d["pid"])):
                pid = int(d["pid"])
                ppid = run(["ps", "-o", "ppid=", "-p", str(pid)], timeout=5)[1].strip()
                for t in terminals.TERMS.values():
                    if t.session and t.code is None:
                        pane = terminals.tmux(t.project, "display-message", "-p", "-t", t.session, "#{pane_pid}")[1].strip()
                        if pane in (str(pid), ppid):
                            return {"term": t.id}
    return terminals.start_agent("claude-chat", sid, "", "claude")


def chat_target(sid: str) -> Target:
    """A chat to resume: its folder and name."""
    c = next((c for _, c in chats() if c["sid"] == sid), None)
    if not c:
        raise ValueError(f"unknown chat: {sid}")
    if not Path(c["cwd"]).is_dir():
        raise ValueError(f"the chat's folder is gone: {c['cwd']}")
    name = c["name"] if c["name"] not in AGENTS else ""  # a tab started without a name is named after its agent
    return Target(Path(c["cwd"]), name or c["first"][:40] or sid[:8], args=("--resume", sid))


_chat_files: dict[str, Path] = {}  # session id -> its chat file
_titles: dict[Path, tuple[int, str, str]] = {}  # chat file -> (bytes read, ai-title, custom title): only new lines are read


def chat_file(pid: str) -> Path | None:
    """The chat file of a running Claude Code process (its ~/.claude/sessions/<pid>.json names the session)."""
    try:
        sid = json.loads((SESSIONS_DIR / f"{pid}.json").read_text())["sessionId"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if sid not in _chat_files:
        f = next(CHATS_DIR.glob(f"*/{sid}.jsonl"), None)
        if not f:
            return None
        _chat_files[sid] = f
    return _chat_files[sid]


def session_title(pid: str) -> str:
    """The session's title: its /rename name, else the ai-title Claude Code made; "" if none yet."""
    f = chat_file(pid)
    if not f:
        return ""
    pos, ai, custom = _titles.get(f, (0, "", ""))
    try:
        with f.open("rb") as fh:
            fh.seek(pos)
            data = fh.read()
    except OSError:
        return custom or ai
    end = data.rfind(b"\n") + 1  # a line still being written is read next time
    for raw in data[:end].splitlines():
        if raw.startswith((b'{"type":"ai-title"', b'{"type":"custom-title"')):
            with contextlib.suppress(ValueError):
                d = json.loads(raw)
                ai, custom = d.get("aiTitle") or ai, d.get("customTitle") or custom
    _titles[f] = (pos + end, ai, custom)
    return custom or ai


def session_retitle(pid: str) -> str:
    """A new title of a few words for the session, from its recent text (one haiku call, no tools or MCP)."""
    f = chat_file(pid)
    c = f and chat_read(f)
    if not c:
        return ""
    ask = "Give a title of 3 to 6 words for this coding session. Reply with the title only, no quotes.\n\n"
    code, out = run(["claude", "-p", "--model", "haiku", "--no-session-persistence", "--tools", "", "--strict-mcp-config",
                     ask + "\n".join(c["lines"][-60:])[-6000:]], timeout=90)
    lines = [l.strip().strip('"') for l in out.splitlines() if l.strip()]
    return "" if code or not lines else lines[-1]


TARGETS = {"claude-session": resume_target, "claude-chat": chat_target}
OUTSIDE_EVERY = conf("timing").get("outside_every", 5)
GET = {
    "/claude/outside": lambda q: cached("outside", lambda: outside_json(q), False, ttl=OUTSIDE_EVERY * 0.8),  # every open page asks each OUTSIDE_EVERY s
    "/claude/chats": lambda q: chat_search(q.get("q", [""])[0]),
}
POST = {"/claude/stop": lambda q: stop_outside(str(q.get("sid", ""))), "/claude/chat": lambda q: chat_open(str(q.get("sid", "")))}
