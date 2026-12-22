"""Terminals: coding agent and shell tabs. Each runs in tmux (a plain PTY if tmux is missing), is shown with xterm.js,
keeps working over restarts, and shows the agent's state (working, asks you, idle) in its tab.
The agents themselves (claude, pi) are extensions that define core.Agent; buttons start core.agent()."""

import base64
import fcntl
import os
import re
import shutil
import signal
import struct
import subprocess
import termios
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from dash.core import (
    AGENTS,
    COND,
    PROJECTS,
    TOOLS,
    agent,
    bump,
    conf,
    hook,
    ident,
    mcp_server,
    project_of,
    set_setting,
    setting,
    target,
    toast,
)

CONF = conf(__name__)
TERM_BUFFER = 2_000_000  # bytes of output kept per terminal (plain-PTY tabs from before tmux)
# Tabs run inside tmux, one socket per project, so they survive any restart or crash of this server,
# and tmux can repaint the screen when a page attaches (raw replay of a TUI stream garbles it).
SOCKET = CONF.get("tmux_socket") or "dashboard"  # a project's socket: <SOCKET>-<project>


def tmux_cmd(project: str) -> list[str]:
    """The tmux command on a project's socket."""
    return ["tmux", "-L", f"{SOCKET}-{ident(project)}", "-f", str(TOOLS / "tmux.conf")]

PREFIX = CONF.get("session_prefix") or "tab-"  # tmux session names: <prefix><tab id>


@dataclass
class Term:
    id: int
    title: str
    cwd: Path
    pid: int
    master: int
    buf: bytearray = field(default_factory=bytearray)
    start: int = 0  # stream offset of buf[0]; older output was dropped
    code: int | None = None
    # Kept only so Popen.__del__ never reaps the child behind our back; None after a reload.
    proc: subprocess.Popen | None = None
    session: str = ""  # tmux session; empty for a plain PTY
    tty: str = ""  # PTY slave path = tmux client name
    status: str = ""  # agent state read from the tmux screen: busy, ask, idle
    shells: int = 0  # tool commands the agent runs (Agent.shells); idle with shells > 0 is shown as waiting, not idle
    subagents: int = 0  # subagents it runs (Agent.subagents); counted like shells
    size: tuple[int, int] = (0, 0)  # cols, rows last set by a page; all pages draw at this size
    owner: str = ""  # page in use (last resize); only its automatic terminal replies reach the PTY
    mouse: bool = False  # the last input was the mouse: a tmux selection may hold the pane in copy mode
    cmd: str = ""  # tmux pane_current_command (claude, zsh, less, ...)
    agent: str = ""  # agent the tab started (core.AGENTS key); "" for a shell tab
    name: str = ""  # name the user gave the tab; "" = automatic
    tag: str = ""  # "<kind>:<value>" set by the extension that opened the tab
    project: str = ""  # the project it belongs to (core.PROJECTS key)
    parent: str = ""  # tmux session of the agent tab that started it (MCP tab_new); shown under it in the page
    path: str = ""  # tmux pane_current_path, ~ for home
    last_out: float = 0.0  # time of the last output; the status check follows output
    checked: float = 0.0
    idle_since: float = 0.0  # first check that saw idle after work; idle is reported only once it holds IDLE_HOLD s
    born: float = 0.0  # start time (tmux session_created)
    active: float = 0.0  # last message: the user pressed Enter, or the agent finished (busy -> idle); tmux @active
    desc: str = ""  # short note on what the tab is about, set by the user or by Refresh; tmux @desc
    auto: str = ""  # the agent's own title for its session (Agent.title); shown when desc is empty
    titled: bool = False  # auto was read once; then again each time the agent finishes
    pane: str = ""  # tmux pane_pid: the agent's pid in an agent tab


TERMS: dict[int, Term] = {}
# Between a tool result and the next thinking spinner the screen shows neither busy nor ask for a moment.
IDLE_HOLD = 3.0
STATUS_EVERY = conf("timing").get("status_every", 2)  # seconds between checks of a quiet tab
_state = {"seq": 0}


def set_size(fd: int, rows: int, cols: int) -> None:
    """Set the PTY window size (the child gets SIGWINCH)."""
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))


