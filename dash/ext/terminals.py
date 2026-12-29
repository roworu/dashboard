"""Terminals: shell tabs. Each runs in tmux, is shown with xterm.js and keeps working over restarts. Coding agents are not
terminals: they run as chats (ext/chat.py, dash/agents/)."""

import base64
import fcntl
import os
import re
import signal
import struct
import subprocess
import termios
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from dash.core import COND, PROJECTS, TOOLS, bump, conf, ident, project_of, toast

CONF = conf(__name__)
TERM_BUFFER = 2_000_000  # bytes of output kept per tab for the pages to read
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
    # Kept only so Popen.__del__ never reaps the child behind our back.
    proc: subprocess.Popen | None = None
    session: str = ""  # tmux session
    tty: str = ""  # PTY slave path = tmux client name
    size: tuple[int, int] = (0, 0)  # cols, rows last set by a page; all pages draw at this size
    owner: str = ""  # page in use (last resize); only its automatic terminal replies reach the PTY
    mouse: bool = False  # the last input was the mouse: a tmux selection may hold the pane in copy mode
    cmd: str = ""  # tmux pane_current_command (zsh, less, ...)
    name: str = ""  # name the user gave the tab; "" = automatic
    project: str = ""  # the project it belongs to (core.PROJECTS key)
    path: str = ""  # tmux pane_current_path, ~ for home
    last_out: float = 0.0  # time of the last output; the status check follows output
    checked: float = 0.0
    born: float = 0.0  # start time (tmux session_created)
    active: float = 0.0  # last message: the user pressed Enter; tmux @active
    desc: str = ""  # short note on what the tab is about, set by the user; tmux @desc


TERMS: dict[int, Term] = {}
STATUS_EVERY = conf("timing").get("status_every", 2)  # seconds between looks at a quiet tab's command and folder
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


def spawn(title: str, cwd: Path, cmd: list[str], project: str | None = None) -> int:
    """Start cmd in a new tmux session of a project (default: the one cwd is in); return the terminal id. Ids are unique over all projects."""
    project = project if project is not None else project_of(cwd)
    if project not in PROJECTS:
        raise ValueError(f"no open project for {cwd}")
    with COND:
        _state["seq"] += 1
        tid = _state["seq"]
    session = f"{PREFIX}{tid}"
    code, out = tmux(project, "new-session", "-d", "-s", session, "-x", "120", "-y", "40", "-c", str(cwd), *cmd)
    if code:
        raise RuntimeError(f"tmux: {out}")
    tmux(project, "set-option", "-t", session, "@title", title)
    tid = open_pty(tid, title, cwd, [*tmux_cmd(project), "attach", "-t", session], session, project=project, born=int(time.time()))
    print("new tab:" + attach_line(TERMS[tid])[1:], flush=True)
    return tid


def adopt(project: str) -> None:
    """Attach to a project's tmux sessions of earlier runs (after a restart, crash or Ctrl+C). A tab keeps its session
    number as id unless a tab of another project has it."""
    code, out = tmux(project, "list-sessions", "-F", "#{session_name}\t#{@title}\t#{pane_current_path}\t#{@name}\t#{session_created}\t#{@active}\t#{@desc}")
    if code:
        return  # no tmux server yet
    known = {(t.project, t.session) for t in TERMS.values()}
    for line in out.splitlines():
        name, title, cwd, label, born, active, desc = (line.split("\t") + [""] * 6)[:7]
        m = re.fullmatch(rf"{re.escape(PREFIX)}(\d+)", name)
        if m and (project, name) not in known:
            with COND:
                tid = int(m[1]) if int(m[1]) not in TERMS else _state["seq"] + 1
                _state["seq"] = max(_state["seq"], tid)
            open_pty(tid, title or name, Path(cwd or PROJECTS[project]), [*tmux_cmd(project), "attach", "-t", name], name, label, project,
                     born=float(born or 0), active=float(active or 0), desc=desc)


