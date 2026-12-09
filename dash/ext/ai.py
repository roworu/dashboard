"""AI agent: a Settings section that picks the agent for all AI actions and shows each agent's state.
Claude: the logged-in account. Other agents use a local OpenAI-compatible model server at http://127.0.0.1:<port>/v1,
always as model `local-model`. The server is a command and its arguments (presets per os in `[ai]`): the section edits,
starts and stops it, with its output in a terminal inside the section; a change restarts it. Agent tabs started here get
the server as their provider, with the context from the arguments (pi: templates/pi-dashboard.ts). Needs `terminals` and `settings`."""

import json
import os
import re
import shlex
import shutil
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from concurrent.futures import ThreadPoolExecutor

from dash.core import AGENTS, ROOT, TOOLS, Source, agent, cached, conf, esc, run, set_setting, setting, toast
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
        for _ in range(60):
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
    terminals.spawn("local model", ROOT, [os.path.expanduser(s["cmd"]), *args], name="local model", tag=TAG)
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


def mcp_html(fresh: bool = False) -> str:
    """MCP servers of each agent: a row per agent, connected ones first, the rest folded. The agents are asked at once (each CLI is slow)."""
    ags = [a for a in AGENTS.values() if a.mcp and installed(a.name)]
    if not ags:
        return "<p class=meta>No installed agent lists MCP servers.</p>"
    with ThreadPoolExecutor(len(ags)) as ex:
        res = list(ex.map(lambda a: cached(f"mcp:{a.name}", a.mcp, fresh), ags))
    rows = []
    for a, servers in zip(ags, res):
        if isinstance(servers, str):
            body = f"<pre class=err>{esc(servers)}</pre>"
        elif not servers:
            body = "<span class=meta>none</span>"
        else:
            badge = lambda s: f"<span class='badge {'ok' if s['ok'] else 'dim'}' title='{esc(s['detail'])}'>{esc(s['name'])}</span>"
            other = [badge(s) for s in servers if not s["ok"]]
            body = "".join(badge(s) for s in servers if s["ok"]) + (
                f"<details><summary class=meta>{len(other)} not connected</summary>{''.join(other)}</details>" if other else "")
        rows.append(f"<div class=mcpag><b>{esc(a.label)}</b><div>{body}</div></div>")
    return "".join(rows)


SOURCES = {
    "mcp": Source("MCP servers", lambda o: {"html": mcp_html(o["fresh"])}, "html", "dash", 6, 4, every=300, order=50,
                  about="MCP servers of each agent (claude mcp list, pi mcp list)"),
}
GET = {"/ai/status": status}
POST = {"/ai/start": lambda q: start_server(), "/ai/stop": lambda q: stop(), "/ai/settings": save, "/ai/reset": lambda q: reset(), "/ai/agent": lambda q: use(str(q.get("agent", ""))),
        "/ai/mcp": lambda q: mcp_set(str(q.get("agent", "")), bool(q.get("on"))), "/ai/presets": save_presets, "/ai/pi": save_pi}
HTML = ("<p class=meta>Used by the Ask box, the task and page buttons, and new agent tabs. Pick one to use it; its settings open below.</p>"
        "<div class=aiags id=aiagents></div><div class=aipanel id=aipanel hidden><h3 id=aiph></h3>"
        "<label class=aimcp><span>Dashboard tools<small class=meta id=aimcpt></small></span><input type=checkbox id=aimcp></label>"
        "<div id=aiacct hidden><h4>Account</h4><div id=aiacctbody></div></div>"
        "<div id=aisrv hidden><h4>Local model server</h4><div class=aibar>"
        "<span class=aidot id=aidot></span><b id=aistate>…</b><span class=meta id=aihint></span><span class=grow></span>"
        "<button class='btn primary' id=aistart onclick=\"aiAct('/ai/start')\">Start</button>"
        "<button class=btn id=aistop onclick=\"aiAct('/ai/stop')\">Stop</button></div>"
        "<ul class='kv aikv' id=aisrvkv></ul>"
        "<form id=aiform class=aiform onsubmit='return false'></form><details id=aipre><summary class=meta>Edit presets</summary><div></div></details>"
        "<details id=aiout><summary class=meta>Server output</summary>"
        "<div id=aiterm><p class=meta>The output shows here once the server runs from this dashboard.</p></div></details></div>"
        "<div id=aipi hidden><h4>pi options</h4><div></div></div></div>")