def pump(t: Term) -> None:
    """Copy PTY output into the terminal buffer until the process exits."""
    while True:
        try:
            data = os.read(t.master, 65536)
        except OSError:
            break
        if not data:
            break
        with COND:
            t.buf += data
            t.last_out = time.time()
            if len(t.buf) > TERM_BUFFER:
                cut = len(t.buf) - TERM_BUFFER
                del t.buf[:cut]
                t.start += cut
            bump()
    try:
        code = os.waitstatus_to_exitcode(os.waitpid(t.pid, 0)[1])
    except ChildProcessError:
        code = -1
    os.close(t.master)
    with COND:
        t.code = code
        bump()


def term_env() -> dict[str, str]:
    """Environment for terminals: no CLAUDECODE vars from a parent claude, true colour."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDECODE")}
    return env | {"TERM": "xterm-256color", "COLORTERM": "truecolor"}


def tmux(project: str, *args: str) -> tuple[int, str]:
    """Run a tmux command on a project's socket."""
    try:
        p = subprocess.run([*tmux_cmd(project), *args], env=term_env(), stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=10, start_new_session=True)
        return p.returncode, (p.stdout + p.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)


def spawn(title: str, cwd: Path, cmd: list[str], agent: str = "", name: str = "", tag: str = "", project: str | None = None,
          parent: str = "", desc: str = "") -> int:
    """Start cmd in a new tmux session of a project (default: the one cwd is in; a plain PTY if tmux is missing);
    return the terminal id. Ids are unique over all projects. parent: the tmux session of the tab that started it."""
    project = project if project is not None else project_of(cwd)
    if project not in PROJECTS:
        raise ValueError(f"no open project for {cwd}")
    with COND:
        _state["seq"] += 1
        tid = _state["seq"]
    if not shutil.which("tmux"):
        return open_pty(tid, title, cwd, cmd, agent=agent, name=name, tag=tag, project=project, born=int(time.time()), desc=desc)
    session = f"{PREFIX}{tid}"
    # The MCP server (dash/mcp.py) reads these: tab_new records this tab as the parent, report_back writes to the parent.
    env = ["-e", f"DASHBOARD_TAB={session}", "-e", f"DASHBOARD_PARENT={parent}"]
    code, out = tmux(project, "new-session", "-d", "-s", session, *env, "-x", "120", "-y", "40", "-c", str(cwd), *cmd)
    if code:
        raise RuntimeError(f"tmux: {out}")
    for k, v in (("@title", title), ("@agent", agent or "-"), ("@name", name), ("@tag", tag), ("@parent", parent), ("@desc", desc)):
        tmux(project, "set-option", "-t", session, k, v)
    tid = open_pty(tid, title, cwd, [*tmux_cmd(project), "attach", "-t", session], session, agent, name, tag, project, parent,
                   born=int(time.time()), desc=desc)
    print("new tab:" + attach_line(TERMS[tid])[1:], flush=True)
    return tid


def adopt(project: str) -> None:
    """Attach to a project's tmux sessions of earlier runs (after a restart, crash or Ctrl+C). A tab keeps its session
    number as id unless a tab of another project has it."""
    if not shutil.which("tmux"):
        return
    code, out = tmux(project, "list-sessions", "-F", "#{session_name}\t#{@title}\t#{pane_current_path}\t#{@agent}\t#{@name}\t#{@tag}\t#{@parent}"
                     "\t#{session_created}\t#{@active}\t#{@desc}")
    if code:
        return  # no tmux server yet
    known = {(t.project, t.session) for t in TERMS.values()}
    for line in out.splitlines():
        name, title, cwd, ag, label, tag, parent, born, active, desc = (line.split("\t") + [""] * 9)[:10]
        ag = "" if ag == "-" else ag
        m = re.fullmatch(rf"{re.escape(PREFIX)}(\d+)", name)
        if m and (project, name) not in known:
            with COND:
                tid = int(m[1]) if int(m[1]) not in TERMS else _state["seq"] + 1
                _state["seq"] = max(_state["seq"], tid)
            open_pty(tid, title or name, Path(cwd or PROJECTS[project]), [*tmux_cmd(project), "attach", "-t", name], name, ag, label, tag, project, parent,
                     born=float(born or 0), active=float(active or 0), desc=desc)


