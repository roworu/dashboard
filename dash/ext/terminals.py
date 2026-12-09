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
from dataclasses import dataclass, field
from pathlib import Path

from dash.core import AGENTS, COND, MCP_SERVER, ROOT, RULES, SLUG, TOOLS, Target, agent, bump, conf, esc, hook, set_setting, setting, target, toast

CONF = conf(__name__)
TERM_BUFFER = 2_000_000  # bytes of output kept per terminal (plain-PTY tabs from before tmux)
# Tabs run inside tmux on their own socket, so they survive any restart or crash of this server,
# and tmux can repaint the screen when a page attaches (raw replay of a TUI stream garbles it).
TMUX = ["tmux", "-L", CONF.get("tmux_socket") or f"dashboard-{SLUG}", "-f", str(TOOLS / "tmux.conf")]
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
    cmd: str = ""  # tmux pane_current_command (claude, zsh, less, ...)
    agent: str = ""  # agent the tab started (core.AGENTS key); "" for a shell tab
    name: str = ""  # name the user gave the tab; "" = automatic
    tag: str = ""  # "<kind>:<value>" set by the extension that opened the tab (ai:server)
    path: str = ""  # tmux pane_current_path, ~ for home
    last_out: float = 0.0  # time of the last output; the status check follows output
    checked: float = 0.0
    idle_since: float = 0.0  # first check that saw idle after work; idle is reported only once it holds IDLE_HOLD s


TERMS: dict[int, Term] = {}
# Between a tool result and the next thinking spinner the screen shows neither busy nor ask for a moment.
IDLE_HOLD = 3.0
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


def tmux(*args: str) -> tuple[int, str]:
    """Run a tmux command on the dashboard socket."""
    try:
        p = subprocess.run([*TMUX, *args], env=term_env(), stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=10, start_new_session=True)
        return p.returncode, (p.stdout + p.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)


def spawn(title: str, cwd: Path, cmd: list[str], agent: str = "", name: str = "", tag: str = "") -> int:
    """Start cmd in a new tmux session (a plain PTY if tmux is missing); return the terminal id."""
    with COND:
        _state["seq"] += 1
        tid = _state["seq"]
    if not shutil.which("tmux"):
        return open_pty(tid, title, cwd, cmd, agent=agent, name=name, tag=tag)
    session = f"{PREFIX}{tid}"
    code, out = tmux("new-session", "-d", "-s", session, "-x", "120", "-y", "40", "-c", str(cwd), *cmd)
    if code:
        raise RuntimeError(f"tmux: {out}")
    tmux("set-option", "-t", session, "@title", title)
    tmux("set-option", "-t", session, "@agent", agent or "-")
    tmux("set-option", "-t", session, "@name", name)
    tmux("set-option", "-t", session, "@tag", tag)
    tid = open_pty(tid, title, cwd, [*TMUX, "attach", "-t", session], session, agent, name, tag)
    print("new tab:" + attach_line(TERMS[tid])[1:], flush=True)
    return tid


def adopt() -> None:
    """Attach to the tmux sessions of earlier runs (after a restart, crash or Ctrl+C)."""
    if not shutil.which("tmux"):
        return
    code, out = tmux("list-sessions", "-F", "#{session_name}\t#{@title}\t#{pane_current_path}\t#{@agent}\t#{@name}\t#{@tag}")
    if code:
        return  # no tmux server yet
    known = {t.session for t in TERMS.values()}
    for line in out.splitlines():
        name, title, cwd, ag, label, tag = (line.split("\t") + [""] * 5)[:6]
        ag = "" if ag == "-" else ag or ("" if title == "shell" else "claude")  # tabs from before @agent were claude
        m = re.fullmatch(rf"{re.escape(PREFIX)}(\d+)", name)
        if m and name not in known:
            _state["seq"] = max(_state["seq"], int(m[1]))
            open_pty(int(m[1]), title or name, Path(cwd or ROOT), [*TMUX, "attach", "-t", name], name, ag, label, tag)


def open_pty(tid: int, title: str, cwd: Path, cmd: list[str], session: str = "", agent: str = "", name: str = "", tag: str = "") -> int:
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
        t = Term(tid, title, cwd, proc.pid, master, proc=proc, session=session, tty=tty, agent=agent, name=name, tag=tag)
        TERMS[t.id] = t
        bump()
    threading.Thread(target=pump, args=(t,), daemon=True).start()
    return t.id


def start_shell() -> dict:
    """Start a shell tab in the root."""
    return {"term": spawn("shell", ROOT, [os.environ.get("SHELL", "bash")])}


def start_agent(kind: str, name: str, extra: str, which: str = "") -> dict:
    """Start an agent tab (the default agent, or `which`) for a target; every call starts a new instance."""
    ag = AGENTS.get(which) or agent()
    if not ag:
        return toast("err", "No coding agent extension is enabled")
    try:
        t = target("root" if kind == "free" else kind, name)
    except ValueError as e:
        return toast("err", str(e))
    title = ag.name if kind in ("free", "root") else t.name or t.title
    cwd = t.cwd or ROOT
    prompt = " ".join(x for x in (t.prompt, extra.strip()) if x)
    cmd = [*ag.cmd(title, prompt), *t.args]
    if RULES.exists():
        cmd[1:1] = [a.replace("{}", str(RULES)) for a in ag.rules]
    if ag.tools and ag.name not in setting("mcp_off", []):  # Settings → AI agent: "Dashboard tools", on by default
        cmd[1:1] = ag.tools(MCP_SERVER)
    for f in hook("agent_cmd"):  # e.g. ai: the local model server as the agent's provider
        cmd = f(ag.name, cmd)
    tid = spawn(title, cwd, cmd, ag.name)
    return toast("info", f"Started {ag.label}: {title}", str(cwd), term=tid)


