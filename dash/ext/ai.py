"""AI provider: a Settings section that picks the agent for all AI actions.
Claude: the logged-in account. Other agents use a local OpenAI-compatible model server at http://127.0.0.1:<port>/v1,
always as model `local-model`. An engine from `[ai.engines]` serves it (llama-server, vllm, your own script, ...): the
section picks the engine and its fields (model, context, sampling, extra flags), starts and stops it, with its output in
a terminal inside the section; a change restarts it. Agent tabs started here get the server as their provider, with the
model's name and context (opencode: OPENCODE_CONFIG_CONTENT; pi: templates/pi-dashboard.ts). Needs `terminals` and `settings`."""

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

from dash.core import AGENTS, ROOT, TOOLS, agent, cached, conf, run, toast
from dash.ext import terminals

CONF = conf(__name__)
OS = "macos" if sys.platform == "darwin" else "linux"
PORT = int(CONF.get("port", 9932))
MODEL_ID = "local-model"  # the id agents ask for; an engine serves the model under it ({id})
ENGINES: dict[str, dict] = CONF.get("engines", {})  # name -> {cmd, fields, about}
MODELS: list[dict] = CONF.get(OS, [])  # presets: engine and its fields
# Field -> label and hint in the form; a field not listed here shows its name.
LABELS = {
    "model": ("Model", "Hugging Face repo or path, already downloaded"),
    "draft": ("Draft model", "speculative decoding; empty = none"),
    "ctx": ("Context (tokens)", "also the agents' context window"),
    "temp": ("Temperature", ""),
    "top_p": ("Top P", ""),
    "top_k": ("Top K", ""),
    "args": ("Extra flags", "added last, so they override the engine's defaults"),
}
FIELD = re.compile(r"\{(\w+)\}")
BUILTIN = {"port", "id"}  # placeholders that are not fields
# The server is one per machine, so its settings are too (state.json is per workspace).
SETTINGS_FILE = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "dashboard" / "ai.json"
TAG = "ai:server"
ACCOUNT_AGENTS = ("claude",)  # agents with their own cloud account; the rest use the local server
PI_EXT = TOOLS / "templates" / "pi-dashboard.ts"


def fields(engine: str) -> list[str]:
    """Fields an engine takes: its `fields`, else the {placeholders} in its command; model first."""
    e = ENGINES.get(engine, {})
    found = e.get("fields") or [f for a in e.get("cmd", []) for f in FIELD.findall(a)]
    return list(dict.fromkeys(["model", *(f for f in found if f not in BUILTIN)]))


def installed(engine: str) -> bool:
    """True if the engine's program is on PATH (or its path is executable)."""
    cmd = ENGINES.get(engine, {}).get("cmd") or [""]
    exe = shlex.split(cmd[0])[0] if cmd[0].strip() else ""
    return bool(exe and shutil.which(os.path.expanduser(exe)))


def command(s: dict) -> list[str]:
    """The engine's command for settings s: an argument with a blank field is left out; {args} splits into flags."""
    vals = {**s, "port": str(PORT), "id": MODEL_ID}
    out: list[str] = []
    for a in ENGINES[s["engine"]]["cmd"]:
        if any(not vals.get(n, "").strip() for n in FIELD.findall(a)):
            continue
        out += shlex.split(FIELD.sub(lambda m: vals[m[1]] if m[1] == "args" else shlex.quote(vals[m[1]]), a))
    return [os.path.expanduser(out[0]), *out[1:]]