def open_pty(tid: int, title: str, cwd: Path, cmd: list[str], session: str = "", agent: str = "", name: str = "", tag: str = "",
             project: str = "", parent: str = "", born: float = 0.0, active: float = 0.0, desc: str = "") -> int:
    """Run cmd in a new PTY under id tid and stream its output."""
    master, slave = os.openpty()
    tty = os.ttyname(slave)
    set_size(master, 40, 120)
    env = term_env()
    # Own session with the PTY as controlling terminal (job control, SIGWINCH, /dev/tty).
    # Done in preexec because macOS has no setsid binary.
    proc = subprocess.Popen(
        cmd,
        stdin=slave,
        stdout=slave,
        stderr=slave,
        cwd=cwd,
        env=env,
        close_fds=True,
        start_new_session=True,
        preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0),
    )
    os.close(slave)
    with COND:
        t = Term(tid, title, cwd, proc.pid, master, proc=proc, session=session, tty=tty, agent=agent, name=name, tag=tag, project=project, parent=parent,
                 born=born, active=active, desc=desc)
        TERMS[t.id] = t
        bump()
    threading.Thread(target=pump, args=(t,), daemon=True).start()
    return t.id


def start_shell(project: str) -> dict:
    """Start a shell tab in a project's folder."""
    if project not in PROJECTS:
        return toast("err", f"unknown project: {project}")
    return {"term": spawn("shell", PROJECTS[project], [os.environ.get("SHELL", "bash")], project=project)}


def start_agent(kind: str, name: str, extra: str, which: str = "", project: str = "", parent: str = "") -> dict:
    """Start an agent tab (the default agent, or `which`) for a target; every call starts a new instance. The tab
    belongs to the project its folder is in, else to `project` or the first one (a PR whose repo is not cloned).
    parent: the tmux session of the agent tab that asked for it (MCP tab_new)."""
    ag = AGENTS.get(which) or agent()
    if not ag:
        return toast("err", "No coding agent extension is enabled")
    if kind in ("free", "root") and not name:  # the project's folder: the one asked for, else the first
        name = project if project in PROJECTS else next(iter(PROJECTS), "")
    try:
        t = target("root" if kind == "free" else kind, name)
    except ValueError as e:
        return toast("err", str(e))
    project = project_of(t.cwd) or (project if project in PROJECTS else next(iter(PROJECTS), None))
    if project is None:
        return toast("err", "Open a project first")
    title = ag.name if kind in ("free", "root") else t.name or t.title
    cwd = t.cwd or PROJECTS[project]
    prompt = " ".join(x for x in (t.prompt, extra.strip()) if x)
    cmd = [*ag.cmd(title, prompt), *t.args]
    for f in hook("agent_rules"):  # work: the main prompt and the project's notes, as a file outside the project
        cmd[1:1] = [a.replace("{}", str(f(project))) for a in ag.rules]
    servers = {} if ag.name in setting("mcp_off", []) else {"dashboard": mcp_server(project)}  # Settings → AI agent: "Dashboard tools"
    for f in hook("agent_mcp"):  # ai: servers added in the MCP view
        servers |= f(ag.name)
    if ag.tools and servers:
        cmd[1:1] = ag.tools(servers)
    for f in hook("agent_cmd"):  # e.g. ai: the agent's command line from Settings
        cmd = f(ag.name, cmd)
    tid = spawn(title, cwd, cmd, ag.name, project=project, parent=parent)
    return toast("info", f"Started {ag.label}: {title}", str(cwd), term=tid)


def report(project: str, frm: str, to: str, message: str) -> dict:
    """Paste a child tab's report (MCP report_back) into its parent agent tab and press Enter."""
    p = next((t for t in TERMS.values() if t.project == project and t.session == to and t.code is None), None)
    c = next((t for t in TERMS.values() if t.project == project and t.session == frm), None)
    if not p:
        return toast("err", "The tab that started this one is closed")
    who = f"{c.name or c.title} (tab {c.id})" if c else frm
    buf = f"dash-report-{frm}"
    # A bracketed paste keeps the lines of the report in one message; Enter then sends it (or queues it while the agent works).
    for args in (("set-buffer", "-b", buf, f"Report from {who}:\n{message}"), ("paste-buffer", "-p", "-d", "-b", buf, "-t", to)):
        code, out = tmux(project, *args)
        if code:
            return toast("err", "Report not delivered", out)
    time.sleep(0.3)
    tmux(project, "send-keys", "-t", to, "Enter")
    return toast("info", f"Reported to {p.name or p.title}")