CSS = """
.mcpag{display:grid;grid-template-columns:70px 1fr;gap:8px;padding:4px 0}.mcpag+.mcpag{border-top:1px solid #e2e8f033}.mcpag>b{font-size:12px}
#aiprov h4{margin:16px 0 6px;font-size:12px;font-weight:600;color:#64748b}#aiprov>p.meta{margin:0 0 8px}
.aibar{display:flex;align-items:center;gap:8px;flex-wrap:wrap}.aibar .grow{flex:1}
.aidot{flex:none;width:8px;height:8px;border-radius:50%;background:#9ca3af}.aidot.on{background:#22c55e}.aidot.mid{background:#f59e0b}.aidot.bad{background:#ef4444}
.aiags{display:flex;gap:10px;flex-wrap:wrap}
.aiag{display:flex;align-items:center;gap:10px;min-width:220px;padding:10px 14px;border:1px solid #e2e8f0;border-radius:12px;background:#fff;font:inherit;text-align:left;cursor:pointer;transition:border-color .15s,box-shadow .15s}
.aiag:hover:not(:disabled){border-color:#a5b4fc}.aiag:disabled{opacity:.45;cursor:default}
.aiag.on{border-color:#6366f1;box-shadow:0 0 0 2px #6366f133}
.aiag .agi{flex:none;width:34px;height:34px;border-radius:9px;display:grid;place-items:center;background:color-mix(in srgb,var(--c) 14%,transparent)}
.aiag svg{width:20px;height:20px;fill:none;stroke:var(--c);stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
.aiag .tt{display:flex;flex-direction:column;gap:1px;flex:1;min-width:0}.aiag b{font-size:13px}.aiag .i-check{color:#6366f1;width:16px;height:16px}
.aiag .ast{display:flex;align-items:center;gap:5px;font-size:12px}.aiag .ast .aidot{width:7px;height:7px}
.aiag .sub{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:220px}
.aipanel{margin-top:12px;padding:12px 16px 14px;border:1px solid color-mix(in srgb,var(--c) 45%,transparent);border-radius:12px;background:color-mix(in srgb,var(--c) 4%,transparent)}
.aipanel h3{margin:0 0 10px;font-size:14px}.aipanel h4:first-of-type{margin-top:14px}
#aiprov .aimcp{border-top:0;padding-top:0}
#aiprov .aikv{margin:8px 0 0}#aiprov .aisum{margin:4px 0 0 16px;line-height:1.5}
#aiprov details{margin-top:8px}#aiprov summary{cursor:pointer;font-size:12px}
.aiform{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:8px 16px;margin-top:8px}.aiform details{grid-column:1/-1;margin:0}
.aiform details>label{margin-top:6px}
#aiprov .aiform label{display:flex;flex-direction:column;gap:3px;font-size:12px;color:#64748b;border:0;padding:0;min-height:0;justify-content:flex-start;align-items:stretch}
.aiform .wide{grid-column:1/-1}
#aiprov :is(input:not([type=checkbox]),select){width:auto;font:inherit;font-size:13px;padding:4px 8px;border:1px solid #e2e8f0;border-radius:8px;background:inherit;color:inherit}
.aiform .row{grid-column:1/-1;display:flex;gap:8px}
#aiterm{height:320px;display:flex;border-radius:8px;overflow:hidden;margin:8px 0}#aiterm .term{flex:1;height:auto}
.aipt{width:100%;table-layout:fixed;border-collapse:collapse;margin:6px 0}.aipt th{text-align:left;font-size:11.5px;font-weight:500;color:#64748b;padding:0 4px 2px}
.aipt td{padding:2px 4px}.aipt th:last-child{width:28px}#aiprov .aipt input{width:100%;box-sizing:border-box}.aipt th:nth-child(1){width:22%}.aipt th:nth-child(2){width:18%}
#aiprov .ailv{display:flex;flex-direction:row;gap:6px;flex-wrap:wrap;margin-top:3px}.aipiform .wide,.aipiform .row{grid-column:1/-1}.ailv button{font:inherit;font-size:12px;padding:3px 10px;border-radius:999px;border:1px solid #e2e8f0;background:none;color:inherit;cursor:pointer}
.ailv button.on{background:#6366f1;border-color:#6366f1;color:#fff}
.aipiform{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:8px 16px}
#aiprov .aipiform label{display:flex;flex-direction:column;gap:3px;font-size:12px;color:#64748b;border:0;padding:0;min-height:0;justify-content:flex-start;align-items:stretch}
.tab.hide{display:none}
@media (prefers-color-scheme:dark){#aiprov :is(input:not([type=checkbox]),select){border-color:#38383b}.aiag{background:#202023;border-color:#38383b;color:#e2e8f0}.aiag.on{border-color:#818cf8}.aiform label,#aiprov h4{color:#94a3b8}}
"""

