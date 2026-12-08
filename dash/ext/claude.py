"""Claude Code: the agent for terminal tabs, its MCP servers block, and agent sessions running outside the dashboard."""

import contextlib
import json
import os
import re
import signal
import sys
import time
from pathlib import Path

from dash.core import AGENTS, ROOT, Agent, Source, Target, ago, cached, conf, esc, run, toast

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
    shells=r"/\.claude/shell-snapshots/",  # each Bash/Monitor tool command: bash -c 'source <snapshot> ...'
    subagents=CONF.get("subagents", r"^(?:  |❯ )[●◯] \S+  \S"),  # list under the prompt: "  ◯ general-purpose  Sleep test agent ..." (❯ = selected); not "  ● main"
    icon="M12 2v20M2 12h20M4.9 4.9l14.2 14.2M19.1 4.9L4.9 19.1",
    color="#d97757",
)
def mcp_html() -> str:
    """Health of MCP servers from `claude mcp list`: connected ones first, the rest folded."""
    _, raw = run(["claude", "mcp", "list"], ROOT, timeout=90)
    good, other = [], []
    for l in raw.splitlines():
        m = re.match(r"^(.+?): (\S+) - (.+)$", l)
        if m:
            name = m[1].removeprefix("claude.ai ")
            (good if "Connected" in m[3] else other).append(
                f"<span class='badge {'ok' if 'Connected' in m[3] else 'dim'}' title='{esc(m[3])}'>{esc(name)}</span>"
            )
    if not good and not other:
        return f"<pre class=err>{esc(raw)}</pre>"
    rest = f"<details><summary class=meta>{len(other)} not connected</summary>{''.join(other)}</details>"
    return "".join(good) + (rest if other else "")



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
    return {int(p): n for p, n in re.findall(r"^p(\d+)\n(?:[^n].*\n)*n(.*)$", raw, re.M)}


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


def stop_outside(sid: str) -> dict:
    """Stop an outside session's process (TERM, wait up to 5 s) so it can be resumed here."""
    d = next((x for x in outside() if x["sid"] == sid), None)
    if not d:
        return toast("err", "Session not found", "It ended, or it is already in a tab of a dashboard.")
    pid = d["pid"]
    os.kill(pid, signal.SIGTERM)
    for _ in range(50):
        time.sleep(0.1)
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            MOVED[sid] = (d["cwd"], d["name"], d["args"])
            return {"ok": True}
    return toast("err", "Session did not stop", f"pid {pid} still runs; close it in its terminal and try again.")


def resume_target(sid: str) -> Target:
    """A stopped outside session: its folder, name and resume args."""
    if sid not in MOVED:
        raise ValueError(f"unknown session: {sid}")
    cwd, name, args = MOVED.pop(sid)
    return Target(Path(cwd), name, args=args)