# Replies xterm.js sends by itself to terminal queries (DA1/DA2, DECRPM, cursor position, OSC colors, DCS).
# Every open page answers; a second answer would arrive in the shell as typed text, so only the owner's pass.
MOUSE_RE = re.compile(r"(?:\x1b\[<\d+;\d+;\d+[Mm])+")  # SGR mouse reports
REPLY_RE = re.compile(r"(?:\x1b(?:\[[?>=]?[\d;]*\$?[cRny]|\][^\x07\x1b]*(?:\x07|\x1b\\)|P[^\x1b]*\x1b\\))+")


def term_input(tid: int, data: str, cid: str = "") -> dict:
    """Write keystrokes to a terminal."""
    t = TERMS.get(tid)
    if t and REPLY_RE.fullmatch(data):
        t.owner = t.owner or cid  # nobody resized yet: first page to answer owns it
        if t.owner != cid:
            return {}
    if t and t.code is None:
        if t.session and MOUSE_RE.fullmatch(data):
            t.mouse = True
        elif t.session and t.mouse and not REPLY_RE.fullmatch(data):
            t.mouse = False  # typing after a selection (kept on screen, see tmux.conf) leaves copy mode, so the keys reach the program
            tmux(t.project, "send-keys", "-t", t.session, "-X", "cancel")
        try:
            os.write(t.master, data.encode())
        except OSError:
            pass
        if "\r" in data.replace("\x1b\r", "") and not REPLY_RE.fullmatch(data) and not MOUSE_RE.fullmatch(data):  # Enter, not Shift+Enter
            mark_active(t)
    return {}


def mark_active(t: Term) -> None:
    """Note the time of a message in or out of the tab; kept in tmux, so it survives restarts."""
    t.active = int(time.time())  # whole seconds, as tmux keeps them (session_created, @active)
    if t.session:
        tmux(t.project, "set-option", "-t", t.session, "@active", str(t.active))
    with COND:
        bump()


def term_resize(tid: int, cols: int, rows: int, cid: str = "") -> dict:
    """Resize a terminal; the page that asks becomes its owner."""
    t = TERMS.get(tid)
    if t and t.code is None and 0 < cols < 1000 and 0 < rows < 1000:
        with COND:  # under the lock, so the PTY size and t.size never disagree
            try:
                set_size(t.master, rows, cols)
            except OSError:
                return {}
            t.size, t.owner = (cols, rows), cid
            bump()
    return {}


def term_redraw(tid: int) -> dict:
    """Repaint a terminal for a page that just attached or showed it."""
    t = TERMS.get(tid)
    if not t or t.code is not None:
        return {}
    if t.session:
        tmux(t.project, "refresh-client", "-t", t.tty)
        return {}
    try:  # plain PTY: a real size change makes claude redraw
        rows, cols = struct.unpack("HHHH", fcntl.ioctl(t.master, termios.TIOCGWINSZ, bytes(8)))[:2]
        set_size(t.master, rows, cols - 1)
        time.sleep(0.15)
        set_size(t.master, rows, cols)
    except OSError:
        pass
    return {}


def term_rename(tid: int, name: str) -> dict:
    """Name a tab ("" = automatic); kept in tmux, so it survives restarts."""
    t = TERMS.get(tid)
    if t:
        t.name = name.strip()[:80]
        if t.session:
            tmux(t.project, "set-option", "-t", t.session, "@name", t.name)
        with COND:
            bump()
    return {}


def term_retitle(tid: int) -> dict:
    """Make a new description for an agent tab (Agent.retitle) and keep it as the tab's note."""
    t = TERMS.get(tid)
    ag = t and AGENTS.get(t.agent)
    if not (ag and ag.retitle and t.pane):
        return toast("err", "This tab has no agent session to describe")
    desc = ag.retitle(t.pane)
    return term_describe(tid, desc) if desc else toast("err", "Could not make a description", "The agent's chat may be empty yet.")