JS = r"""
// AI agent (first Settings section): agent cards with their state, then the Claude account and the local model server.
// The server terminal is a hidden tab whose element lives in the section (moved in on every Settings visit).
let aiTid = null, aiTimer = null, aiFit, aiD = null;
const aiTerm = () => aiTid != null && terms[aiTid];
const aiOn = () => active === 'settings' && $('#aiagents');
hooks.termAdd.push((t, m) => {
  if (m.tag !== 'ai:server') return;
  t.tab.classList.add('hide'); aiTid = String(m.id);
  if (aiOn()) aiShowTerm();
});
function aiShowTerm() {
  const t = aiTerm(); if (!t || !$('#aiterm')) return;
  $('#aiterm').replaceChildren(t.el); t.el.hidden = false;
  requestAnimationFrame(() => { t.fit.fit(); if (!t.done) post('/term/redraw', {id: +aiTid}); });
}
hooks.settings.unshift({title: 'AI agent', about: 'The agent for the Ask box, task and page buttons and new tabs: its account or its local model server.', render: el => {
  el.id = 'aiprov'; el.innerHTML = AI_HTML; aiD = null;
  el.querySelector('#aimcp').onchange = e => aiAct('/ai/mcp', {agent: e.target.dataset.ag, on: e.target.checked});
  el.querySelector('#aiagents').onclick = e => { const b = e.target.closest('[data-ag]'); if (b && !b.classList.contains('on')) aiAct('/ai/agent', {agent: b.dataset.ag}); };
  new ResizeObserver(() => { clearTimeout(aiFit); aiFit = setTimeout(() => { const t = aiTerm(); if (aiOn() && t) t.fit.fit(); }, 80); }).observe(el.querySelector('#aiterm'));
  queueMicrotask(() => { aiShowTerm(); aiLoad(); });  // once Settings has put the section in the page
}});
hooks.show.push(id => { clearInterval(aiTimer); if (id === 'settings') aiTimer = setInterval(aiLoad, 2000); });
hooks.agentChange.push(() => aiLoad());
function aiAct(path, body) {
  const off = [...document.querySelectorAll('#aiprov .btn, #aiprov .aiag, #aiform input, #aiform select')].filter(b => !b.disabled);
  for (const b of off) b.disabled = true;
  if (path === '/ai/start' || path === '/ai/settings') $('#aiout').open = true;  // show how the start goes
  return post(path, body).then(handle).finally(() => {  // enable them again: a block with unsaved edits is not redrawn
    for (const b of off) b.disabled = false;
    aiD = null; $('#aiagents').dataset.v = ''; aiLoad();
  });
}
const AI_ST = {up: ['on', 'Running'], loading: ['mid', 'Loading the model'], starting: ['mid', 'Starting'], exited: ['bad', 'Stopped with an error'], down: ['', 'Stopped']};
function aiForm(d) {  // built once per server settings change, so typing is not lost to the poll
  const live = d.term && !d.elsewhere && d.state !== 'exited', key = JSON.stringify([d.settings, live, d.presets]);
  if (aiD === key || document.activeElement?.matches('#aiform input, #aiform select')) return;
  const f = $('#aiform'), open = f.querySelector('details')?.open;
  aiD = key;
  const cur = d.presets.findIndex(p => p.cmd === d.settings.cmd && (p.args || '') === d.settings.args);
  const presets = d.presets.map((p, i) => `<option value=${i}${i === cur ? ' selected' : ''}>${esc(p.label)}</option>`).join('');
  f.innerHTML = (presets ? `<label class=wide title="saving${live ? ' restarts the server' : ' applies on the next start'}">Preset<select data-preset>`
      + (cur < 0 ? '<option value="" selected>custom (command and arguments below)</option>' : '') + `${presets}</select></label>` : '')
    + `<details${open || !d.settings.cmd ? ' open' : ''}><summary class=meta>Command and arguments</summary>`
    + `<label class=wide>Command<input name=cmd value="${esc(d.settings.cmd)}" placeholder="llama-server"></label>`
    + `<label class=wide title="serve the model as local-model at ${esc(d.url)}">Arguments`
    + `<input name=args value="${esc(d.settings.args)}" placeholder="-hf repo:quant --alias local-model --port ${d.port} -c 65536"></label>`
    + `<div class=row><button class=btn data-save>Save${live ? ' and restart' : ''}</button>`
    + `<button class=btn data-reset title="back to the first preset">Reset</button></div></details>`;
  f.querySelector('[data-preset]')?.addEventListener('change', e => {
    const p = d.presets[e.target.value]; if (p) aiAct('/ai/settings', {cmd: p.cmd || '', args: p.args || ''});
  });
  f.querySelector('[data-save]').onclick = () => aiAct('/ai/settings', Object.fromEntries(new FormData(f)));
  f.querySelector('[data-reset]').onclick = () => aiAct('/ai/reset');
}
// A block rebuilt from data only when that data changed and nobody is typing in it (data-dirty: unsaved edits).
function aiBlock(el, key, html, bind) {
  if (el.dataset.k === key || el.dataset.dirty || el.contains(document.activeElement)) return;
  el.dataset.k = key; el.innerHTML = html; bind(el);
  el.oninput = el.onclick = e => { if (e.type === 'input' || e.target.closest('[data-dirty-on]')) el.dataset.dirty = 1; };
}
function aiSaveBlock(el, path, body) { delete el.dataset.dirty; el.dataset.k = ''; return aiAct(path, body); }
function aiPresets(d) {  // the presets as rows to edit: name, command, arguments, delete; add the current command; save all
  const el = $('#aipre > div'), row = p => `<tr><td><input data-f=name value="${esc(p.name || '')}" placeholder="${esc(p.label || '')}"></td>`
    + `<td><input data-f=cmd value="${esc(p.cmd || '')}"></td><td><input data-f=args value="${esc(p.args || '')}"></td>`
    + `<td><button class=ib data-del data-dirty-on title="delete this preset">✕</button></td></tr>`;
  aiBlock(el, JSON.stringify(d.presets), `<table class=aipt><thead><tr><th>Name</th><th>Command</th><th>Arguments</th><th></th></tr></thead>`
      + `<tbody>${d.presets.map(row).join('')}</tbody></table>${d.presets.length ? '' : '<p class=meta>No presets.</p>'}`
      + `<div class=row><button class=btn data-add data-dirty-on>+ Add the current command</button><button class='btn primary' data-psave>Save presets</button></div>`, el => {
    el.querySelector('[data-add]').onclick = () => el.querySelector('tbody').insertAdjacentHTML('beforeend', row(d.settings));
    el.querySelector('tbody').addEventListener('click', e => e.target.closest('[data-del]')?.closest('tr').remove());
    el.querySelector('[data-psave]').onclick = () => aiSaveBlock(el, '/ai/presets', {presets: [...el.querySelectorAll('tbody tr')].map(tr =>
      Object.fromEntries([...tr.querySelectorAll('[data-f]')].map(i => [i.dataset.f, i.value])))});
  });
}
function aiPi(d) {  // pi options: thinking levels the model takes, default level, extra arguments
  $('#aipi').hidden = !d.pi || d.agent !== 'pi';
  if (!d.pi) return;
  const el = $('#aipi > div'), po = d.pi;
  aiBlock(el, JSON.stringify(po), `<p class=meta>For new pi tabs on the local model server.</p><div class=aipiform>`
      + `<label class=wide>Thinking levels the model takes <span class=meta>(none picked: pi's own list)</span><span class=ailv>`
      + d.levels.map(l => `<button type=button data-lv=${l} data-dirty-on class="${po.thinking.includes(l) ? 'on' : ''}">${l}</button>`).join('') + '</span></label>'
      + `<label>Default thinking level<select data-pl><option value="">pi's default</option>`
      + d.levels.map(l => `<option${l === po.level ? ' selected' : ''}>${l}</option>`).join('') + '</select></label>'
      + `<label>Extra arguments<input data-pa value="${esc(po.args)}" placeholder="--tools read,bash"></label>`
      + `<div class=row><button class='btn primary' data-pisave>Save pi options</button></div></div>`, el => {
    el.querySelector('.ailv').onclick = e => e.target.closest('[data-lv]')?.classList.toggle('on');
    el.querySelector('[data-pisave]').onclick = () => aiSaveBlock(el, '/ai/pi', {thinking: [...el.querySelectorAll('[data-lv].on')].map(b => b.dataset.lv),
      level: el.querySelector('[data-pl]').value, args: el.querySelector('[data-pa]').value});
  });
}
function aiCardState(a, d) {  // [dot class, state, second line] on an agent's card
  if (!a.installed) return ['', 'not installed', ''];
  if (!a.local) {
    const ac = d.account || {};
    return ac.loggedIn ? ['on', 'ready', ['cloud', ac.subscriptionType && ac.subscriptionType + ' plan'].filter(Boolean).join(' · ')] : ['bad', 'not logged in', 'cloud account'];
  }
  const [lvl, txt] = AI_ST[d.state] || ['', '?'];
  return [lvl, 'server ' + txt.toLowerCase(), ['local', d.model || d.settings?.cmd].filter(Boolean).join(' · ')];
}
function aiLoad() {
  if (!aiOn()) return;
  fetch('/ai/status').then(r => r.json()).then(d => {
    if (!aiOn()) return;
    const cards = d.agents.map(a => {
      const [lvl, st, sub] = aiCardState(a, d);
      return `<button class="aiag${a.name === d.agent ? ' on' : ''}" data-ag="${esc(a.name)}"${a.installed ? '' : ' disabled'}`
        + ` style="--c:${a.color || '#6366f1'}" title="${a.name === d.agent ? 'the agent in use' : 'use ' + esc(a.label)}"><span class=agi><svg viewBox="0 0 24 24"><path d="${a.icon || SPARK}"/></svg></span>`
        + `<span class=tt><b>${esc(a.label)}</b><span class=ast><span class="aidot ${lvl}"></span>${esc(st)}</span>${sub ? `<span class="meta sub">${esc(sub)}</span>` : ''}</span>`
        + `${a.name === d.agent ? '<i class="i i-check"></i>' : ''}</button>`;
    }).join('') || '<span class=meta>no agent extensions</span>';
    if ($('#aiagents').dataset.v !== cards) { $('#aiagents').dataset.v = cards; $('#aiagents').innerHTML = cards; }
    const ac = d.account, locals = d.agents.filter(a => a.local).map(a => a.label), sel = d.agents.find(a => a.name === d.agent);
    $('#aipanel').hidden = !sel;  // the selected agent's settings, in its color
    if (!sel) return;
    $('#aipanel').style.setProperty('--c', sel.color || '#6366f1');
    $('#aiph').textContent = `${sel.label} settings`;
    const ck = $('#aimcp');
    ck.checked = !d.mcp_off.includes(sel.name); ck.disabled = !sel.tools; ck.dataset.ag = sel.name;
    $('#aimcpt').textContent = sel.tools ? `New ${sel.label} tabs get the dashboard's MCP server: tasks and knowledge base pages.` : `${sel.label} cannot get them.`;
    $('#aiacct').hidden = !ac || sel.local; $('#aisrv').hidden = !sel.local;
    if (ac && !sel.local) {
      const when = ac.loginExpiresAt && new Date(ac.loginExpiresAt).toLocaleDateString(undefined, {day: 'numeric', month: 'short', year: 'numeric'});
      const row = (k, v) => v ? `<li><span class=nm>${k}</span><span class=meta>${esc(v)}</span></li>` : '';
      const html = ac.loggedIn
        ? `<div class=aibar><span class="aidot on"></span><b>Logged in</b><span class=meta>${esc(ac.email || '')}</span></div>`
          + `<div class="meta aisum">${[ac.orgName, ac.subscriptionType && ac.subscriptionType + ' plan'].filter(Boolean).map(esc).join(' · ')}`
          + `${when ? `<br>login valid until ${esc(when)}` : ''}</div>`
          + (ac.authMethod || ac.apiProvider ? `<details><summary class=meta>Details</summary><ul class="kv aikv">${row('Login method', ac.authMethod) + row('Provider', ac.apiProvider)}</ul></details>` : '')
        : `<div class=aibar><span class="aidot bad"></span><b>Not logged in</b></div><div class="meta aisum">${esc(ac.error || '')}<br>Run claude in a tab, then /login.</div>`;
      if ($('#aiacctbody').dataset.v !== html) { $('#aiacctbody').dataset.v = html; $('#aiacctbody').innerHTML = html; }
    }
    $('#aipi').hidden = true;
    if (!sel.local) return;
    aiPi(d);
    const run = d.state !== 'down' && d.state !== 'exited', [lvl, txt] = AI_ST[d.state], who = locals.join(' and ') + ' tabs';
    $('#aidot').className = 'aidot ' + lvl;
    $('#aistate').textContent = txt;
    $('#aihint').textContent = !d.ok ? (d.settings.cmd ? `${d.settings.cmd} is not installed` : 'Set a preset or a command below.')
      : d.elsewhere ? 'Started outside this dashboard: stop it there.'
      : d.state === 'up' ? `${who} use it.` : d.state === 'exited' ? 'See the server output.' : run ? 'Wait until it runs.' : `${who} need it.`;
    $('#aistart').textContent = run && !d.elsewhere ? 'Restart' : 'Start';
    $('#aistart').disabled = !d.ok || d.elsewhere;
    $('#aistop').disabled = !run || d.elsewhere;
    const kv = (k, v, t) => v ? `<li title="${esc(t || '')}"><span class=nm>${k}</span><span class=meta>${esc(v)}</span></li>` : '';
    const srv = kv('Model', d.model || d.settings.cmd) + kv('Context', d.ctx && d.ctx.toLocaleString() + ' tokens', 'from -c, --ctx-size or --max-model-len')
      + kv('Address', `127.0.0.1:${d.port} · model id local-model`, d.url) + kv('Serves', d.served.join(', '));
    if ($('#aisrvkv').dataset.v !== srv) { $('#aisrvkv').dataset.v = srv; $('#aisrvkv').innerHTML = srv; }
    aiForm(d);
    aiPresets(d);
  }).catch(() => {});
}
""".replace("AI_HTML", json.dumps(HTML))