SOURCES = {
    "mcp": Source("MCP servers", lambda o: {"html": cached("mcp", mcp_html, o["fresh"])}, "html", "dash", 6, 4, every=300, order=50,
                  about="claude mcp list"),
}
TARGETS = {"claude-session": resume_target}
GET = {"/claude/outside": outside_json}
POST = {"/claude/stop": lambda q: stop_outside(str(q.get("sid", "")))}
# Footer of the left tab bar (dark like the bar, white with the White page theme).
CSS = """
#outs{position:fixed;left:0;bottom:0;width:var(--tw,220px);z-index:5;background:#0f172a;border-top:1px solid #1e293b;border-right:1px solid #1e293b;font-size:12px}
body.has-outs #tabs{padding-bottom:46px}
#outs .otog{width:100%;display:flex;align-items:center;gap:6px;background:none;border:0;color:#94a3b8;font:inherit;padding:10px 14px;cursor:pointer;text-align:left}
#outs .otog:hover{color:#e2e8f0}#outs .otog .i{width:12px;height:12px;margin-left:auto;transition:transform .15s}#outs.open .otog .i{transform:rotate(-90deg)}
#outs .ol{max-height:50vh;overflow:auto;padding:6px 6px 4px;border-bottom:1px solid #1e293b}
#outs .orow{display:flex;align-items:center;gap:8px;padding:5px 6px;border-radius:6px}#outs .orow:hover{background:#1e293b}
#outs .ot{flex:1;min-width:0;display:flex;flex-direction:column}#outs .tl,#outs .os{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#outs .tl{color:#e2e8f0}#outs .os{color:#64748b;font-size:11px}
#outs .odot{flex:none;width:7px;height:7px;border-radius:50%;background:#475569}#outs .odot.busy{background:#f59e0b}
#outs .mv{flex:none;font:inherit;font-size:11px;padding:2px 8px;border-radius:6px;border:1px solid #334155;background:#1e293b;color:#cbd5e1;cursor:pointer}
#outs .mv:hover{border-color:#6366f1;color:#fff}#outs .mv:disabled{opacity:.6;cursor:default}
body.white #outs,body.white #outs .ol{background:var(--n50);border-color:var(--n200)}body.white #outs .otog{color:var(--n500)}
body.white #outs .otog:hover,body.white #outs .tl{color:var(--n900)}body.white #outs .orow:hover{background:var(--n100)}
body.white #outs .mv{background:var(--surface);border-color:var(--n200);color:var(--n700)}body.white #outs .mv:hover{color:var(--n900)}"""
JS = r"""
// Agent sessions running outside any dashboard: a count at the bottom of the tab bar; click to list them.
// Move = stop it there and resume it here in a new tab.
const outs = {open: false, list: [], key: ''};
const outsEl = document.createElement('div'); outsEl.id = 'outs'; outsEl.hidden = true; document.body.append(outsEl);
function renderOuts() {
  const n = outs.list.length;
  if (!n) outs.open = false;
  outsEl.hidden = !n; outsEl.classList.toggle('open', outs.open); document.body.classList.toggle('has-outs', !!n);
  outsEl.innerHTML = (outs.open ? '<div class=ol>' + outs.list.map(s => `<div class=orow title="${esc(s.cwd)}"><span class="odot ${esc(s.status)}"></span>`
      + `<span class=ot><span class=tl>${esc(s.name)}</span><span class=os>${esc(AGENTS[s.agent]?.label || s.agent)} · ${esc(s.cwd)}${s.status === '?' ? '' : ' · ' + esc(s.status)} · started ${esc(s.started)}</span></span>`
      + `<button class=mv data-sid="${esc(s.sid)}" data-agent="${esc(s.agent)}" data-busy="${s.status === 'busy' ? 1 : 0}" title="stop it there and resume it in a tab here">Move</button></div>`).join('') + '</div>' : '')
    + `<button class=otog title="agent sessions not in a dashboard tab">${n} outside session${n === 1 ? '' : 's'}<i class="i i-chev"></i></button>`;
}
async function loadOuts() {
  try { outs.list = await (await fetch('/claude/outside')).json(); } catch (e) { return; }
  const key = JSON.stringify(outs.list.map(s => [s.sid, s.name, s.status, s.started]));
  if (key !== outs.key) { outs.key = key; renderOuts(); }  // no repaint while nothing changed (keeps a pending Move)
}
loadOuts(); setInterval(loadOuts, 5000);
outsEl.addEventListener('click', e => {
  e.stopPropagation();  // the document click handler would close the confirm popover at once
  if (e.target.closest('.otog')) { outs.open = !outs.open; renderOuts(); return; }
  const b = e.target.closest('.mv'); if (!b) return;
  const go = async () => {
    b.disabled = true; b.textContent = 'moving…';
    const r = await post('/claude/stop', {sid: b.dataset.sid});
    if (r.ok) await handle(await post('/agent', {kind: 'claude-session', name: b.dataset.sid, agent: b.dataset.agent}));
    else handle(r);
    outs.key = ''; loadOuts();
  };
  if (b.dataset.busy === '1') confirmClose(b, b.closest('.orow'), go); else go();
});
"""