def term_target(name: str) -> Target:
    """A terminal tab's current folder (for 'Open folder in VS Code')."""
    t = TERMS.get(int(name)) if name.isdigit() else None
    p = Path(os.path.expanduser(t.path)) if t and t.path else t.cwd if t else None
    if not (p and p.is_dir()):
        raise ValueError(f"no folder for tab {name}")
    return Target(p, p.name)


# Replies xterm.js sends by itself to terminal queries (DA1/DA2, DECRPM, cursor position, OSC colors, DCS).
# Every open page answers; a second answer would arrive in the shell as typed text, so only the owner's pass.
REPLY_RE = re.compile(r"(?:\x1b(?:\[[?>=]?[\d;]*\$?[cRny]|\][^\x07\x1b]*(?:\x07|\x1b\\)|P[^\x1b]*\x1b\\))+")


def term_input(tid: int, data: str, cid: str = "") -> dict:
    """Write keystrokes to a terminal."""
    t = TERMS.get(tid)
    if t and REPLY_RE.fullmatch(data):
        t.owner = t.owner or cid  # nobody resized yet: first page to answer owns it
        if t.owner != cid:
            return {}
    if t and t.code is None:
        try:
            os.write(t.master, data.encode())
        except OSError:
            pass
    return {}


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
        tmux("refresh-client", "-t", t.tty)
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
            tmux("set-option", "-t", t.session, "@name", t.name)
        with COND:
            bump()
    return {}


def term_close(tid: int) -> dict:
    """Stop a terminal's process (HUP, then KILL after 3 s) and drop its tab."""
    with COND:
        t = TERMS.pop(tid, None)
        bump()
    if t and t.session:
        tmux("kill-session", "-t", t.session)  # the attach client then exits by itself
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
    """Keep each tmux tab's agent status, command and folder current: check soon after output, else every 2 s.

    Agents rarely change the window title while they work, so the screen (Agent.busy / Agent.ask) is the signal."""
    home = str(Path.home())
    while True:
        now = time.time()
        due = [t for t in list(TERMS.values()) if t.session and t.code is None
               and (t.last_out > t.checked or now - t.checked > 2)]
        if due:
            panes, kids = {}, {}
            for line in tmux("list-panes", "-a", "-F", "#{session_name}\t#{pane_current_command}\t#{pane_current_path}\t#{pane_pid}")[1].splitlines():
                name, cmd, path, pid = (line.split("\t") + ["", "", ""])[:4]
                panes[name] = (cmd, "~" + path[len(home):] if path.startswith(home) else path, pid)
            if any(AGENTS.get(t.agent) and AGENTS[t.agent].shells for t in due):  # agent tabs: pane pid = agent pid
                for line in subprocess.run(["ps", "-Ao", "ppid=,args="], capture_output=True, text=True, check=False).stdout.splitlines():
                    ppid, _, args = line.strip().partition(" ")
                    kids.setdefault(ppid, []).append(args)
        for t in due:
            t.checked = time.time()
            cmd, path, pid = panes.get(t.session, (t.cmd, t.path, ""))
            ag, st, n, sub = AGENTS.get(t.agent), "", 0, 0
            if ag and cmd in ag.commands:  # the agent is in front, not a shell or another program
                code, screen = tmux("capture-pane", "-p", "-t", t.session)
                ask, busy = ag.ask and re.search(ag.ask, screen, re.M), ag.busy and re.search(ag.busy, screen, re.M)
                st = "" if code else "ask" if ask else "busy" if busy else "idle"
                n = sum(bool(ag.shells and re.search(ag.shells, a)) for a in kids.get(pid, []))
                sub = len(re.findall(ag.subagents, screen, re.M)) if ag.subagents and not code else 0
                if st == "idle" and t.status == "busy":
                    t.idle_since = t.idle_since or t.checked
                    if t.checked - t.idle_since < IDLE_HOLD:
                        st, t.checked = "busy", t.checked - 1.5  # keep busy; check again in 0.5 s
                else:
                    t.idle_since = 0.0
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
            msgs.append(("term", {"id": t.id, "title": t.title, "cwd": str(t.cwd), "tmux": bool(t.session), "agent": t.agent, "tag": t.tag}))
            sent[t.id] = t.start + len(t.buf)  # no replay: the page asks for a redraw
        if status.get(t.id) != (t.status, t.cmd, t.path, t.shells, t.subagents, t.name):
            msgs.append(("status", {"id": t.id, "st": t.status, "cmd": t.cmd, "path": t.path, "shells": t.shells, "subagents": t.subagents, "name": t.name}))
            status[t.id] = (t.status, t.cmd, t.path, t.shells, t.subagents, t.name)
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
                "id": t.id, "title": t.title, "cwd": str(t.cwd), "pid": t.pid, "master": t.master,
                "start": t.start, "code": t.code, "buf": base64.b64encode(t.buf).decode(),
            }
        )
    return state