def open_pty(tid: int, title: str, cwd: Path, cmd: list[str], session: str = "", name: str = "", project: str = "",
             born: float = 0.0, active: float = 0.0, desc: str = "") -> int:
    """Run cmd (a tmux attach client) in a new PTY under id tid and stream its output."""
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
        t = Term(tid, title, cwd, proc.pid, master, proc=proc, session=session, tty=tty, name=name, project=project,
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
        if MOUSE_RE.fullmatch(data):
            t.mouse = True
        elif t.mouse and not REPLY_RE.fullmatch(data):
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
    if t and t.code is None:
        tmux(t.project, "refresh-client", "-t", t.tty)
    return {}


def term_rename(tid: int, name: str) -> dict:
    """Name a tab ("" = automatic); kept in tmux, so it survives restarts."""
    t = TERMS.get(tid)
    if t:
        t.name = name.strip()[:80]
        tmux(t.project, "set-option", "-t", t.session, "@name", t.name)
        with COND:
            bump()
    return {}


def term_describe(tid: int, desc: str) -> dict:
    """Set a tab's short note ("" = none); kept in tmux, so it survives restarts."""
    t = TERMS.get(tid)
    if t:
        t.desc = " ".join(desc.split())[:120]
        tmux(t.project, "set-option", "-t", t.session, "@desc", t.desc)
        with COND:
            bump()
    return {}


def term_close(tid: int) -> dict:
    """End a tab's tmux session and drop the tab."""
    with COND:
        t = TERMS.pop(tid, None)
        bump()
    if t:
        tmux(t.project, "kill-session", "-t", t.session)  # the attach client then exits by itself
    return {}


def refresh_loop() -> None:
    """Keep each tmux tab's command and folder current: look soon after output, else every STATUS_EVERY."""
    home = str(Path.home())
    while True:
        now = time.time()
        due = [t for t in list(TERMS.values()) if t.code is None and (t.last_out > t.checked or now - t.checked > STATUS_EVERY)]
        panes = {}
        for project in {t.project for t in due}:
            for line in tmux(project, "list-panes", "-a", "-F", "#{session_name}\t#{pane_current_command}\t#{pane_current_path}")[1].splitlines():
                name, cmd, path = (line.split("\t") + ["", ""])[:3]
                panes[(project, name)] = (cmd, "~" + path[len(home):] if path.startswith(home) else path)
        for t in due:
            t.checked = time.time()
            cmd, path = panes.get((t.project, t.session), (t.cmd, t.path))
            if (cmd, path) != (t.cmd, t.path):
                with COND:
                    t.cmd, t.path = cmd, path
                    bump()
        time.sleep(0.25)


def term_events(
    sent: dict[int, int], exited: set[int], status: dict[int, tuple], sizes: dict[int, tuple[int, int]]
) -> list[tuple[str, dict]]:
    """New events for one client since its last call; call with COND held."""
    msgs = []
    for t in TERMS.values():
        if t.id not in sent:
            msgs.append(("term", {"id": t.id, "title": t.title, "cwd": str(t.cwd), "project": t.project, "session": t.session}))
            sent[t.id] = t.start + len(t.buf)  # no replay: the page asks for a redraw
        now = (t.cmd, t.path, t.name, t.desc, t.born, t.active)
        if status.get(t.id) != now:
            msgs.append(("status", {"id": t.id, "cmd": t.cmd, "path": t.path, "name": t.name,
                                    "desc": t.desc, "born": t.born, "active": t.active}))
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
    """Terminal events for one page; COND held."""
    return term_events(client.setdefault("sent", {}), client.setdefault("exited", set()),
                       client.setdefault("status", {}), client.setdefault("sizes", {}))


def stop() -> None:
    """Before a self-reload (COND held): stop the tmux attach clients, so none is left behind; the tabs live on in tmux
    and adopt() attaches again after exec."""
    for t in TERMS.values():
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


def project_close(project: str) -> None:
    """A project was closed: end its tabs (its tmux server) and drop them."""
    tmux(project, "kill-server")
    for t in [t for t in TERMS.values() if t.project == project]:
        term_close(t.id)


def attach_line(t: Term) -> str:
    """Command to open a tab from any terminal, then its label."""
    return f"  {' '.join(tmux_cmd(t.project)[:3])} attach -t {t.session}   # {t.name or t.title}"


def project_open(project: str) -> None:
    """Attach to a project's tabs of earlier runs and print how to reach them without the page."""
    adopt(project)
    tabs = sorted((t for t in TERMS.values() if t.project == project), key=lambda t: t.id)
    if tabs:
        print(f"{project} tabs, if the page fails (detach: Ctrl+b d):\n" + "\n".join(map(attach_line, tabs)), flush=True)


THREADS = [refresh_loop]
POST = {
    "/shell": lambda q: start_shell(str(q.get("project", ""))),
    "/term/input": lambda q: term_input(int(q["id"]), str(q["data"]), str(q.get("cid", ""))),
    "/term/resize": lambda q: term_resize(int(q["id"]), int(q["cols"]), int(q["rows"]), str(q.get("cid", ""))),
    "/term/close": lambda q: term_close(int(q["id"])),
    "/term/rename": lambda q: term_rename(int(q["id"]), str(q.get("name", ""))),
    "/term/describe": lambda q: term_describe(int(q["id"]), str(q.get("desc", ""))),
    "/term/redraw": lambda q: term_redraw(int(q["id"])),
}
ADDONS = ["addon-fit.js", "addon-webgl.js", "addon-clipboard.js", "addon-unicode11.js"]
STATIC = {"xterm.js": "text/javascript", "xterm.css": "text/css"} | dict.fromkeys(ADDONS, "text/javascript")
ASSETS = ["xterm.css", "xterm.js", *ADDONS]
HELP = [
    ["Copy (select copies; plain drag = tmux selection)", "Option + drag", "Shift + drag, Ctrl + Shift + C"],
    ["Paste", "Cmd + V", "Ctrl + Shift + V"],
    ["Open a link", "Cmd + click", "Ctrl + click"],
]