def term_describe(tid: int, desc: str) -> dict:
    """Set a tab's short note ("" = none); kept in tmux, so it survives restarts."""
    t = TERMS.get(tid)
    if t:
        t.desc = " ".join(desc.split())[:120]
        if t.session:
            tmux(t.project, "set-option", "-t", t.session, "@desc", t.desc)
        with COND:
            bump()
    return {}


def term_close(tid: int) -> dict:
    """Stop a terminal's process (HUP, then KILL after 3 s) and drop its tab."""
    with COND:
        t = TERMS.pop(tid, None)
        bump()
    if t and t.session:
        tmux(t.project, "kill-session", "-t", t.session)  # the attach client then exits by itself
    elif t and t.code is None:

        def kill(sig: int) -> None:
            if t.code is None:
                try:
                    os.killpg(t.pid, sig)
                except ProcessLookupError:
                    pass

        kill(signal.SIGHUP)
        threading.Timer(3, kill, (signal.SIGKILL,)).start()
    return {}


def status_loop() -> None:
    """Keep each tmux tab's agent status, command and folder current: check soon after output, else every STATUS_EVERY.

    Agents rarely change the window title while they work, so the screen (Agent.busy / Agent.ask) is the signal."""
    home = str(Path.home())
    while True:
        now = time.time()
        due = [t for t in list(TERMS.values()) if t.session and t.code is None
               and (t.last_out > t.checked or now - t.checked > STATUS_EVERY)]
        if due:
            panes, kids = {}, {}
            for project in {t.project for t in due}:
                for line in tmux(project, "list-panes", "-a", "-F", "#{session_name}\t#{pane_current_command}\t#{pane_current_path}\t#{pane_pid}")[1].splitlines():
                    name, cmd, path, pid = (line.split("\t") + ["", "", ""])[:4]
                    panes[(project, name)] = (cmd, "~" + path[len(home):] if path.startswith(home) else path, pid)
            if any(AGENTS.get(t.agent) and AGENTS[t.agent].shells for t in due):  # agent tabs: pane pid = agent pid
                for line in subprocess.run(["ps", "-Ao", "ppid=,args="], capture_output=True, text=True, check=False).stdout.splitlines():
                    ppid, _, args = line.strip().partition(" ")
                    kids.setdefault(ppid, []).append(args)
        for t in due:
            t.checked = time.time()
            cmd, path, pid = panes.get((t.project, t.session), (t.cmd, t.path, ""))
            ag, st, n, sub = AGENTS.get(t.agent), "", 0, 0
            if ag and cmd in ag.commands:  # the agent is in front, not a shell or another program
                code, screen = tmux(t.project, "capture-pane", "-p", "-t", t.session)
                ask, busy = ag.ask and re.search(ag.ask, screen, re.MULTILINE), ag.busy and re.search(ag.busy, screen, re.MULTILINE)
                st = "" if code else "ask" if ask else "busy" if busy else "idle"
                n = sum(bool(ag.shells and re.search(ag.shells, a)) for a in kids.get(pid, []))
                sub = len(re.findall(ag.subagents, screen, re.MULTILINE)) if ag.subagents and not code else 0
                if st == "idle" and t.status == "busy":
                    t.idle_since = t.idle_since or t.checked
                    if t.checked - t.idle_since < IDLE_HOLD:
                        st, t.checked = "busy", t.checked - 1.5  # keep busy; check again in 0.5 s
                else:
                    t.idle_since = 0.0
            if st == "idle" and t.status == "busy":
                mark_active(t)  # the agent finished its answer
            if ag and ag.title and st and (not t.titled or st == "idle" and t.status == "busy"):
                auto = ag.title(pid)
                t.titled, t.pane = True, pid
                auto = "" if auto in (t.title, t.name) else auto  # a tab of older runs: its session is named after the tab
                if auto != t.auto:
                    with COND:
                        t.auto = auto
                        bump()
            if (st, cmd, path, n, sub) != (t.status, t.cmd, t.path, t.shells, t.subagents):
                with COND:
                    t.status, t.cmd, t.path, t.shells, t.subagents = st, cmd, path, n, sub
                    bump()
        time.sleep(0.25)