def restore_state(state: dict) -> None:
    """Adopt the plain-PTY terminals saved by save_state() in the previous process."""
    _state["seq"] = state["seq"]
    for d in state["terms"]:
        t = Term(d["id"], d["title"], Path(d["cwd"]), d["pid"], d["master"],
                 bytearray(base64.b64decode(d["buf"])), d["start"], d["code"])
        TERMS[t.id] = t
        if t.code is None:
            os.set_inheritable(t.master, False)
            threading.Thread(target=pump, args=(t,), daemon=True).start()


def shutdown() -> None:
    """Stopped from the picker: end every tab (the tmux server and plain PTYs)."""
    tmux("kill-server")
    for t in TERMS.values():
        if not t.session and t.code is None:
            try:
                os.killpg(t.pid, signal.SIGHUP)
            except ProcessLookupError:
                pass


def attach_line(t: Term) -> str:
    """Command to open a tab from any terminal, then its label."""
    return f"  {' '.join(TMUX[:3])} attach -t {t.session}   # {t.name or t.title}{' (' + t.agent + ')' if t.agent else ''}"


def start() -> None:
    """Attach to the tabs of earlier runs and print how to reach them without the page."""
    adopt()
    tabs = sorted((t for t in TERMS.values() if t.session), key=lambda t: t.id)
    if tabs:
        print("tabs, if the page fails (detach: Ctrl+b d):\n" + "\n".join(map(attach_line, tabs)), flush=True)

THREADS = [status_loop]
TARGETS = {"term": term_target}
POST = {
    "/agent": lambda q: start_agent(q.get("kind", ""), q.get("name", ""), q.get("extra", ""), q.get("agent", "")),
    "/shell": lambda q: start_shell(),
    "/agent/use": lambda q: use_agent(str(q.get("agent", ""))),
    "/term/input": lambda q: term_input(int(q["id"]), str(q["data"]), str(q.get("cid", ""))),
    "/term/resize": lambda q: term_resize(int(q["id"]), int(q["cols"]), int(q["rows"]), str(q.get("cid", ""))),
    "/term/close": lambda q: term_close(int(q["id"])),
    "/term/rename": lambda q: term_rename(int(q["id"]), str(q.get("name", ""))),
    "/term/redraw": lambda q: term_redraw(int(q["id"])),
}
ADDONS = ["addon-fit.js", "addon-webgl.js", "addon-clipboard.js", "addon-unicode11.js"]
STATIC = {"xterm.js": "text/javascript", "xterm.css": "text/css"} | dict.fromkeys(ADDONS, "text/javascript")
ASSETS = ["xterm.css", "xterm.js", *ADDONS]
HELP = [
    ["New line in an agent", "Shift + Enter", "Shift + Enter"],
    ["Copy (select copies; plain drag = tmux selection)", "Option + drag", "Shift + drag, Ctrl + Shift + C"],
    ["Paste", "Cmd + V", "Ctrl + Shift + V"],
]


def header() -> str:
    """Ask box for the active agent (picked in Settings → AI agent)."""
    ag = agent()
    ask = (
        "<form action=/agent class=hform><input type=hidden name=kind value=free>"
        f"<input name=extra placeholder='Ask {esc(ag.label)} (workspace root)…'>"
        f"<button class='hbtn' title='start the active agent in the workspace root'><i class='i i-agent'></i>"
        f"<span class=lbl id=aglbl>{esc(ag.label)}</span></button></form>"
    ) if ag else ""
    return ask



CSS = """
.tab[data-kind=shell] .ticon{color:#94a3b8}
.i-agent{--i:var(--agent-i);background:var(--agent-c,currentColor)}.hbtn.pri .i-agent{background:currentColor}.hbtn .i{width:15px;height:15px}
.tl1{display:flex;align-items:center;gap:5px;min-width:0}.tl1 .tl{overflow:hidden;text-overflow:ellipsis}
.tbadge{flex:none;font-size:9px;font-weight:700;letter-spacing:.04em;line-height:14px;padding:0 4px;border-radius:3px;background:#0c4a6e;color:#7dd3fc}.tbadge:empty{display:none}
body.nosb .term .xterm-scrollable-element>.scrollbar{display:none!important}
.term .xterm{padding:6px}
.term .xterm,.term .xterm-viewport,.term .xterm-screen{background:var(--tbg)!important}
"""