def settings() -> dict:
    """Saved server settings over the first preset: the engine and its fields."""
    try:
        saved = json.loads(SETTINGS_FILE.read_text())
    except (OSError, ValueError):
        saved = {}
    s = {k: str(v) for k, v in ({**(MODELS[0] if MODELS else {}), **saved}).items()}
    s["engine"] = s.get("engine") if s.get("engine") in ENGINES else next(iter(ENGINES), "")
    return s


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
    """The agent, its state, and (for local agents) the server's state and settings, for the AI provider section."""
    ag = agent()
    d = {"agent": ag and ag.name,
         "agents": [{"name": a.name, "label": a.label, "installed": bool(shutil.which(a.name)), "icon": a.icon, "color": a.color,
                     "local": a.name not in ACCOUNT_AGENTS} for a in AGENTS.values()]}
    if ag and ag.name in ACCOUNT_AGENTS:
        return d | {"account": claude_account("fresh" in q)}
    t, (st, served) = server_term(), probe()
    if st == "down" and t:
        st = "exited" if t.code is not None else "starting"
    return d | {
        "state": st, "served": served, "term": t and t.id, "elsewhere": st in ("up", "loading") and not (t and t.code is None),
        "settings": settings(), "presets": MODELS, "url": f"http://127.0.0.1:{PORT}/v1", "os": OS,
        "engines": [{"name": n, "about": e.get("about", ""), "ok": installed(n),
                     "fields": [{"k": k, "label": LABELS.get(k, (k, ""))[0], "hint": LABELS.get(k, (k, ""))[1]} for k in fields(n)]}
                    for n, e in ENGINES.items()],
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
    if not s["engine"]:
        return toast("err", "No engine", "add one to [ai.engines] in the dashboard config")
    if not installed(s["engine"]):
        return toast("err", f"{s['engine']} is not installed", ENGINES[s["engine"]]["cmd"][0])
    if not s.get("model"):
        return toast("err", "No model", f"set one in Settings → AI provider, or add presets to [ai] {OS} in the dashboard config")
    stop()
    if probe()[0] != "down":
        return toast("err", f"Port {PORT} is in use", "a server started outside this dashboard runs there: stop it first")
    # Every field is also an env var, for scripts (ctx -> CTX). /usr/bin/env: ~/.local/bin/env is uv's shell snippet.
    env = [f"{k.upper()}={s.get(k, '')}" for k in fields(s["engine"])] + [f"PORT={PORT}"]
    terminals.spawn("local model", ROOT, ["/usr/bin/env", *env, *command(s)], name="local model", tag=TAG)
    return toast("info", f"Starting {s['model']}", f"{s['engine']}, served as {MODEL_ID} on port {PORT}")


def save(q: dict) -> dict:
    """Save the engine and its fields (blank = the engine's default); restart the server if this dashboard runs it."""
    e = str(q.get("engine", ""))
    if e not in ENGINES:
        return toast("err", f"Unknown engine: {e}")
    s = {"engine": e} | {k: str(q.get(k, "")).strip() for k in fields(e)}
    if not s["model"] or any("\n" in v or len(v) > 500 for v in s.values()):
        return toast("err", "Model is required; values are one line each")
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(json.dumps(s, indent=2) + "\n")
    t = server_term()
    return start_server() if t and t.code is None else toast("info", "Saved", "used on the next start")


def use(name: str) -> dict:
    """Make `name` the agent for all AI actions; one that does not use the local server stops it."""
    res = terminals.use_agent(name)
    t = server_term()
    if name in ACCOUNT_AGENTS and t and t.code is None:
        stop()
        res["toast"]["body"] = "Local model server stopped."
    return res


def reset() -> dict:
    """Forget the saved settings (back to the first preset)."""
    SETTINGS_FILE.unlink(missing_ok=True)
    t = server_term()
    return start_server() if t and t.code is None else toast("info", "Settings reset")


def agent_cmd(name: str, cmd: list[str]) -> list[str]:
    """Give a local agent's tab the server as its provider, with the model's name and context from the settings."""
    if name not in ("opencode", "pi"):
        return cmd
    s = settings()
    ctx = int(s["ctx"]) if s.get("ctx", "").isdigit() else None
    url, label = f"http://127.0.0.1:{PORT}/v1", s.get("model") or MODEL_ID
    if name == "opencode":  # provider "local": opencode configs often allow only listed providers (enabled_providers)
        model = {"name": label} | ({"limit": {"context": ctx, "output": min(ctx, 32768)}} if ctx else {})
        cfg = {"model": f"local/{MODEL_ID}", "provider": {"local": {
            "npm": "@ai-sdk/openai-compatible", "name": "local", "options": {"baseURL": url}, "models": {MODEL_ID: model}}}}
        # --standalone: the shared background service would not see this tab's env
        return ["/usr/bin/env", f"OPENCODE_CONFIG_CONTENT={json.dumps(cfg)}", cmd[0], "--standalone", *cmd[1:]]
    m = {"url": url, "id": MODEL_ID, "name": label, "ctx": ctx}
    return ["/usr/bin/env", f"DASHBOARD_AI={json.dumps(m)}", cmd[0], "-e", str(PI_EXT), "--model", f"dashboard/{MODEL_ID}", *cmd[1:]]


GET = {"/ai/status": status}
POST = {"/ai/start": lambda q: start_server(), "/ai/stop": lambda q: stop(), "/ai/settings": save, "/ai/reset": lambda q: reset(), "/ai/agent": lambda q: use(str(q.get("agent", "")))}
HTML = ("<h4>Agent for all AI actions</h4><div class=aiags id=aiagents></div>"
        "<div id=aiacct hidden><h4>Claude account</h4><ul class=kv id=aiacctkv></ul></div>"
        "<div id=aisrv hidden><h4>Local model server</h4><div class=aibar>"
        "<span class=aidot id=aidot></span><b id=aistate>…</b>"
        "<button class=btn id=aistart onclick=\"aiAct('/ai/start')\">Start</button>"
        "<button class=btn id=aistop onclick=\"aiAct('/ai/stop')\">Stop</button><span class=meta id=aiurl></span></div>"
        "<form id=aiform class=aiform onsubmit='return false'></form>"
        "<div id=aiterm><p class=meta>The server's output shows here once it runs from this dashboard.</p></div></div>")

CSS = """
#aiprov h4{margin:12px 0 6px;font-size:12px;font-weight:600;color:#64748b}.aibar{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.aidot{flex:none;width:8px;height:8px;border-radius:50%;background:#9ca3af}.aidot.on{background:#22c55e}.aidot.mid{background:#f59e0b}.aidot.bad{background:#ef4444}
.aiags{display:flex;gap:10px;flex-wrap:wrap}
.aiag{display:flex;align-items:center;gap:10px;min-width:190px;padding:10px 14px;border:1px solid #e2e8f0;border-radius:12px;background:#fff;font:inherit;text-align:left;cursor:pointer;transition:border-color .15s,box-shadow .15s}
.aiag:hover:not(:disabled){border-color:#a5b4fc}.aiag:disabled{opacity:.45;cursor:default}
.aiag.on{border-color:#6366f1;box-shadow:0 0 0 2px #6366f133}
.aiag .agi{flex:none;width:34px;height:34px;border-radius:9px;display:grid;place-items:center;background:color-mix(in srgb,var(--c) 14%,transparent)}
.aiag svg{width:20px;height:20px;fill:none;stroke:var(--c);stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
.aiag .tt{display:flex;flex-direction:column;gap:1px;flex:1}.aiag b{font-size:13px}.aiag .i-check{color:#6366f1;width:16px;height:16px}
.aiform{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:8px 16px;margin-top:10px}
#aiprov .aiform label{display:flex;flex-direction:column;gap:3px;font-size:12px;color:#64748b;border:0;padding:0;min-height:0;justify-content:flex-start;align-items:stretch}
.aiform .wide{grid-column:1/-1}
#aiprov :is(input,select){width:auto;font:inherit;font-size:13px;padding:4px 8px;border:1px solid #e2e8f0;border-radius:8px;background:inherit;color:inherit}
.aiform .row{grid-column:1/-1;display:flex;gap:8px}
#aiterm{height:320px;display:flex;border-radius:8px;overflow:hidden;margin:12px 0 8px}#aiterm .term{flex:1;height:auto}
.tab.hide{display:none}
@media (prefers-color-scheme:dark){#aiprov :is(input,select){border-color:#2b3954}.aiag{background:#182133;border-color:#2b3954;color:#e2e8f0}.aiag.on{border-color:#818cf8}.aiform label,#aiprov h4{color:#94a3b8}}
"""

JS = r"""
// AI provider (first Settings section): the agent cards, then the Claude account or the local model server.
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
hooks.settings.unshift({title: 'AI provider', about: 'The agent for all AI actions: its cloud account, or the local model server it uses.', render: el => {
  el.id = 'aiprov'; el.innerHTML = AI_HTML; aiD = null;
  el.querySelector('#aiagents').onclick = e => { const b = e.target.closest('[data-ag]'); if (b && !b.classList.contains('on')) aiAct('/ai/agent', {agent: b.dataset.ag}); };
  new ResizeObserver(() => { clearTimeout(aiFit); aiFit = setTimeout(() => { const t = aiTerm(); if (aiOn() && t) t.fit.fit(); }, 80); }).observe(el.querySelector('#aiterm'));
  queueMicrotask(() => { aiShowTerm(); aiLoad(); });  // once Settings has put the section in the page
}});
hooks.show.push(id => { clearInterval(aiTimer); if (id === 'settings') aiTimer = setInterval(aiLoad, 2000); });
hooks.agentChange.push(() => aiLoad());
function aiAct(path, body) {
  for (const b of document.querySelectorAll('#aiprov .btn, #aiprov .aiag, #aiform input, #aiform select')) b.disabled = true;
  return post(path, body).then(handle).finally(() => { aiD = null; aiLoad(); });
}
const AI_ST = {up: ['on', 'running'], loading: ['mid', 'loading'], starting: ['mid', 'starting'], exited: ['bad', 'exited'], down: ['', 'stopped']};
function aiForm(d) {  // built once per server settings change, so typing is not lost to the poll
  const live = d.term && !d.elsewhere && d.state !== 'exited', key = JSON.stringify([d.settings, d.engines, live]);
  if (aiD === key || document.activeElement?.matches('#aiform input, #aiform select')) return;
  aiD = key;
  const presets = d.presets.map((p, i) => `<option value=${i}>${esc(p.model)}${p.draft ? ' + ' + esc(p.draft.split('/').pop()) : ''}${p.engine ? ' · ' + esc(p.engine) : ''}</option>`).join('');
  const engines = d.engines.map(e => `<option value="${esc(e.name)}"${e.ok ? '' : ' disabled'}>${esc(e.name)}${e.about ? ' · ' + esc(e.about) : ''}${e.ok ? '' : ' (not installed)'}</option>`).join('');
  $('#aiform').innerHTML = (presets ? `<label class=wide>Preset<select data-preset><option value="">choose to fill the fields…</option>${presets}</select></label>` : '')
    + `<label class=wide>Engine<select name=engine>${engines}</select></label><div id=aiflds style="display:contents"></div>`
    + `<div class=row><button class=btn data-save>Save${live ? ' and restart' : ''}</button>`
    + `<button class=btn data-reset title="back to the first preset">Reset</button></div>`;
  const f = $('#aiform'), vals = {...d.settings};
  const draw = () => {  // the fields of the engine picked; values typed for another engine are kept
    for (const i of f.querySelectorAll('#aiflds input')) vals[i.name] = i.value;
    const e = d.engines.find(x => x.name === f.elements.engine.value);
    $('#aiflds').innerHTML = (e ? e.fields : []).map(x => `<label class="${x.k === 'model' || x.k === 'args' ? 'wide' : ''}" title="${esc(x.hint)}">${esc(x.label)}`
      + `<input name=${x.k} value="${esc(vals[x.k] || '')}" placeholder="engine default"></label>`).join('');
  };
  f.elements.engine.value = d.settings.engine; draw();
  f.elements.engine.onchange = draw;
  f.querySelector('[data-preset]')?.addEventListener('change', e => {
    const p = d.presets[e.target.value]; if (!p) return;
    Object.assign(vals, {draft: ''}, p);
    if (p.engine) f.elements.engine.value = p.engine;
    $('#aiflds').innerHTML = ''; draw();  // emptied first, so draw keeps the preset's values
  });
  f.querySelector('[data-save]').onclick = () => aiAct('/ai/settings', Object.fromEntries(new FormData(f)));
  f.querySelector('[data-reset]').onclick = () => aiAct('/ai/reset');
}
function aiLoad() {
  if (!aiOn()) return;
  fetch('/ai/status').then(r => r.json()).then(d => {
    if (!aiOn()) return;
    const cards = d.agents.map(a => `<button class="aiag${a.name === d.agent ? ' on' : ''}" data-ag="${esc(a.name)}"${a.installed ? '' : ' disabled'}`
      + ` style="--c:${a.color || '#6366f1'}"><span class=agi><svg viewBox="0 0 24 24"><path d="${a.icon || SPARK}"/></svg></span>`
      + `<span class=tt><b>${esc(a.label)}</b><span class=meta>${!a.installed ? 'not installed' : a.local ? 'local model server' : 'cloud account'}</span></span>`
      + `${a.name === d.agent ? '<i class="i i-check"></i>' : ''}</button>`).join('') || '<span class=meta>no agent extensions</span>';
    if ($('#aiagents').dataset.v !== cards) { $('#aiagents').dataset.v = cards; $('#aiagents').innerHTML = cards; }
    const ac = d.account;
    $('#aiacct').hidden = !ac; $('#aisrv').hidden = !!ac;
    if (ac) {
      const row = (k, v) => v ? `<li><span class=nm>${k}</span><span class=meta>${esc(v)}</span></li>` : '';
      $('#aiacctkv').innerHTML = ac.loggedIn
        ? row('Account', ac.email) + row('Organization', ac.orgName) + row('Plan', ac.subscriptionType) + row('Login', ac.authMethod)
          + row('Provider', ac.apiProvider) + row('Login expires', ac.loginExpiresAt && new Date(ac.loginExpiresAt).toLocaleString())
        : row('Not logged in', ac.error || 'run claude, then /login');
      return;
    }
    const run = d.state !== 'down' && d.state !== 'exited', [lvl, txt] = AI_ST[d.state];
    $('#aidot').className = 'aidot ' + lvl;
    $('#aistate').textContent = txt + (d.elsewhere ? ' (outside this dashboard)' : '');
    const eng = d.engines.find(e => e.name === d.settings.engine);
    $('#aiurl').textContent = eng?.ok ? `${eng.name} · ${d.url} · model local-model` + (d.served.length ? ` (serves ${d.served.join(', ')})` : '')
      : eng ? `${eng.name} is not installed` : 'no engine: add one to [ai.engines] in the config';
    $('#aistart').textContent = run && !d.elsewhere ? 'Restart' : 'Start';
    $('#aistart').disabled = !eng?.ok || d.elsewhere;
    $('#aistop').disabled = !run || d.elsewhere;
    aiForm(d);
  }).catch(() => {});
}
""".replace("AI_HTML", json.dumps(HTML))