def term_events(
    sent: dict[int, int], exited: set[int], status: dict[int, tuple], sizes: dict[int, tuple[int, int]]
) -> list[tuple[str, dict]]:
    """New events for one client since its last call; call with COND held."""
    msgs = []
    for t in TERMS.values():
        if t.id not in sent:
            msgs.append(("term", {"id": t.id, "title": t.title, "cwd": str(t.cwd), "tmux": bool(t.session), "agent": t.agent, "tag": t.tag,
                                  "project": t.project, "session": t.session, "parent": t.parent}))
            sent[t.id] = t.start + len(t.buf)  # no replay: the page asks for a redraw
        now = (t.status, t.cmd, t.path, t.shells, t.subagents, t.name, t.desc, t.auto, t.born, t.active, bool(t.pane))
        if status.get(t.id) != now:
            msgs.append(("status", {"id": t.id, "st": t.status, "cmd": t.cmd, "path": t.path, "shells": t.shells, "subagents": t.subagents, "name": t.name,
                                    "desc": t.desc or t.auto, "born": t.born, "active": t.active, "retitle": bool(t.pane)}))
            status[t.id] = now
        if t.size[0] and sizes.get(t.id) != t.size:
            msgs.append(("size", {"id": t.id, "cols": t.size[0], "rows": t.size[1]}))
            sizes[t.id] = t.size
        pos, end = max(sent[t.id], t.start), t.start + len(t.buf)
        if pos < end:
            msgs.append(
                (
                    "out",
                    {
                        "id": t.id,
                        "b64": base64.b64encode(t.buf[pos - t.start :]).decode(),
                    },
                )
            )
            sent[t.id] = end
        if t.code is not None and t.id not in exited:
            msgs.append(("exit", {"id": t.id, "code": t.code}))
            exited.add(t.id)
    for tid in [i for i in sent if i not in TERMS]:
        msgs.append(("closed", {"id": tid}))
        del sent[tid]
        exited.discard(tid)
        status.pop(tid, None)
        sizes.pop(tid, None)
    return msgs


def sse(client: dict) -> list[tuple[str, dict]]:
    """Terminal events for one page, and the active agent when it changed; COND held."""
    msgs = term_events(client.setdefault("sent", {}), client.setdefault("exited", set()),
                       client.setdefault("status", {}), client.setdefault("sizes", {}))
    ag = agent()
    if client.get("agent") != (ag and ag.name):
        client["agent"] = ag and ag.name
        msgs.append(("agent", {"name": client["agent"]}))
    return msgs


def use_agent(name: str) -> dict:
    """Make `name` the agent for every AI action; all open pages follow."""
    if name not in AGENTS:
        return toast("err", f"unknown agent: {name}")
    set_setting("agent", name)
    with COND:
        bump()
    return toast("info", f"{AGENTS[name].label} is now the agent for all AI actions")


def save_state() -> dict:
    """Before a self-reload (COND held): stop tmux attach clients, hand plain PTYs to the next process."""
    state = {"seq": _state["seq"], "terms": []}
    for t in TERMS.values():
        if t.session:  # stop the attach client; adopt() attaches again after exec
            if t.code is None:
                try:
                    os.kill(t.pid, signal.SIGTERM)
                    # It can block writing to its PTY: the pump reading it waits for COND, which we hold. So no endless wait.
                    for _ in range(20):
                        if os.waitpid(t.pid, os.WNOHANG)[0]:
                            break
                        time.sleep(0.05)
                    else:
                        os.kill(t.pid, signal.SIGKILL)
                        os.waitpid(t.pid, 0)
                except (ProcessLookupError, ChildProcessError):
                    pass
            continue
        if t.code is None:
            os.set_inheritable(t.master, True)
        state["terms"].append(
            {
                "id": t.id, "title": t.title, "cwd": str(t.cwd), "pid": t.pid, "master": t.master, "project": t.project,
                "start": t.start, "code": t.code, "buf": base64.b64encode(t.buf).decode(),
            }
        )
    return state


def restore_state(state: dict) -> None:
    """Adopt the plain-PTY terminals saved by save_state() in the previous process."""
    _state["seq"] = state["seq"]
    for d in state["terms"]:
        t = Term(d["id"], d["title"], Path(d["cwd"]), d["pid"], d["master"],
                 bytearray(base64.b64decode(d["buf"])), d["start"], d["code"], project=d.get("project", ""))
        TERMS[t.id] = t
        if t.code is None:
            os.set_inheritable(t.master, False)
            threading.Thread(target=pump, args=(t,), daemon=True).start()