JS = r"""
const terms = {};
hooks.tabsets.term = terms;
const SPARK = 'M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9zM19 16l.8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8z';
for (const [k, a] of Object.entries(AGENTS)) TAB_ICONS[k] = a.icon || SPARK;
TAB_ICONS.shell = 'M4 17l6-6-6-6M12 19h8';
hooks.newtab.push(() => [
  ...(AGENT ? [{label: AGENT.label + ' session', sub: 'the active agent, in the workspace root', icon: AGENTS[AGENT.name].icon || SPARK,
                color: AGENTS[AGENT.name].color, run: () => post('/agent', {kind: 'free'}).then(handle)}] : []),
  {label: 'Shell', sub: 'in the workspace root', icon: TAB_ICONS.shell, run: () => post('/shell').then(handle)}]);
hooks.show.push(id => {
  const t = terms[id];
  if (t) { t.bell = false; tabInfo(t); t.fit.fit(); t.term.focus(); if (!t.done) post('/term/redraw', {id: +id}); }
});
// Fit once the size settles: each fit resizes the PTY and tmux repaints the whole screen.
let fitTimer;
function refitTerm() { clearTimeout(fitTimer); fitTimer = setTimeout(() => { const t = terms[active]; if (t) t.fit.fit(); }, 80); }
hooks.resize.push(refitTerm);
new ResizeObserver(refitTerm).observe($('#terms'));
// The active agent: every AI button follows it (icon via --agent-i/--agent-c on .i-agent, labels via hooks.agentChange).
const glyph = d => `url("data:image/svg+xml,${encodeURIComponent(`<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'><path d='${d}'/></svg>`)}")`;
function setAgent(name) {
  const a = AGENTS[name]; if (!a) return;
  AGENT = {name, label: a.label};
  const root = document.documentElement.style;
  root.setProperty('--agent-i', glyph(a.icon || SPARK)); root.setProperty('--agent-c', a.color || 'currentColor');
  const l = $('#aglbl'); if (l) l.textContent = a.label;
  const i = $('.hform input[name=extra]'); if (i) i.placeholder = `Ask ${a.label} (workspace root)…`;
  for (const f of hooks.agentChange) f(AGENT);
}
es.addEventListener('agent', e => {  // changed here or on another page
  const n = JSON.parse(e.data).name;
  if (n && n !== AGENT?.name) { setAgent(n); loadPanel(); }
});
if (AGENT) setAgent(AGENT.name);
hooks.health.push(() => Object.entries(terms).filter(([, t]) => !t.done && (t.ask || t.bell))
  .map(([id, t]) => ({lvl: 'warn', text: (t.ask ? 'asks you: ' : 'needs you: ') + t.title, tab: id, urgent: true})));
// Terminal font and theme, kept in localStorage 'termOpts'. 'auto' follows the system light/dark setting.
const TERM_THEMES = {  // dark and light match the page (auto follows its theme): page background, its text, its neutrals
  dark: {background: '#111114', foreground: '#e4e4e7', cursor: '#e4e4e7', cursorAccent: '#111114', selectionBackground: '#3f3f46',
         black: '#27272a', red: '#f87171', green: '#4ade80', yellow: '#facc15', blue: '#60a5fa', magenta: '#c084fc', cyan: '#22d3ee', white: '#d4d4d8',
         brightBlack: '#71717a', brightRed: '#fca5a5', brightGreen: '#86efac', brightYellow: '#fde047', brightBlue: '#93c5fd',
         brightMagenta: '#d8b4fe', brightCyan: '#67e8f9', brightWhite: '#fafafa'},
  light: {background: '#fdfdfc', foreground: '#292524', cursor: '#292524', cursorAccent: '#fdfdfc', selectionBackground: '#e7e5e4',
          black: '#292524', red: '#b91c1c', green: '#15803d', yellow: '#a16207', blue: '#1d4ed8', magenta: '#7e22ce', cyan: '#0e7490', white: '#78716c',
          brightBlack: '#57534e', brightRed: '#dc2626', brightGreen: '#16a34a', brightYellow: '#ca8a04', brightBlue: '#2563eb',
          brightMagenta: '#9333ea', brightCyan: '#0891b2', brightWhite: '#a8a29e'},
};
const SOLAR = {black: '#073642', red: '#dc322f', green: '#859900', yellow: '#b58900', blue: '#268bd2', magenta: '#d33682',
               cyan: '#2aa198', white: '#eee8d5', brightBlack: '#002b36', brightRed: '#cb4b16', brightGreen: '#586e75',
               brightYellow: '#657b83', brightBlue: '#839496', brightMagenta: '#6c71c4', brightCyan: '#93a1a1', brightWhite: '#fdf6e3'};
TERM_THEMES['solarized-dark'] = {...SOLAR, background: '#002b36', foreground: '#839496', cursor: '#93a1a1', selectionBackground: '#073642'};
TERM_THEMES['solarized-light'] = {...SOLAR, background: '#fdf6e3', foreground: '#657b83', cursor: '#586e75', selectionBackground: '#eee8d5'};
const TO = Object.assign({font: 'JetBrainsMono NF', size: 13, theme: 'auto'},
                         JSON.parse(localStorage.getItem('termOpts') || '{}'));
const TO_DEFAULT = {theme: 'auto', font: 'JetBrainsMono NF', size: 13, fontWeight: 'normal', lineHeight: 1, letterSpacing: 0,
                    cursorStyle: 'block', cursorWidth: 1, cursorBlink: true, scrollbar: true, scrollback: 10000, optMeta: false, contrast: 1};
for (const [k, v] of Object.entries(TO_DEFAULT)) if (!(k in TO)) TO[k] = v;
function termOpts() {
  const theme = TERM_THEMES[TO.theme === 'auto' ? (pageDark() ? 'dark' : 'light') : TO.theme] || TERM_THEMES.dark;
  document.body.style.setProperty('--tbg', theme.background);
  document.body.classList.toggle('nosb', !TO.scrollbar);
  return {theme, fontFamily: (TO.font || 'JetBrainsMono NF') + ', "JetBrainsMono NF", ui-monospace, monospace', fontSize: TO.size || 13,
          fontWeight: TO.fontWeight, lineHeight: TO.lineHeight || 1, letterSpacing: TO.letterSpacing,
          cursorStyle: TO.cursorStyle, cursorWidth: TO.cursorWidth || 1, cursorBlink: TO.cursorBlink, scrollback: TO.scrollback,
          macOptionIsMeta: TO.optMeta, minimumContrastRatio: TO.contrast || 1};
}
function applyTermOpts() {
  const o = termOpts();
  for (const t of Object.values(terms)) Object.assign(t.term.options, o);
  const t = terms[active]; if (t) t.fit.fit();
}
hooks.theme.push(applyTermOpts);
const opt = vs => vs.map(v => '<option>' + v + '</option>').join('');
const TS_FIELDS = [  // [key, label, input]; data-k is added to the input
  ['theme', 'Theme', '<select>' + opt(Object.keys(TERM_THEMES).concat('auto')) + '</select>'],
  ['font', 'Font', '<select></select>'],  // filled by fontOptions()
  ['size', 'Font size', '<input type=number min=8 max=32>'],
  ['fontWeight', 'Font weight', '<select>' + opt(['normal', 300, 500, 600, 'bold']) + '</select>'],
  ['lineHeight', 'Line height', '<input type=number min=1 max=2 step=0.05>'],
  ['letterSpacing', 'Letter spacing', '<input type=number min=-2 max=5 step=0.5>'],
  ['cursorStyle', 'Cursor', '<select>' + opt(['block', 'underline', 'bar']) + '</select>'],
  ['cursorWidth', 'Bar cursor width (px)', '<input type=number min=1 max=10>'],
  ['cursorBlink', 'Cursor blinks', '<input type=checkbox>'],
  ['scrollbar', 'Show scrollbar', '<input type=checkbox>'],
  ['scrollback', 'Scrollback lines', '<input type=number min=0 max=100000 step=1000>'],
  ['optMeta', 'Option key as Meta', '<input type=checkbox>'],
  ['contrast', 'Minimum contrast (1 = off)', '<input type=number min=1 max=21 step=0.5>'],
];
hooks.settings.push({title: 'Terminal', about: 'Every terminal tab.', render: d => {  // every terminal tab; kept in localStorage 'termOpts'
  d.innerHTML = TS_FIELDS.map(([k, l, h]) => '<label>' + l + h.replace(/^<(\w+)/, '<$1 data-k=' + k) + '</label>').join('')
    + ('queryLocalFonts' in window ? '<p><button class=btn data-scan title="the browser asks for permission once">Find all installed fonts</button></p>' : '')
    + '<p class=meta>The font list shows monospace fonts found on the computer that runs the browser. '
    + 'tmux tabs keep their own scroll history (mouse wheel), so the scrollbar and scrollback matter only for plain tabs.</p>'
    + '<p><button class=btn data-reset>Reset to defaults</button></p>';
  d.addEventListener('input', e => {
    const el = e.target, k = el.dataset.k;
    if (!k || (el.type === 'number' && el.value === '')) return;
    TO[k] = el.type === 'checkbox' ? el.checked : el.type === 'number' ? +el.value : el.value;
    localStorage.setItem('termOpts', JSON.stringify(TO)); applyTermOpts();
  });
  d.querySelector('[data-reset]').onclick = () => {
    Object.assign(TO, TO_DEFAULT); localStorage.removeItem('termOpts'); applyTermOpts(); fillTS(d);
  };
  const scan = d.querySelector('[data-scan]');
  if (scan) scan.onclick = async () => {
    try {
      const fams = [...new Set((await queryLocalFonts()).map(f => f.family))].filter(isMono);
      localStorage.setItem('fontsFound', JSON.stringify(fams)); fillTS(d);
      scan.textContent = fams.length + ' monospace fonts found';
    } catch (e) { scan.textContent = 'not allowed: ' + e.message; }
  };
  fillTS(d);
}});
// The browser cannot list fonts without permission, so test known monospace fonts by measuring text:
// installed = draws differently from the fallback; monospace = 'i' and 'W' have the same width.
// Served from tools/vendor/fonts, so every browser has them.
const BAKED = ['JetBrainsMono NF', 'Hack NF'];
const MONO_FONTS = ['SF Mono', 'Menlo', 'Monaco', 'Courier New', 'Andale Mono', 'PT Mono', 'JetBrains Mono', 'JetBrainsMono Nerd Font',
  'Hack', 'Hack Nerd Font', 'Fira Code', 'Fira Mono', 'FiraCode Nerd Font', 'Cascadia Code', 'Cascadia Mono', 'Source Code Pro',
  'IBM Plex Mono', 'Roboto Mono', 'Ubuntu Mono', 'DejaVu Sans Mono', 'Liberation Mono', 'Noto Sans Mono', 'Inconsolata', 'Consolas',
  'Lucida Console', 'Victor Mono', 'Iosevka', 'Iosevka Term', 'Monaspace Neon', 'Monaspace Argon', 'Geist Mono', 'Berkeley Mono',
  'Comic Mono', 'Anonymous Pro', 'Space Mono', 'Droid Sans Mono', 'MesloLGS NF', 'MesloLGS Nerd Font', 'Meslo LG S', 'Input Mono',
  'Operator Mono', 'Intel One Mono', 'Commit Mono', 'Maple Mono', 'Fantasque Sans Mono', 'Hasklig', 'Overpass Mono', 'Red Hat Mono',
  'Martian Mono', '0xProto', 'Lilex', 'Monoid', 'Go Mono', 'Azeret Mono', 'Sarasa Mono SC', 'Terminus'];
const fontCtx = document.createElement('canvas').getContext('2d');
function textWidth(font, text) { fontCtx.font = '32px ' + font; return fontCtx.measureText(text).width; }
function isMono(name) { const f = `"${name}", serif`; return textWidth(f, 'iiiiiiiiii') === textWidth(f, 'WWWWWWWWWW'); }
function installed(name) {
  const t = 'mmmmmmmmmmlli10OQW@';
  return ['serif', 'sans-serif'].some(b => textWidth(`"${name}", ${b}`, t) !== textWidth(b, t));
}
let fontsSeen = null;
function fontOptions() {
  fontsSeen = fontsSeen || MONO_FONTS.filter(f => installed(f) && isMono(f));
  const found = [...new Set([...BAKED, ...fontsSeen, ...JSON.parse(localStorage.getItem('fontsFound') || '[]')])].sort((a, b) => a.localeCompare(b));
  found.unshift('ui-monospace');  // the system font (SF Mono on a Mac); browsers hide it by name
  const all = found.includes(TO.font) ? found : [TO.font, ...found];
  return all.map(f => `<option value="${esc(f)}">${f === 'ui-monospace' ? 'System monospace'
    : esc(f) + (found.includes(f) ? '' : ' (not found)')}</option>`).join('');
}
// xterm measures the cell size once; measure again when a web font arrives (a real fontFamily change forces it).
document.fonts.addEventListener('loadingdone', () => {
  for (const t of Object.values(terms)) t.term.options.fontFamily = 'monospace';
  applyTermOpts();
});
for (const f of BAKED) for (const w of [400, 700]) document.fonts.load(`${w} 13px "${f}"`);
function fillTS(d) {
  d.querySelector('[data-k=font]').innerHTML = fontOptions();
  for (const el of d.querySelectorAll('[data-k]')) el[el.type === 'checkbox' ? 'checked' : 'value'] = TO[el.dataset.k];
}
function tabLabel(t) {  // the user's name, else the command in front (shell tabs), else the tab's title
  const ag = AGENTS[t.agent];
  return t.name || (!t.tag && (!ag || (t.cmd && !ag.commands.includes(t.cmd))) && t.cmd) || t.title;
}
hooks.tabmenu.push(id => terms[id] ? [['rename', 'Rename…', () => {
  ask({title: 'Rename tab', body: 'Empty = automatic', text: true, value: tabLabel(terms[id]), ok: 'Save'})
    .then(n => { if (n !== null) post('/term/rename', {id: +id, name: n}).then(handle); });
}]] : []);
// Tab status comes from the server ('status' event, read from the tmux screen); the topic from the window title.
function tabInfo(t) {
  // A tab is a shell tab unless its agent's process is in front: label = command, line 2 = folder, no status.
  const ag = AGENTS[t.agent], shell = !ag || (!!t.cmd && !ag.commands.includes(t.cmd)), st = t.done ? 'exited' : t.ask ? 'asks you' : t.bell ? 'needs you' : t.busy ? 'working'
    : t.shells || t.subagents ? 'waiting on ' + [[t.subagents, 'agent'], [t.shells, 'shell']].filter(([n]) => n).map(([n, w]) => `${n} ${w}${n > 1 ? 's' : ''}`).join(', ') : 'idle';
  t.tab.classList.toggle('shell', shell);
  const kind = t.tag ? t.tag.split(':')[0] : shell ? 'shell' : t.agent;  // the agent's own icon and color; t.badge (set by extensions, e.g. PR) marks the tab
  if (t.tab.dataset.kind !== kind) {
    t.tab.dataset.kind = kind; t.tab.querySelector('.ticon path').setAttribute('d', TAB_ICONS[kind] || SPARK);
    t.tab.querySelector('.ticon').style.color = shell ? '' : ag.color || '';
  }
  t.tab.querySelector('.tbadge').textContent = t.badge || '';
  t.tab.classList.toggle('busy', !t.done && !shell && !t.ask && (t.busy || t.shells > 0 || t.subagents > 0));
  t.tab.classList.toggle('bell', !t.done && (t.bell || t.ask));
  t.tab.querySelector('.tl').textContent = tabLabel(t);
  t.tab.querySelector('.sub').textContent = t.done ? 'exited' : t.tag ? t.tag.replace(':', ' · ') : shell ? t.path : st;
  t.tab.title = (ag ? ag.label + ' · ' : '') + t.cwd + (t.topic ? '\n' + t.topic : '');
  updateHealth(); favicon();
}
// Browser tab icon: the dashboard's grid, with a small badge for the page's state:
// blue dot = a tab needs you, orange ring = a tab works, none = all idle.
const favLink = Object.assign(document.createElement('link'), {rel: 'icon'}); document.head.append(favLink);
function favicon() {
  const badge = document.querySelector('#tabs .tab.bell') ? '<circle cx="20" cy="20" r="9" fill="#3b82f6"/>'
    : document.querySelector('#tabs .tab.busy') ? '<path d="M20 12.5a7.5 7.5 0 1 1-7.5 7.5" fill="none" stroke="#f59e0b" stroke-width="4" stroke-linecap="round"/>'
    : '';
  const href = 'data:image/svg+xml,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" rx="7" fill="#27272a"/>'
    + '<path transform="translate(1.6 1.6) scale(1.2)" d="M3 3h7v9H3zM14 3h7v5h-7zM14 12h7v9h-7zM3 16h7v5H3z" fill="none" stroke="#e4e4e7" stroke-width="1.8" stroke-linejoin="round"/>'
    + (badge && '<circle cx="20" cy="20" r="12" fill="#18181b"/>' + badge) + '</svg>');
  if (favLink.href !== href) favLink.href = href;
}
favicon();
// This page's id: the page in use owns a terminal (its size wins, only its automatic replies are sent).
const CID = Math.random().toString(36).slice(2);
function claim(t, id) {
  t.fit.fit();  // posts a resize if the size changed; post anyway so ownership moves even at the same size
  post('/term/resize', {id: +id, cols: t.term.cols, rows: t.term.rows, cid: CID});
}
// Modes tmux sets on the outer terminal only when a client attaches (alt screen, cursor keys, keypad,
// bracketed paste, mouse); refresh-client does not resend them. A new or reset xterm needs them again,
// else a paste arrives without its markers and each newline is an Enter.
const TMUX_MODES = '\x1b[?1049h\x1b[?1h\x1b=\x1b[?2004h\x1b[?1000h\x1b[?1002h\x1b[?1006h';
function addTerm(m) {
  if (terms[m.id]) {  // reconnect: no replay, the server repaints on redraw
    const o = terms[m.id];
    o.term.reset(); if (m.tmux) o.term.write(TMUX_MODES); o.done = false; o.tab.classList.remove('done'); tabInfo(o);
    if (active === String(m.id)) show(active);
    return;
  }
  const el = document.createElement('div');
  el.className = 'term'; el.hidden = true; $('#terms').append(el);
  const tx = document.createElement('div'); tx.className = 'tx'; el.append(tx);
  const term = new Terminal({scrollback: 10000, cursorBlink: true, macOptionClickForcesSelection: true, allowProposedApi: true, ...termOpts()});
  const fit = new FitAddon.FitAddon();
  term.loadAddon(fit); term.open(tx); if (m.tmux) term.write(TMUX_MODES);
  // OSC 52: tmux copies reach the system clipboard. tmux sends an empty selection field, which the default provider drops.
  term.loadAddon(new ClipboardAddon.ClipboardAddon(undefined, {readText: () => '', writeText: (_, s) => navigator.clipboard.writeText(s)}));
  term.loadAddon(new Unicode11Addon.Unicode11Addon()); term.unicode.activeVersion = '11';  // emoji widths as tmux counts them
  try {  // GPU renderer; browsers cap WebGL contexts, so a tab that loses its context falls back to the DOM renderer
    const gl = new WebglAddon.WebglAddon(); gl.onContextLoss(() => gl.dispose()); term.loadAddon(gl);
  } catch {}
  let selTimer;  // copy once the selection settles, not on every mouse move of a drag
  term.onSelectionChange(() => { clearTimeout(selTimer); selTimer = setTimeout(() => { if (term.hasSelection()) navigator.clipboard.writeText(term.getSelection()).catch(() => {}); }, 150); });
  const t = {term, fit, el, title: m.title, done: false,
             cwd: m.cwd, topic: '', busy: false, bell: false, agent: m.agent || '', tag: m.tag || '', name: '', pend: '', sending: false};
  term.onTitleChange(s => { t.topic = s.replace(/^[\u2800-\u28ff✳✢✶✻✽·*]\s*/, ''); tabInfo(t); });
  term.onBell(() => { if (active !== String(m.id) && !t.busy && !t.shells && !t.subagents) { t.bell = true; tabInfo(t); } });  // while it works, the status change reports the finish
  // One POST at a time, in order; what comes in meanwhile goes out together in the next one. A mouse drag sends a report
  // per move: one POST each queued up behind the browser's connection limit and froze the tab until they drained.
  const flush = () => { const d = t.pend; t.pend = ''; t.sending = true;
    post('/term/input', {id: m.id, data: d, cid: CID}).finally(() => { t.sending = false; if (t.pend) flush(); }); };
  const send = d => { t.pend += d; if (!t.sending) flush(); };
  term.onData(send);
  term.attachCustomKeyEventHandler(e => {  // Shift+Enter = Meta+Enter (ESC CR): a new line in Claude Code (and most agent TUIs)
    if (e.ctrlKey && e.shiftKey && !e.metaKey && (e.code === 'KeyV' || e.code === 'KeyC')) {  // as on Linux
      // V: skip xterm, the browser's own paste event reaches xterm. C: copy the selection, not the devtools shortcut.
      if (e.code === 'KeyC') { e.preventDefault(); if (e.type === 'keydown' && term.hasSelection()) navigator.clipboard.writeText(term.getSelection()).catch(() => {}); }
      return false;
    }
    if (!IS_MAC && e.altKey && !e.ctrlKey && !e.metaKey && /^Digit[1-9]$/.test(e.code)) return false;  // Alt+N: the browser's tab N
    if (e.key !== 'Enter' || !e.shiftKey) return true;
    if (e.type === 'keydown') send('\x1b\r');
    return false;
  });
  // One PTY, many pages: the page in use sets the size (fit on focus, show, window resize); the others draw at it.
  term.onResize(s => { if (!t.remote) post('/term/resize', {id: m.id, cols: s.cols, rows: s.rows, cid: CID}); });
  term.textarea.addEventListener('focus', () => claim(t, m.id));
  const tab = document.createElement('button');
  tab.className = 'tab'; tab.dataset.id = m.id; tab.dataset.type = m.tag ? m.tag.split(':')[0] : m.agent ? 'agent' : 'shell';  // its tab bar section
  tab.innerHTML = '<span class=tic><svg class=ticon viewBox="0 0 24 24"><path/></svg><span class=spin></span><span class=dot></span></span>'
                  + '<span class=tt><span class=tl1><span class=tbadge></span><span class=tl>' + esc(m.title) + '</span></span><span class=sub></span></span>'
                  + '<span class=x title="stop and close"><i class="i i-x"></i></span>';
  tab.draggable = true;
  t.tab = tab; terms[m.id] = t;
  t.close = (anchor, tab) => t.done ? post('/term/close', {id: +m.id}) : confirmClose(anchor, tab, () => post('/term/close', {id: +m.id}));
  for (const f of hooks.termAdd) f(t, m);
  tabInfo(t); renderTabs();
  if (String(want) === String(m.id)) { want = null; show(m.id); }
}
es.addEventListener('term', e => addTerm(JSON.parse(e.data)));
es.addEventListener('size', e => {  // another page resized this terminal
  const m = JSON.parse(e.data), t = terms[m.id];
  if (!t || (t.term.cols === m.cols && t.term.rows === m.rows)) return;
  t.remote = true; t.term.resize(m.cols, m.rows); t.remote = false;
});
addEventListener('focus', () => { const t = terms[active]; if (t) claim(t, active); });
es.addEventListener('status', e => {
  const m = JSON.parse(e.data), t = terms[m.id];
  if (!t) return;
  const away = active !== String(m.id) || document.hidden, done = m.st === 'idle' && !m.shells && !m.subagents;  // idle with shells or subagents running still waits
  if (t.busy && done && active !== String(m.id)) t.bell = true;  // finished while you looked elsewhere
  if (away && m.st === 'ask' && !t.ask) notify(m.id, 'asks you');
  else if (away && t.busy && done) notify(m.id, 'finished');
  if (m.st === 'busy' || m.st === 'ask') t.bell = false;  // back at work, or the ask state shows it
  t.busy = m.st === 'busy'; t.ask = m.st === 'ask'; t.shells = m.shells || 0; t.subagents = m.subagents || 0; t.cmd = m.cmd; t.path = m.path; t.name = m.name || ''; tabInfo(t);
});
// In-page popup, one per tab; hides 5 s after the page is visible, or on click, close or tab shown. Click opens the tab.
function notify(id, what) {
  const t = terms[id];
  $('#toasts').querySelector(`[data-tab="${id}"]`)?.remove();
  const el = toast({kind: what === 'asks you' ? 'warn' : 'notice', title: `${AGENTS[t.agent]?.label || 'Agent'} ${what}: ${t.title}`, body: t.topic || t.cwd});
  el.dataset.tab = id; el.style.cursor = 'pointer'; el.title = 'Open this tab';
  el.addEventListener('click', e => { if (!e.target.closest('.x')) { el.remove(); show(String(id)); } });
  const hide = () => setTimeout(() => { el.classList.add('fade'); setTimeout(() => el.remove(), 600); }, 5000);
  if (!document.hidden) hide();
  else document.addEventListener('visibilitychange', hide, {once: true});  // count only once you can see it
}
es.addEventListener('out', e => {
  const m = JSON.parse(e.data), t = terms[m.id];
  if (t) t.term.write(Uint8Array.from(atob(m.b64), c => c.charCodeAt(0)));
});
es.addEventListener('exit', e => {
  const m = JSON.parse(e.data), t = terms[m.id];
  if (!t) return;
  t.done = true; t.tab.classList.add('done'); tabInfo(t);
  t.term.write('\r\n\x1b[90m[exited with code ' + m.code + ']\x1b[0m\r\n');
});
es.addEventListener('closed', e => {
  const id = String(JSON.parse(e.data).id), t = terms[id];
  if (!t) return;
  t.term.dispose(); t.el.remove(); t.tab.remove(); delete terms[id]; favicon();
  TS.order = TS.order.filter(i => i !== id); TS.pin = TS.pin.filter(i => i !== id); delete TS.grp[id]; saveTabs();
  if (active === id) show('dash');
});
"""