def project_close(project: str) -> None:
    """A project was closed: end its tabs (its tmux server and plain PTYs) and drop them."""
    tmux(project, "kill-server")
    for t in [t for t in TERMS.values() if t.project == project]:
        term_close(t.id)


def attach_line(t: Term) -> str:
    """Command to open a tab from any terminal, then its label."""
    return f"  {' '.join(tmux_cmd(t.project)[:3])} attach -t {t.session}   # {t.name or t.title}{' (' + t.agent + ')' if t.agent else ''}"


def project_open(project: str) -> None:
    """Attach to a project's tabs of earlier runs and print how to reach them without the page."""
    adopt(project)
    tabs = sorted((t for t in TERMS.values() if t.session and t.project == project), key=lambda t: t.id)
    if tabs:
        print(f"{project} tabs, if the page fails (detach: Ctrl+b d):\n" + "\n".join(map(attach_line, tabs)), flush=True)

ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])")


def term_text(t: Term) -> str:
    """What a tab shows and has scrolled past: the tmux history, or a plain tab's kept output."""
    if t.session:
        code, text = tmux(t.project, "capture-pane", "-p", "-J", "-S", "-", "-t", t.session)
        return text if code == 0 else ""
    return ANSI.sub("", bytes(t.buf).decode(errors="replace")).replace("\r", "")


def term_search(q: str) -> dict:
    """Tabs whose text (the chat of an agent, a shell's output) has every word of q: {hits: [{id, line, n}]}, the
    newest matching line and how many lines match."""
    words = q.lower().split()
    if not words:
        return {"hits": []}
    ts = list(TERMS.values())
    with ThreadPoolExecutor(8) as ex:
        texts = list(ex.map(term_text, ts))
    hits = []
    for t, text in zip(ts, texts):
        lines = [l.strip() for l in text.splitlines() if all(w in l.lower() for w in words)]
        if lines or all(w in text.lower() for w in words):
            hits.append({"id": t.id, "line": (lines[-1] if lines else "")[:200], "n": len(lines)})
    return {"hits": hits}


THREADS = [status_loop]
GET = {"/term/search": lambda q: term_search(q.get("q", [""])[0])}
POST = {
    "/agent": lambda q: start_agent(q.get("kind", ""), q.get("name", ""), q.get("extra", ""), q.get("agent", ""), str(q.get("project", "")),
                                    str(q.get("parent", ""))),
    "/agent/report": lambda q: report(str(q["project"]), str(q["from"]), str(q["to"]), str(q["message"])),
    "/shell": lambda q: start_shell(str(q.get("project", ""))),
    "/agent/use": lambda q: use_agent(str(q.get("agent", ""))),
    "/term/input": lambda q: term_input(int(q["id"]), str(q["data"]), str(q.get("cid", ""))),
    "/term/resize": lambda q: term_resize(int(q["id"]), int(q["cols"]), int(q["rows"]), str(q.get("cid", ""))),
    "/term/close": lambda q: term_close(int(q["id"])),
    "/term/rename": lambda q: term_rename(int(q["id"]), str(q.get("name", ""))),
    "/term/describe": lambda q: term_describe(int(q["id"]), str(q.get("desc", ""))),
    "/term/retitle": lambda q: term_retitle(int(q["id"])),
    "/term/redraw": lambda q: term_redraw(int(q["id"])),
}
ADDONS = ["addon-fit.js", "addon-webgl.js", "addon-clipboard.js", "addon-unicode11.js"]
STATIC = {"xterm.js": "text/javascript", "xterm.css": "text/css"} | dict.fromkeys(ADDONS, "text/javascript")
ASSETS = ["xterm.css", "xterm.js", *ADDONS]
HELP = [
    ["New line in an agent", "Shift + Enter", "Shift + Enter"],
    ["Copy (select copies; plain drag = tmux selection)", "Option + drag", "Shift + drag, Ctrl + Shift + C"],
    ["Paste", "Cmd + V", "Ctrl + Shift + V"],
    ["Open a link", "Cmd + click", "Ctrl + click"],
]

