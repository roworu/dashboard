// Flow tab (dash/ext/flow.py): per project one node chart ('flow:<slug>' tab): flows of trigger, prompt, agent, gate, action and logic (if, switch,
// set) nodes joined by edges [from, to, label, port] (an If leaves by 'true' or 'false', a Switch by a case '0'.. or 'else'), the roles (agents) they use, and widgets: cards on the same canvas that edit the project's other settings through the routes
// Settings uses. The chart is saved whole after each edit (/flow/save); runs are the server's, they arrive as 'flow' events.
PATHS.flow = 'M5 3h4a2 2 0 0 1 2 2v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2zM7 11v4a2 2 0 0 0 2 2h4M15 13h4a2 2 0 0 1 2 2v4a2 2 0 0 1-2 2h-4a2 2 0 0 1-2-2v-4a2 2 0 0 1 2-2z';
const FLI = {trigger: 'M13 2L3 14h9l-1 8 10-12h-9z', prompt: 'M4 6h16M4 12h16M4 18h10', agent: 'M12 8V4H8M4 8h16v12H4zM2 14h2M20 14h2M9 13v2M15 13v2',
  gate: 'M12 3L4 6v6c0 5 3.5 8 8 9 4.5-1 8-4 8-9V6zM9 12l2 2 4-4', action: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM10 8l4 4-4 4',
  play: 'M6 4v16l14-8z', reset: 'M3 12a9 9 0 1 0 3-6.7L3 8M3 3v5h5', stop: 'M6 6h12v12H6z', minus: 'M5 12h14', fit: 'M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5', check: 'M5 13l4 4L19 7',
  if: 'M6 3v12M18 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM6 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM18 9a9 9 0 0 1-9 9', switch: 'M16 3h5v5M8 3H3v5M12 22v-8.3a4 4 0 0 0-1.2-2.9L3 3M15 9l6-6',
  set: 'M8 3H7a2 2 0 0 0-2 2v5a2 2 0 0 1-2 2 2 2 0 0 1 2 2v5a2 2 0 0 0 2 2h1M16 21h1a2 2 0 0 0 2-2v-5c0-1.1.9-2 2-2a2 2 0 0 1-2-2V5a2 2 0 0 0-2-2h-1',
  clock: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 7v5l3 2', grid: 'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z', db: 'M12 3c4.4 0 8 1.3 8 3s-3.6 3-8 3-8-1.3-8-3 3.6-3 8-3zM4 6v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3'};
const FLT = {trigger: 'Trigger', prompt: 'Prompt', agent: 'Agent', gate: 'Gate', if: 'If', switch: 'Switch', set: 'Set', action: 'Action'};
const FL_OPS = [['eq', 'equals'], ['ne', 'does not equal'], ['contains', 'contains'], ['ncontains', 'does not contain'], ['starts', 'starts with'], ['ends', 'ends with'], ['regex', 'matches regex'], ['empty', 'is empty'],
  ['nempty', 'is not empty'], ['true', 'is true'], ['false', 'is false'], ['gt', '>'], ['lt', '<'], ['gte', '≥'], ['lte', '≤']];
const FL_NORIGHT = ['empty', 'nempty', 'true', 'false'];  // operators that take no right value
const FL_FN = [['json(text)', 'parse JSON text'], ['re_find(text, pattern, group)', 'first regex match; group 0 = all'], ['re_all(text, pattern)', 'every match, as a list'], ['lower(x)', 'lower case'], ['upper(x)', 'upper case'],
  ['trim(x)', 'cut spaces at both ends'], ['len(x)', 'length of a text or list'], ['str(x)', 'as text'], ['int(x)', 'as a whole number'], ['float(x)', 'as a number'], ['default(a, b)', 'a, or b when a is empty'],
  ['first(list)', 'first item'], ['last(list)', 'last item'], ['lines(text)', 'list of lines'], ['join(sep, list)', 'list to text'], ["now(fmt)", "the time, e.g. now('%H:%M')"], ["node('id')", 'output of a node by its id'],
  ['a if c else b', 'pick one; and, or, not, in, + - / % // work too']];
const FL_TRIG = [['manual', 'Button (manual)'], ['task', 'Task moves to a column'], ['schedule', 'Schedule']];
const FL_ACT = [['task_new', 'New task'], ['task_status', 'Move a task'], ['note_new', 'New page'], ['notify', 'Notify me']];
const FL_COLS = ['backlog', 'todo', 'doing', 'done'];
const FL_LVL = {ok: 'ok', failed: 'bad', denied: 'bad', waiting: 'warn'}, FL_NAME = {skipped: 'not taken'};
const FL_NS = 'http://www.w3.org/2000/svg', NODE_W = 196, NODE_H = 64, FL_WW = 330, FL_GX = [-860, -420];  // FL_GX: the two columns of widgets, left of the nodes
const FL = {};  // project slug -> its tab
let flSeq = 0;

// ---- helpers ----
const flId = (p, used) => { let id; do id = p + (Date.now() + flSeq++).toString(36).slice(-6); while (used.some(x => x.id === id)); return id; };
const flF = t => t.doc.flows.find(f => f.id === t.flowId);
const flNode = (t, id) => flF(t)?.nodes.find(n => n.id === id);
const flRole = (t, id) => t.doc.roles.find(r => r.id === id);
const flProg = (t, r) => t.agents.find(a => a.name === (r?.program || t.def));  // the agent a role runs on
const fq = (t, s) => t.el.querySelector(s);
const flSnap = v => Math.round(v / 8) * 8;
const flClamp = (v, a, b) => Math.max(a, Math.min(b, v));
const flFmt = ms => (ms = Math.round(ms)) < 1000 ? ms + ' ms' : ms < 60000 ? (ms / 1000).toFixed(1) + ' s' : Math.floor(ms / 60000) + 'm ' + Math.round(ms % 60000 / 1000) + 's';
const flAgo = at => { const s = Math.round(Date.now() / 1000 - at); return s < 60 ? 'just now' : s < 3600 ? Math.round(s / 60) + ' min ago' : s < 86400 ? Math.round(s / 3600) + ' h ago' : new Date(at * 1000).toLocaleDateString(); };
const flSince = at => `<i data-since="${at}">${flFmt(Math.max(0, Date.now() - at * 1000))}</i>`;  // a clock that runs (see the ticker at the end)
const flBadge = s => badge(FL_LVL[s] || '', esc(FL_NAME[s] || s));
const flLive = (t, flow) => t.runs.filter(r => (r.state === 'running' || r.state === 'waiting') && (!flow || r.flow === flow));
const flRun = t => { const r = t.runs.find(x => x.id === t.runSel); return r && r.flow === t.flowId ? r : t.runs.find(x => x.flow === t.flowId); };  // the run the chart shows: picked, else the latest
const flGet = (t, url) => t.cache[url] ||= getJSON(url).catch(e => { delete t.cache[url]; throw e; });
const flText = s => { if (!s.out) return ''; try { const o = JSON.parse(s.out); return o && typeof o === 'object' && 'text' in o ? String(o.text) : s.out; } catch { return s.out; } };  // a step's output: its text, else as it is
const flTrig = r => r.trigger.kind === 'task' ? 'task: ' + (r.trigger.task?.title || '') : r.trigger.kind === 'schedule' ? 'schedule ' + (r.trigger.at || '') : 'button';
const flKind = (list, k) => list.find(x => x[0] === k)?.[1];
function flTitle(t, n) {
  if (n.label) return n.label;
  if (n.type === 'agent') return flRole(t, n.role)?.name || 'Agent (no role)';
  return flKind(n.type === 'trigger' ? FL_TRIG : FL_ACT, n.kind) || FLT[n.type];
}
function flSub(t, n) {
  if (n.type === 'trigger') return n.kind === 'task' ? 'column ' + n.column : n.kind === 'schedule' ? `${n.time} ${n.days}` : 'press Run';
  if (n.type === 'agent') { const r = flRole(t, n.role); return r ? [flProg(t, r)?.label, r.model, r.effort].filter(Boolean).join(' · ') : 'pick a role'; }
  const c = k => (n[k] || []).length, pl = (k, w) => `${c(k)} ${w}${c(k) === 1 ? '' : 's'}`;
  if (n.type === 'if') return pl('rules', 'rule') + ' · ' + (n.all === false ? 'any' : 'all');
  if (n.type === 'switch') return pl('cases', 'case') + ' + else';
  if (n.type === 'set') return pl('fields', 'field');
  if (n.type === 'prompt' || n.type === 'gate') return (n.text || '').replace(/\s+/g, ' ').slice(0, 60) || 'empty';
  return n.kind === 'task_new' ? 'in ' + n.state : n.kind === 'task_status' ? 'to ' + n.state : (n.title || '').slice(0, 40);
}
function flIcon(t, n) { const a = n.type === 'agent' && flProg(t, flRole(t, n.role)); return a ? ic(a.icon || 'spark', a.color) : ic(FLI[n.type]); }
const FL_PH = 18;  // card height added by each output port past two
const flPorts = n => n.type === 'if' ? [{id: 'true', label: 'true', c: 'pt'}, {id: 'false', label: 'false', c: 'pf'}]
  : n.type === 'switch' ? [...(n.cases || []).map((c, i) => ({id: String(i), label: c.label || (!FL_NORIGHT.includes(c.op) && c.right) || 'case ' + (i + 1)})), {id: 'else', label: 'else'}] : [{id: ''}];
const flH = n => NODE_H + FL_PH * Math.max(0, flPorts(n).length - 2);
const flPy = (n, port) => { const ps = flPorts(n), sp = ps.length > 2 ? FL_PH : 22; return flH(n) / 2 + (Math.max(0, ps.findIndex(p => p.id === port)) - (ps.length - 1) / 2) * (ps.length > 1 ? sp : 0); };  // y of an output port in its card
const flOut = (run, id) => { try { const o = JSON.parse(run?.steps[id]?.out); return o && typeof o === 'object' ? o : null; } catch { return null; } };  // what a step handed on, as data
const flReach = (f, a, b, seen = new Set()) => a === b || !seen.has(a) && seen.add(a) && f.edges.some(e => e[0] === a && flReach(f, e[1], b, seen));  // does a lead to b

// ---- the doc is saved whole, 500 ms after the last edit, one request at a time ----
const flState = (t, s) => { const e = fq(t, '.fsave'); if (e) e.textContent = s; };
function flDirty(t) { t.dirty = true; flState(t, 'Saving…'); clearTimeout(t.timer); t.timer = setTimeout(() => flFlush(t), 500); }
function flFlush(t) {
  clearTimeout(t.timer);
  return t.chain = (t.chain || Promise.resolve()).then(async () => {
    if (!t.dirty) return;
    t.dirty = false;
    const r = await post('/flow/save', {project: t.slug, doc: t.doc});
    if (r.toast) handle(r);
    flState(t, t.dirty ? 'Saving…' : r.doc ? 'Saved' : 'Not saved');
  });
}

// ---- open, close, load ----
const flKeep = () => localStorage.setItem('liteFlow', JSON.stringify(Object.keys(FL)));
async function flOpen(slug, focus = true) {
  const key = 'flow:' + slug;
  if (TABS[key]) return focus && show(key);
  const p = PROJECTS.find(x => x.slug === slug), t = FL[slug] = TABS[key] = {slug, project: slug, name: 'Flow', runs: [], cache: {}, views: {}, wel: {}, drawer: true, sel: null, runSel: '', pp: 'AGENTS.md',
    el: Object.assign(document.createElement('div'), {className: 'flowtab', hidden: true}),
    busy() { return flLive(this).length > 0; },
    needs() { return this.runs.some(r => r.state === 'waiting') ? 'a run waits for you' : ''; },
    tip() { return [['Flows', String(this.doc?.flows.length ?? '')], ['Chart file', this.file]].filter(([, v]) => v); },
    bar() { const st = this.needs() ? 'ask' : this.busy() ? 'busy' : ''; return `<span class="tdot ${st}">${ic('flow')}</span><span class=tname><span>Flow</span></span>`; },
    close() { flFlush(t); t.el.remove(); delete FL[slug]; flKeep(); tabGone(key); },
    show() { flShown(t); }};
  t.el.innerHTML = `<p class=dim style="padding:16px">loading the flow of ${esc(p?.name || slug)}…</p>`;
  $('#terms').append(t.el); flKeep(); tabAdded(key);
  if (focus) show(key);
  try {
    const d = await getJSON('/flow?project=' + encodeURIComponent(slug));
    Object.assign(t, {doc: d.doc, runs: d.runs, agents: d.agents, repos: d.repos, columns: d.columns, def: d.default, file: d.file, fresh: d.fresh, ready: true});
    if (!t.doc.flows.length) t.doc.flows.push(flNewFlow(t));
    for (const f of t.doc.flows) for (const e of f.edges) { e[2] ??= ''; e[3] ??= ''; }  // charts saved before ports have 3 elements
    t.flowId = t.doc.flows[0].id;
    flBuild(t);
  } catch (e) { t.el.innerHTML = `<p class=err style="padding:16px">${esc(e)}</p>`; }
  bar();
}
PROJ_BTNS.push(slug => `<button data-flow-open title="the Flow of this project: agents, prompts and automations as a chart">${ic('flow')}</button>`);
PROJ_MENU.push(slug => ['Flow…', () => flOpen(slug)]);
$('#tabs').addEventListener('click', e => { const b = e.target.closest('[data-flow-open]'); if (b) flOpen(b.closest('[data-proj]').dataset.proj); });
on('projects', () => { for (const s of Object.keys(FL)) if (!openProjects().some(p => p.slug === s)) FL[s].close(); });
on('flow', run => {  // a run, whole: replace ours when it is newer
  const t = FL[run.project]; if (!t?.ready) return;
  const i = t.runs.findIndex(r => r.id === run.id);
  if (i >= 0 && t.runs[i].rev >= run.rev) return;
  if (i >= 0) t.runs[i] = run; else t.runs.unshift(run);
  t.runs.sort((a, b) => b.at - a.at);
  flRunsChanged(t);
});
es.addEventListener('open', () => { for (const t of Object.values(FL)) if (t.ready) getJSON('/flow?project=' + encodeURIComponent(t.slug)).then(d => { t.runs = d.runs; flRunsChanged(t); }); });  // runs that ended while we were away
on('work', () => { for (const t of Object.values(FL)) if (t.ready) { clearTimeout(t.metaTimer); t.metaTimer = setTimeout(() => flMeta(t), 800); } });
async function flMeta(t) {  // files changed: the task counts and repos, and the open widgets that show tasks or pages (not under a typing hand)
  const d = await getJSON('/flow?project=' + encodeURIComponent(t.slug)); t.repos = d.repos; t.columns = d.columns;
  for (const id of ['repos', 'tasks', 'kb']) { const el = t.wel[id]; if (el.classList.contains('open') && !el.contains(document.activeElement)) flWLoad(t, id, true); }
}
// the agent chats widget is the page's own chat state: redraw its list when a chat of the project comes, changes or goes
const flChatSig = t => Object.values(chats).filter(c => c.project === t.slug).map(c => [c.id, c.m.st, c.name, c.agent].join()).join(';');
const flChatsNow = () => setTimeout(() => { for (const t of Object.values(FL)) if (t.ready && t.wel.chats.classList.contains('open') && flChatSig(t) !== t.chatSig) flChats(t); });
on('chat', flChatsNow); on('chat_closed', flChatsNow);
setTimeout(() => { for (const s of JSON.parse(localStorage.getItem('liteFlow') || '[]')) if (openProjects().some(p => p.slug === s)) flOpen(s, false); });

// ---- the page of the tab ----
const flNewFlow = t => ({id: flId('f', t.doc.flows), name: 'Flow ' + (t.doc.flows.length + 1), on: false, nodes: [{id: flId('n', []), type: 'trigger', x: 120, y: 200, label: '', kind: 'manual', column: 'doing', time: '09:00', days: 'weekdays', data: ''}], edges: []});
function flBuild(t) {
  const wg = id => { const w = FLW[id]; return `<div class=fwg data-w="${id}"><div class=fwh>${ic('chev')}${ic(w.icon)}<b>${w.title}</b>${badge(w.scope === 'machine' ? 'warn' : '', w.scope)}</div><div class=fwb><p class=dim>loading…</p></div></div>`; };
  t.el.innerHTML = `<div class=fhead><div class=ftabs></div><button class=ghost data-fa=new title="a new flow">${ic('plus')}Flow</button><span class=fsp></span><span class=fwm><button class=ghost data-fa=wmenu title="show, hide and tidy the widgets">${ic(FLI.grid)}Widgets</button><div class=fwmenu hidden></div></span><button class=ghost data-fa=reset title="put the chart back to its default">${ic(FLI.reset)}Reset</button><span class=fsave>Saved</span><button class=primary data-fa=run></button></div>`
    + '<div class=fmid><div class=fpal></div><div class=fvp><div class=fworld><svg class=fedges><g class=feg></g><g class=ftg></g></svg><div class=fnodes></div>'
    + `<div class=fwid>${Object.keys(FLW).map(wg).join('')}</div></div>`
    + `<div class="fui fzoom"><button class="ghost ico" data-fa=zoom data-fv=out title="zoom out">${ic(FLI.minus)}</button><span class=fz></span><button class="ghost ico" data-fa=zoom data-fv=in title="zoom in">${ic('plus')}</button>`
    + `<button class="ghost ico" data-fa=zoom data-fv=fit title="fit the chart to the view">${ic(FLI.fit)}</button></div><div class="fui fsum"></div>`
    + `<div class="fui flegend">${Object.entries(FLT).map(([k, v]) => `<span class=ft-${k}><i></i>${v}</span>`).join('')}</div></div><aside class=finsp hidden></aside></div><div class=fdrawer></div>`;
  for (const id of Object.keys(FLW)) t.wel[id] = fq(t, `.fwg[data-w=${id}]`);
  flWire(t); flHead(t); flPalette(t); flNodes(t); flDrawer(t); flRunBtn(t);
  if (!t.el.hidden) flShown(t);
}
const flWH = (t, id) => t.wel[id].offsetHeight || 42;  // a card's height (a hidden one: a folded card's)
function flPut(t, id, x, y) { const w = t.doc.widgets[id], el = t.wel[id]; Object.assign(w, {x, y}); el.style.left = x + 'px'; el.style.top = y + 'px'; }
function flGrid(t, ids, keep) {  // the cards of ids go in the two columns, each under the shorter one; the cards of keep stay where they are
  const bot = FL_GX.map(x => Math.max(0, ...keep.filter(k => Math.abs(t.doc.widgets[k].x - x) < FL_WW).map(k => t.doc.widgets[k].y + flWH(t, k) + 12)));
  for (const id of ids) { const c = bot[0] <= bot[1] ? 0 : 1; flPut(t, id, FL_GX[c], bot[c]); bot[c] += flWH(t, id) + 12; }
}
function flShown(t) {  // on screen: give the widgets a place (new ones in the grid), fit a flow that has no view yet
  if (!t.ready) return;
  if (!t.placed) {
    t.placed = true;
    const ws = t.doc.widgets, ids = Object.keys(FLW), fresh = ids.filter(id => !ws[id]);
    for (const id of ids) {
      const w = ws[id] ||= {x: 0, y: 0, open: false, hidden: false}, el = t.wel[id];
      el.hidden = !!w.hidden; el.classList.toggle('open', w.open); el.style.left = w.x + 'px'; el.style.top = w.y + 'px';
    }
    flGrid(t, fresh, ids.filter(id => !fresh.includes(id) && !ws[id].hidden));
    for (const id of ids) if (ws[id].open) flWLoad(t, id);
  }
  if (flView(t).fresh) flFit(t);
  flApply(t); flEdges(t);
}
function flWHide(t, id, hide) {  // a hidden card is not drawn and not fetched
  const w = t.doc.widgets[id]; w.hidden = hide; t.wel[id].hidden = hide; flDirty(t);
  if (!hide && w.open) { t.cache = {}; flWLoad(t, id); }
  flEdges(t);
}
function flWMenu(t) {
  fq(t, '.fwmenu').innerHTML = `<div class=fwmh><button class=ghost data-fa=wall data-fv=show>Show all</button><button class=ghost data-fa=wall data-fv=hide>Hide all</button><span class=fsp></span><button data-fa=tidy title="put the shown widgets in a grid again">Tidy</button></div>`
    + Object.entries(FLW).map(([id, w]) => `<label class=chk><input type=checkbox data-fa=wshow data-fv="${id}"${t.doc.widgets[id].hidden ? '' : ' checked'}>${ic(w.icon)}${w.title}<span class=dim>${w.scope}</span></label>`).join('');
}
function flHead(t) {
  fq(t, '.ftabs').innerHTML = t.doc.flows.map(f => `<div class="ftab${f.id === t.flowId ? ' on' : ''}${f.on ? '' : ' off'}" data-fa=tab data-fv="${esc(f.id)}"><span class=nm title="double-click to rename">${esc(f.name)}</span>`
    + `<span class="sw${f.on ? ' on' : ''}" data-fa=sw data-fv="${esc(f.id)}" title="${f.on ? 'On: its triggers start it' : 'Off: only the Run button starts it'}"></span>`
    + (t.doc.flows.length > 1 ? `<button class="ghost ico" data-fa=delflow data-fv="${esc(f.id)}" title="delete this flow">${ic('x')}</button>` : '') + '</div>').join('');
  flSummary(t);
}
function flSummary(t) {
  const r = t.runs.find(x => x.flow === t.flowId), f = flF(t);
  fq(t, '.fsum').innerHTML = `<span>Last run <b>${r ? flAgo(r.at) : 'never'}</b></span>${r ? flBadge(r.state) : ''}${badge(f.on ? 'ok' : '', f.on ? 'enabled' : 'disabled')}`;
}
function flRunBtn(t) {
  const live = flLive(t, t.flowId).length, b = fq(t, '[data-fa=run]');
  b.innerHTML = ic(live ? FLI.stop : FLI.play) + (live ? 'Stop' : 'Run'); b.title = live ? 'stop the runs of this flow' : 'run this flow from its button trigger (or the trigger node you picked)';
}
function flRunsChanged(t) {  // a run changed: states on the chart, the drawer, the button, the tab's dot
  flNodes(t); flDrawer(t); flRunBtn(t); flSummary(t); flInspRun(t); bar();
}
function flPalette(t) {
  const roles = t.doc.roles.map(r => ({g: 'Agents', type: 'agent', name: r.name, init: {role: r.id}, role: r.id}));
  t.specs = [...FL_TRIG.map(([kind, name]) => ({g: 'Triggers', type: 'trigger', name, init: {kind}})), {g: 'Prompt', type: 'prompt', name: 'Prompt text', init: {}}, ...roles,
    {g: 'Agents', type: 'agent', name: 'New role…', fresh: true}, {g: 'Gate', type: 'gate', name: 'Approval gate', init: {}},
    {g: 'Logic & data', type: 'if', name: 'If', init: {}}, {g: 'Logic & data', type: 'switch', name: 'Switch', init: {}}, {g: 'Logic & data', type: 'set', name: 'Set', init: {}}, ...FL_ACT.map(([kind, name]) => ({g: 'Actions', type: 'action', name, init: {kind}}))];
  let g = '';
  fq(t, '.fpal').innerHTML = t.specs.map((s, i) => (s.g !== g ? `<h4>${g = s.g}</h4>` : '') + `<div class="fpi ft-${s.type}"${s.fresh ? '' : ' draggable=true'} data-fa=add data-fv=${i} title="${s.fresh ? 'make a role: an agent with its prompt, model and tools' : 'click to add, or drag onto the chart'}">`
    + `<span class=fchip>${ic(FLI[s.type])}</span><span class=t>${esc(s.name)}</span>${s.role ? `<button class="ghost ico" data-fa=role data-fv="${esc(s.role)}" title="edit this role">${ic('edit')}</button>` : ''}</div>`).join('')
    + '<p class=fhint>Drag from a dot at the right of a node to another node to join them. Ctrl + wheel zooms, the wheel and dragging the background pan.</p>';
}

// ---- the canvas: nodes, edges, widgets ----
function flNodeHtml(t, n, run) {
  const st = run?.steps[n.id], s = st?.state || '', sel = t.sel?.t === 'node' && t.sel.id === n.id, o = n.type !== 'trigger' && st && s !== 'pending' && s !== 'running' ? flText(st) : '';
  const ask = s !== 'waiting' ? '' : n.type === 'gate' ? `<span class=fnb>${flGateBtns(run, n.id)}</span>` : st.chat ? `<span class=fnb><button data-fa=chat data-fv="${st.chat}">${ic('msg')}Open chat</button></span>` : '';
  const ps = flPorts(n), took = s === 'ok' && flOut(run, n.id)?.port;
  return `<div class="fnode ft-${n.type} ${s}${sel ? ' sel' : ''}${ps.length > 1 ? ' multi' : ''}" data-id="${esc(n.id)}" style="left:${n.x}px;top:${n.y}px;height:${flH(n)}px">${n.type === 'trigger' || n.type === 'prompt' ? '' : '<i class="fport in"></i>'}`
    + `<span class=fchip>${flIcon(t, n)}</span><div class=ftx><div class=fkind>${FLT[n.type]}</div><div class=fti>${esc(flTitle(t, n))}</div><div class=fsu>${esc(s === 'skipped' ? 'not taken' : flSub(t, n))}</div></div>`
    + `<span class=fst>${s === 'ok' ? ic(FLI.check) : s === 'failed' || s === 'denied' ? ic('x') : ''}</span>`
    + ps.map(p => `<i class="fport out ${p.c || ''}" data-port="${esc(p.id)}" style="top:${flPy(n, p.id)}px"></i>${ps.length > 1 ? `<span class="fpl ${p.c || ''}${took === p.id ? ' took' : ''}" style="top:${flPy(n, p.id) - 7}px" title="${esc(p.label)}">${esc(p.label)}</span>` : ''}`).join('') + ask
    + (o && !ask ? `<div class="fbub${s === 'failed' ? ' err' : ''}">${esc(o.replace(/\s+/g, ' ').slice(0, 90))}</div>` : '') + '</div>';
}
const flGateBtns = (run, id) => `<button class=primary data-fa=gate data-fv=allow data-run="${esc(run.id)}" data-node="${esc(id)}">Allow</button><button data-fa=gate data-fv=deny data-run="${esc(run.id)}" data-node="${esc(id)}">Deny</button>`;
function flNodes(t) {  // the nodes layer, from the flow and the run shown
  if (t.drag) { t.stale = true; return; }  // not under a drag: it holds one of the nodes
  const f = flF(t), run = flRun(t);
  fq(t, '.fnodes').innerHTML = f.nodes.map(n => flNodeHtml(t, n, run)).join('');
  flEdges(t);
}
const flGeom = (a, b, port) => { const x1 = a.x + NODE_W, y1 = a.y + flPy(a, port), x2 = b.x, y2 = b.y + flH(b) / 2, dx = Math.max(50, Math.abs(x2 - x1) * .5); return [[x1, y1], [x1 + dx, y1], [x2 - dx, y2], [x2, y2]]; };
const flBez = (g, t) => { const u = 1 - t, c = [u * u * u, 3 * u * u * t, 3 * u * t * t, t * t * t]; return {x: g.reduce((s, p, i) => s + p[0] * c[i], 0), y: g.reduce((s, p, i) => s + p[1] * c[i], 0)}; };
const flPath = g => `M${g[0]}C${g[1]} ${g[2]} ${g[3]}`;
function flEdges(t) {  // edges (green once data went through, with dots while it does), then the dashed lines from the prompt widgets to every agent
  const f = flF(t), run = flRun(t), by = Object.fromEntries(f.nodes.map(n => [n.id, n])), S = id => run?.steps[id]?.state;
  const pill = (txt, m, cls = '') => { const w = txt.length * 6.3 + 18; return `<g class="lbl ${cls}" transform="translate(${m.x},${m.y})"><rect x=${-w / 2} y=-10 width=${w} height=20 rx=10 /><text y=4>${esc(txt)}</text></g>`; };
  let h = f.edges.map((e, i) => {
    const a = by[e[0]], b = by[e[1]]; if (!a || !b) return '';
    const g = flGeom(a, b, e[3]), m = flBez(g, .5), d = flPath(g), took = !e[3] || flOut(run, e[0])?.port === e[3], ok = S(e[0]) === 'ok' && took;
    const live = ok && ['running', 'waiting'].includes(S(e[1])), done = ok && ['ok', 'failed', 'denied'].includes(S(e[1])), off = S(e[0]) === 'ok' && !took, sel = t.sel?.t === 'edge' && t.sel.i === i;
    const pl = e[3] && flPorts(a).find(p => p.id === e[3]);  // the output it leaves by, named near the port
    return `<g class="eg${live ? ' live' : done ? ' done' : off ? ' off' : ''}${sel ? ' sel' : ''}" data-i=${i}><path class=hit d="${d}"/><path class=e d="${d}"/><path class=ah d="M0,-4.5L8,0L0,4.5z" transform="translate(${g[3][0] - 15},${g[3][1]})"/>`
      + (pl ? pill(pl.label.slice(0, 12), flBez(g, .3), 'pl ' + (pl.c || '')) : '') + (e[2] ? pill(e[2], m) : '')
      + (live ? [0, 1].map(k => `<circle class=fdot r=4><animateMotion dur=1.2s begin="${-k * .6}s" repeatCount=indefinite path="${d}"/></circle>`).join('') : '') + '</g>';
  }).join('');
  const agents = f.nodes.filter(n => n.type === 'agent');
  ['prompt', 'notes'].forEach(id => { const w = t.doc.widgets[id], el = t.wel[id]; if (!w || !el || w.hidden || (id === 'prompt' && t.pp && t.pp !== 'AGENTS.md')) return;  // the main prompt only: the others go to one tab each
    agents.forEach((n, j) => { const x1 = w.x + FL_WW, y1 = w.y + 20, x2 = n.x + NODE_W / 2, y2 = n.y, dx = Math.max(60, Math.abs(x2 - x1) * .4), g = [[x1, y1], [x1 + dx, y1], [x2, y2 - 70], [x2, y2]], m = flBez(g, .3);
      h += `<g class=fwl><path d="${flPath(g)}"/>${j ? '' : `<text x=${m.x} y=${m.y - 6}>goes to every agent</text>`}</g>`; }); });
  fq(t, '.feg').innerHTML = h;
}
const flView = t => t.views[t.flowId] ||= {tx: 40, ty: 40, k: 1, fresh: true};
function flApply(t) {
  const v = flView(t), vp = fq(t, '.fvp');
  fq(t, '.fworld').style.transform = `translate(${v.tx}px,${v.ty}px) scale(${v.k})`;
  vp.style.backgroundSize = `${24 * v.k}px ${24 * v.k}px`; vp.style.backgroundPosition = `${v.tx}px ${v.ty}px`;
  fq(t, '.fz').textContent = Math.round(v.k * 100) + '%';
}
function flZoom(t, px, py, f) {
  const v = flView(t), k = flClamp(v.k * f, .3, 2);
  v.tx = px - (px - v.tx) * k / v.k; v.ty = py - (py - v.ty) * k / v.k; v.k = k; flApply(t);
}
function flFit(t, all = false) {  // the nodes of the flow and the widgets in the view; on a narrow view (all: no) the farther widget column is left out so the nodes stay readable
  const v = flView(t), r = fq(t, '.fvp').getBoundingClientRect(); if (!r.width) return;
  const nodes = flF(t).nodes.map(n => [n.x, n.y, NODE_W, flH(n) + 24]), wid = Object.entries(t.doc.widgets).filter(([k, w]) => t.wel[k] && !w.hidden).map(([k, w]) => [w.x, w.y, FL_WW, t.wel[k].offsetHeight]);
  const k = boxes => { const x0 = Math.min(...boxes.map(b => b[0])), x1 = Math.max(...boxes.map(b => b[0] + b[2])), y0 = Math.min(...boxes.map(b => b[1])), y1 = Math.max(...boxes.map(b => b[1] + b[3]));
    return {x0, y0, k: flClamp(Math.min((r.width - 80) / (x1 - x0), (r.height - 120) / (y1 - y0)), .3, 1), w: x1 - x0, h: y1 - y0}; };  // room kept above for the summary and below for the zoom and the legend
  let f = k([...nodes, ...wid]);
  if (!all && f.k < .65 && nodes.length) { const nl = Math.min(...nodes.map(b => b[0])); f = k([...nodes, ...wid.filter(b => b[0] + b[2] > nl - 420)]); f.left = true; }
  v.k = f.k; v.tx = (f.left ? 40 : (r.width - f.w * v.k) / 2) - f.x0 * v.k;  // left-aligned when a column was left out: none of it peeks in
  v.ty = 56 + (r.height - 120 - f.h * v.k) / 2 - f.y0 * v.k; v.fresh = false; flApply(t);
}
function flSelect(t, s) {  // classes only: a node being dragged stays in the page
  t.sel = s;
  for (const x of t.el.querySelectorAll('.fnode')) x.classList.toggle('sel', s?.t === 'node' && x.dataset.id === s.id);
  flEdges(t); flInsp(t);
  const n = s?.t === 'node' && flNode(t, s.id), r = fq(t, '.fvp').getBoundingClientRect(), v = flView(t), over = n && (n.x + NODE_W) * v.k + v.tx - (r.width - 24);
  if (over > 0) { v.tx -= over; flApply(t); flEdges(t); }  // the inspector took room from the right: keep the node in view
}
function flAddNode(t, s, x, y) {
  const f = flF(t), n = {id: flId('n', f.nodes), type: s.type, x, y, label: ''};
  if (s.type === 'trigger') Object.assign(n, {kind: 'manual', column: 'doing', time: '09:00', days: 'weekdays', data: ''});
  if (s.type === 'prompt') n.text = '';
  if (s.type === 'agent') Object.assign(n, {role: '', task: '', output: 'text'});
  if (s.type === 'if') Object.assign(n, {rules: [{left: '', op: 'eq', right: ''}], all: true});
  if (s.type === 'switch') Object.assign(n, {value: '', cases: [{op: 'eq', right: '', label: ''}]});
  if (s.type === 'set') Object.assign(n, {fields: [{name: '', value: ''}], keep: false});
  if (s.type === 'gate') n.text = 'Allow the next step?';
  if (s.type === 'action') Object.assign(n, {kind: 'notify', state: 'doing', title: '', body: '', path: ''});
  Object.assign(n, s.init);
  f.nodes.push(n); flDirty(t); flNodes(t); flSelect(t, {t: 'node', id: n.id});
}
function flDelNode(t, id) {
  const f = flF(t); f.nodes = f.nodes.filter(n => n.id !== id); f.edges = f.edges.filter(e => e[0] !== id && e[1] !== id);
  flDirty(t); flNodes(t); flSelect(t, null);
}
function flDelSel(t) {
  const s = t.sel; if (!s) return;
  if (s.t === 'node') flDelNode(t, s.id);
  else if (s.t === 'edge') { flF(t).edges.splice(s.i, 1); flDirty(t); flSelect(t, null); flEdges(t); }
  else flDelRole(t, s.id);
}
function flDelRole(t, id) {
  const used = t.doc.flows.flatMap(f => f.nodes).filter(n => n.type === 'agent' && n.role === id).length;
  if (used && !confirm(`${used} agent node${used > 1 ? 's use' : ' uses'} this role. They will have no role.`)) return;
  t.doc.roles = t.doc.roles.filter(r => r.id !== id);
  for (const f of t.doc.flows) for (const n of f.nodes) if (n.role === id) n.role = '';
  flDirty(t); flPalette(t); flNodes(t); flSelect(t, null);
}
function flReveal(t, el) {  // pan just enough to show a card that grew
  const v = flView(t), r = fq(t, '.fvp').getBoundingClientRect(), b = el.getBoundingClientRect(), dy = Math.min(b.bottom - r.bottom + 12, b.top - r.top - 12);
  if (dy > 0) v.ty -= dy; else if (b.top < r.top + 12) v.ty += r.top + 12 - b.top;
  flApply(t);
}
function flPush(t, id, h0) {  // a card changed its height: the ones under it, in its column, move out of the way
  const w = t.doc.widgets[id], dh = t.wel[id].offsetHeight - h0;
  if (dh) for (const [k, o] of Object.entries(t.doc.widgets)) if (k !== id && t.wel[k] && Math.abs(o.x - w.x) < FL_WW && o.y > w.y) { o.y += dh; t.wel[k].style.top = o.y + 'px'; }
  flEdges(t);
}
function flToggle(t, id) {  // fold or unfold a widget
  const w = t.doc.widgets[id], el = t.wel[id], h0 = el.offsetHeight, open = w.open = !w.open;
  el.classList.toggle('open', open); flDirty(t);
  const shift = () => { flPush(t, id, h0); if (open) flReveal(t, el); };
  if (open) { t.cache = {}; flWLoad(t, id).then(shift); } else shift();
}

// ---- mouse, keys ----
function flWire(t) {
  const vp = fq(t, '.fvp'), view = () => flView(t);
  const wpt = e => { const r = vp.getBoundingClientRect(), v = view(); return {x: (e.clientX - r.left - v.tx) / v.k, y: (e.clientY - r.top - v.ty) / v.k}; };
  const track = (mv, up) => { const end = ev => { removeEventListener('pointermove', mv); removeEventListener('pointerup', end); up(ev); }; addEventListener('pointermove', mv); addEventListener('pointerup', end); };
  const dragNode = (e, nd) => {
    const n = flNode(t, nd.dataset.id), p0 = wpt(e), ox = n.x, oy = n.y;
    if (!(t.sel?.t === 'node' && t.sel.id === n.id)) flSelect(t, {t: 'node', id: n.id});
    t.drag = true;
    track(ev => { const p = wpt(ev); n.x = flSnap(ox + p.x - p0.x); n.y = flSnap(oy + p.y - p0.y); nd.style.left = n.x + 'px'; nd.style.top = n.y + 'px'; flEdges(t); },
      () => { t.drag = false; if (n.x !== ox || n.y !== oy) flDirty(t); if (t.stale) { t.stale = false; flNodes(t); } });
  };
  const dragWidget = (e, wg) => {
    const id = wg.dataset.w, w = t.doc.widgets[id], p0 = wpt(e), ox = w.x, oy = w.y;
    track(ev => { const p = wpt(ev); w.x = flSnap(ox + p.x - p0.x); w.y = flSnap(oy + p.y - p0.y); wg.style.left = w.x + 'px'; wg.style.top = w.y + 'px'; flEdges(t); },
      () => { if (w.x !== ox || w.y !== oy) flDirty(t); else flToggle(t, id); });  // a click on the header folds it
  };
  const pan = e => {
    const v = view(), x0 = e.clientX, y0 = e.clientY, t0 = v.tx, u0 = v.ty; let moved = false; vp.classList.add('pan');
    track(ev => { if (Math.abs(ev.clientX - x0) + Math.abs(ev.clientY - y0) > 3) moved = true; v.tx = t0 + ev.clientX - x0; v.ty = u0 + ev.clientY - y0; flApply(t); },
      () => { vp.classList.remove('pan'); if (!moved && t.sel) flSelect(t, null); });
  };
  const link = (e, from, port) => {  // from an output port to a node that takes input; never around in a circle
    const f = flF(t), a = flNode(t, from), x1 = a.x + NODE_W, y1 = a.y + flPy(a, port), path = document.createElementNS(FL_NS, 'path'); let tgt = null;
    path.setAttribute('class', 'tmp'); fq(t, '.ftg').append(path); vp.classList.add('link');
    const ok = n => n && n.id !== from && n.type !== 'trigger' && n.type !== 'prompt' && !f.edges.some(x => x[0] === from && x[1] === n.id && x[3] === port) && !flReach(f, n.id, from);
    const mv = ev => {
      const p = wpt(ev), dx = Math.max(50, Math.abs(p.x - x1) * .5), nd = document.elementFromPoint(ev.clientX, ev.clientY)?.closest('.fnode');
      path.setAttribute('d', `M${x1},${y1}C${x1 + dx},${y1} ${p.x - dx},${p.y} ${p.x},${p.y}`);
      tgt = nd && ok(flNode(t, nd.dataset.id)) ? nd : null;
      for (const x of t.el.querySelectorAll('.fnode.tgt')) if (x !== tgt) x.classList.remove('tgt');
      tgt?.classList.add('tgt');
    };
    track(mv, () => {
      path.remove(); vp.classList.remove('link'); tgt?.classList.remove('tgt');
      if (tgt) { f.edges.push([from, tgt.dataset.id, '', port]); flDirty(t); flSelect(t, {t: 'edge', i: f.edges.length - 1}); }
    });
    mv(e);
  };
  vp.addEventListener('pointerdown', e => {
    if (e.button !== 0 || e.target.closest('.fui, .fwb, button, input, select, textarea')) return;
    const nd = e.target.closest('.fnode'), wg = e.target.closest('.fwg');
    const po = nd && e.target.closest('.fport.out');
    if (po) { e.preventDefault(); link(e, nd.dataset.id, po.dataset.port); }
    else if (nd) { e.preventDefault(); dragNode(e, nd); }
    else if (wg) { e.preventDefault(); dragWidget(e, wg); }
    else if (!e.target.closest('.eg')) { e.preventDefault(); pan(e); }
  });
  vp.addEventListener('wheel', e => {
    if (e.target.closest('.fwb, .fui')) return;
    e.preventDefault();
    const r = vp.getBoundingClientRect(), v = view();
    if (e.ctrlKey || e.metaKey) flZoom(t, e.clientX - r.left, e.clientY - r.top, Math.exp(-flClamp(e.deltaY, -50, 50) * .01));
    else { v.tx -= e.deltaX; v.ty -= e.deltaY; flApply(t); }
  }, {passive: false});
  vp.addEventListener('dragover', e => { if (t.dragSpec) e.preventDefault(); });
  vp.addEventListener('drop', e => { if (!t.dragSpec) return; e.preventDefault(); const p = wpt(e); flAddNode(t, t.dragSpec, flSnap(p.x - NODE_W / 2), flSnap(p.y - NODE_H / 2)); t.dragSpec = null; });
  t.el.addEventListener('dragstart', e => { const i = e.target.closest?.('.fpi[data-fv]'); if (i) { t.dragSpec = t.specs[+i.dataset.fv]; e.dataTransfer.setData('text/plain', t.dragSpec.name); } });
  t.el.addEventListener('click', e => {
    if (!e.target.closest('.fwm')) fq(t, '.fwmenu').hidden = true;
    if (!e.target.closest('.fx')) for (const d of t.el.querySelectorAll('.fxd')) d.remove();
    const g = e.target.closest('.eg'); if (g) return flSelect(t, {t: 'edge', i: +g.dataset.i});
    const b = e.target.closest('[data-fa]'); if (b && !e.target.isContentEditable) FLA[b.dataset.fa](t, b.dataset.fv, b, e);
    const wb = e.target.closest('button[data-wa]'); if (wb) FLWA[wb.dataset.wa](t, wb.closest('.fwb'), wb);
  });
  t.el.addEventListener('input', e => {
    const el = e.target;
    if (el.dataset.b) flBind(t, el);
    else if (el.dataset.rtool !== undefined) flRoleTools(t, el);
  });
  t.el.addEventListener('change', e => { const wb = e.target.closest('input[data-wa], select[data-wa]'); if (wb) FLWA[wb.dataset.wa](t, wb.closest('.fwb'), wb); });
  t.el.addEventListener('dblclick', e => { const nm = e.target.closest('.ftab .nm'); if (nm) { nm.contentEditable = true; nm.focus(); getSelection().selectAllChildren(nm); } });
  t.el.addEventListener('keydown', e => {
    if (e.key === 'Enter' && e.target.matches('.nm[contenteditable]')) { e.preventDefault(); e.target.blur(); }
    else if (e.key === 'Enter' && e.target.dataset.enter) FLWA[e.target.dataset.enter](t, e.target.closest('.fwb'), e.target);  // a text field of a widget: Enter does what its button does
  });
  t.el.addEventListener('focusout', e => {
    const i = e.target; if (i.dataset?.b && i.selectionStart != null) i._c = [i.selectionStart, i.selectionEnd];  // where the caret was, for the {} list
    const nm = e.target.closest?.('.ftab .nm[contenteditable=true]'); if (!nm) return;
    const f = t.doc.flows.find(x => x.id === nm.closest('.ftab').dataset.fv);
    nm.contentEditable = false; f.name = nm.textContent.trim().slice(0, 60) || f.name; flDirty(t); flHead(t);
  });
}
addEventListener('keydown', e => {
  const t = view.startsWith('flow:') && FL[view.slice(5)]; if (!t?.ready) return;
  if (e.key === 'Escape' && t.sel) flSelect(t, null);
  else if ((e.key === 'Delete' || e.key === 'Backspace') && t.sel && !e.target.closest('input, textarea, select, [contenteditable=true]')) { e.preventDefault(); flDelSel(t); }
});

// ---- what the buttons do (data-fa="name" data-fv="value") ----
const FLA = {
  tab(t, id) { if (id === t.flowId) return; t.flowId = id; t.sel = null; t.runSel = ''; flHead(t); flNodes(t); flInsp(t); flRunBtn(t); flApply(t); if (flView(t).fresh) flFit(t); },
  sw(t, id, b, e) { e.stopPropagation(); const f = t.doc.flows.find(x => x.id === id); f.on = !f.on; flDirty(t); flHead(t); },
  new(t) { const f = flNewFlow(t); t.doc.flows.push(f); flDirty(t); FLA.tab(t, f.id); },
  delflow(t, id, b, e) {
    e.stopPropagation(); const f = t.doc.flows.find(x => x.id === id);
    if (!confirm(`Delete the flow "${f.name}"?`)) return;
    t.doc.flows = t.doc.flows.filter(x => x !== f); flDirty(t);
    if (t.flowId === id) t.flowId = ''; FLA.tab(t, t.doc.flows[0].id); flHead(t);
  },
  async run(t) {
    const live = flLive(t, t.flowId);
    if (live.length) return Promise.all(live.map(r => post('/flow/stop', {project: t.slug, run: r.id}))).then(rs => rs.forEach(handle));
    await flFlush(t); t.runSel = '';
    const n = t.sel?.t === 'node' && flNode(t, t.sel.id)?.type === 'trigger' ? t.sel.id : '';
    handle(await post('/flow/run', {project: t.slug, flow: t.flowId, node: n}));
  },
  add(t, i) {
    const s = t.specs[+i];
    if (s.fresh) { const r = {id: flId('r', t.doc.roles), name: 'New role', program: '', model: '', effort: '', mode: '', folder: '', prompt: '', tools: null}; t.doc.roles.push(r); flDirty(t); flPalette(t); return flSelect(t, {t: 'role', id: r.id}); }
    const r = fq(t, '.fvp').getBoundingClientRect(), v = flView(t), c = flF(t).nodes.length % 5 * 24;
    flAddNode(t, s, flSnap((r.width / 2 - v.tx) / v.k - NODE_W / 2 + c), flSnap((r.height / 2 - v.ty) / v.k - NODE_H / 2 + c));
  },
  role(t, id) { flSelect(t, {t: 'role', id}); },
  zoom(t, how) { const r = fq(t, '.fvp').getBoundingClientRect(); how === 'fit' ? flFit(t, true) : flZoom(t, r.width / 2, r.height / 2, how === 'in' ? 1.25 : 1 / 1.25); },
  close(t) { flSelect(t, null); },
  del(t) { flDelSel(t); },
  chat(t, id) { TABS['chat:' + id] ? show('chat:' + id) : say({kind: 'warn', title: 'That chat is closed'}); },
  gate(t, allow, b) { post('/flow/gate', {project: t.slug, run: b.dataset.run, node: b.dataset.node, allow: allow === 'allow'}).then(handle); },
  stop(t, id) { post('/flow/stop', {project: t.slug, run: id}).then(handle); },
  runrow(t, id) { const r = t.runs.find(x => x.id === id); if (r.flow !== t.flowId) FLA.tab(t, r.flow); t.runSel = id; flNodes(t); flDrawer(t); flInspRun(t); },
  step(t, id) { if (flNode(t, id)) flSelect(t, {t: 'node', id}); },
  drawer(t) { t.drawer = !t.drawer; flDrawer(t); },
  dtab(t, v) { t.dtab = v; flInspRun(t); },
  mode(t, v) { flNode(t, t.sel.id).all = v === 'all'; flEdit(t); },
  keep(t, v, b) { flNode(t, t.sel.id).keep = b.checked; flDirty(t); },
  radd(t, k) {
    const n = flNode(t, t.sel.id); if (n[k].length < 20) n[k].push(k === 'rules' ? {left: '', op: 'eq', right: ''} : k === 'cases' ? {op: 'eq', right: '', label: ''} : {name: '', value: ''});
    flEdit(t);
  },
  rdel(t, v) {  // a row goes; a switch case takes its edges with it and the later cases move up one port
    const [k, i] = v.split('.'), n = flNode(t, t.sel.id), f = flF(t); n[k].splice(+i, 1);
    if (k === 'cases') f.edges = f.edges.filter(e => !(e[0] === n.id && e[3] === i)).map(e => (e[0] === n.id && /^\d+$/.test(e[3]) && +e[3] > +i ? [e[0], e[1], e[2], String(e[3] - 1)] : e));
    flEdit(t);
  },
  xp(t, v, b) {  // the data a field can read: a list under it
    const fx = b.closest('.fx'), was = fx.querySelector('.fxd'); for (const d of t.el.querySelectorAll('.fxd')) d.remove();
    if (!was) fx.insertAdjacentHTML('beforeend', flXPanel(t, flNode(t, t.sel.id)));
  },
  xi(t, x, b) {  // put {{ x }} where the caret was
    const fx = b.closest('.fx'), i = fx.querySelector('[data-b]'), [a, z] = i._c || [i.value.length, i.value.length], ins = `{{ ${x} }}`;
    i.value = i.value.slice(0, a) + ins + i.value.slice(z); i.focus(); i.setSelectionRange(a + ins.length, a + ins.length);
    i.dispatchEvent(new Event('input', {bubbles: true})); fx.querySelector('.fxd')?.remove();
  },
  xhelp(t, v, b) { const h = b.parentNode.querySelector('.fxh'); h.hidden = !h.hidden; },
  reset(t) {  // the default chart again; the widgets are placed and folded as on a first open
    if (!t.fresh || !confirm("Reset this project's chart? Flows, roles and the places of the widgets go back to the default. Runs and the project's other settings are kept.")) return;
    t.doc = JSON.parse(JSON.stringify(t.fresh)); t.flowId = t.doc.flows[0].id; Object.assign(t, {sel: null, runSel: '', views: {}, wel: {}, placed: false, cache: {}, pp: 'AGENTS.md'});
    flBuild(t); flDirty(t);
  },
  wmenu(t) { const m = fq(t, '.fwmenu'); if (m.hidden) flWMenu(t); m.hidden = !m.hidden; },
  wshow(t, id, b) { flWHide(t, id, !b.checked); },
  wall(t, how) { for (const id of Object.keys(FLW)) flWHide(t, id, how === 'hide'); flWMenu(t); },
  tidy(t) { const ids = Object.keys(FLW).filter(id => !t.doc.widgets[id].hidden); flGrid(t, ids, []); flDirty(t); flEdges(t); flFit(t, true); },
};

// ---- the inspector: the node, edge or role picked ----
const flField = (label, html, hint = '') => `<div class=ffld><span class=fl>${label}</span>${html}${hint ? `<small class=dim>${hint}</small>` : ''}</div>`;
const flIn = (b, v, a = '') => `<input data-b="${b}" value="${esc(v)}" ${a}>`;
const flTa = (b, v, rows = 4) => `<textarea data-b="${b}" rows=${rows} spellcheck=false>${esc(v)}</textarea>`;
const flSel = (b, opts, cur, a = '') => `<select data-b="${b}" ${a}>${opts.map(o => { o = [].concat(o); return `<option value="${esc(o[0])}"${o[0] === cur ? ' selected' : ''}${o[2] ? ' disabled' : ''}>${esc(o[1] ?? o[0])}</option>`; }).join('')}</select>`;
function flInsp(t) {
  const box = fq(t, '.finsp'), s = t.sel; fq(t, '.fmid').classList.toggle('open', !!s); box.hidden = !s; box.dataset.dpane = 'cfg';
  if (!s) return;
  const f = flF(t), head = (cls, icon, kind, title) => `<div class="fih ${cls}"><span class=fchip>${icon}</span><div class=fit><div class=fkind>${kind}</div><div class=fti>${esc(title)}</div></div>`
    + `<button class="ghost ico" data-fa=del title="delete (Del)">${ic('trash')}</button><button class="ghost ico" data-fa=close title="close (Esc)">${ic('x')}</button></div>`;
  if (s.t === 'edge') {
    const e = f.edges[s.i]; if (!e) { box.hidden = true; return; }
    const a = f.nodes.find(n => n.id === e[0]), b = f.nodes.find(n => n.id === e[1]);
    const pl = flPorts(a).find(p => p.id === e[3]);
    box.innerHTML = head('ft-agent', ic(FLI.agent), 'Edge', flTitle(t, a) + (pl?.label ? ` (${pl.label})` : '') + ' → ' + flTitle(t, b)) + '<div class=fib>' + flField('Label', flIn('edge.2', e[2], 'placeholder="e.g. review"'), 'Shown on the line. The next step reads the output of this one as {{ prev.text }}.')
      + (pl?.label ? `<p class=dim>Leaves by the output <b>${esc(pl.label)}</b>: data goes this way only when the node takes it.</p>` : '') + '</div>';
  } else if (s.t === 'role') {
    const r = flRole(t, s.id); if (!r) { box.hidden = true; return; }
    box.innerHTML = head('ft-agent', ic(FLI.agent), 'Role', r.name) + `<div class=fib>${flRoleFields(t, r)}</div>`; flRoleAsync(t, r);
  } else {
    const n = flNode(t, s.id); if (!n) { box.hidden = true; return; }
    box.innerHTML = head('ft-' + n.type, flIcon(t, n), FLT[n.type], flTitle(t, n)) + `<div class=fitabs></div><div class=firun></div><div class=fib>${flField('Name', flIn('node.label', n.label, 'placeholder="' + esc(flTitle(t, {...n, label: ''})) + '"'))}${flFields(t, n)}`
      + `<p class=dim>Id <code>${esc(n.id)}</code>: later steps read its output as <code>{{ ${esc(n.id)}.text }}</code> or <code>{{ ${esc(n.id)}.json.field }}</code>.</p></div>`;
    flInspRun(t);
  }
}
const flEdit = t => { flDirty(t); flNodes(t); flInsp(t); };  // the rows of the picked node changed: save, draw the chart and the inspector again
function flInspTitle(t) { const e = fq(t, '.fih .fti'), n = t.sel?.t === 'node' && flNode(t, t.sel.id), r = t.sel?.t === 'role' && flRole(t, t.sel.id); if (e && (n || r)) e.textContent = n ? flTitle(t, n) : r.name; }
const flX = inner => `<div class=fx>${inner}<button type=button class="ghost ico fxb" data-fa=xp title="insert data from earlier steps, or a helper function">{}</button></div>`;  // a field that takes {{ }}
const flHint = (t, n) => `<p class="dim fxhint">Use <code>{{ prev.text }}</code>, <code>{{ ${esc(flUp(flF(t), n.id).find(m => m.type !== 'trigger')?.id || 'id')}.json.field }}</code>… <button type=button class=lnk data-fa=xhelp>help</button>`
  + `<span class=fxh hidden>${FL_FN.map(([a, b]) => `<code>${esc(a)}</code> ${esc(b)}`).join('<br>')}</span></p>`;
function flJv(v) {  // the hint under a manual trigger's test data: [class, html]
  if (!v.trim()) return ['', 'Empty: <code>trigger.json</code> is {}.'];
  try { JSON.parse(v); return ['ok', 'Valid JSON. Read it as <code>{{ trigger.json.field }}</code>.']; } catch (e) { return ['err', 'Not valid JSON (' + esc(e.message) + '): Run will refuse.']; }
}
const flJvSet = (t, n) => { const e = fq(t, '.fjv'), [c, m] = flJv(n.data || ''); if (e) { e.className = 'fjv ' + c; e.innerHTML = m; } };
const flRowHead = (title, k, i) => `<div class=frh2>${title}<span class=fsp></span><button class="ghost ico" data-fa=rdel data-fv="${k}.${i}" title="remove">${ic('x')}</button></div>`;
const flAddBtn = (k, label) => `<button data-fa=radd data-fv=${k}>${ic('plus')}${label}</button>`;
function flFields(t, n) {
  const sel = (k, o, x) => flSel('node.' + k, o, n[k], x), inp = (k, a) => flIn('node.' + k, n[k], a), ta = (k, rows) => flTa('node.' + k, n[k], rows), k = n.kind;
  const op = (b, r) => flSel(b, FL_OPS, r.op, 'data-re') + (FL_NORIGHT.includes(r.op) ? '' : flX(flIn(b.replace(/op$/, 'right'), r.right, 'placeholder="value"')));
  if (n.type === 'trigger') return flField('Kind', sel('kind', FL_TRIG, 'data-re'))
    + (k === 'task' ? flField('When a task moves to', sel('column', FL_COLS)) + '<p class=dim>Starts the flow when it is on and a task moves into this column. <code>{{ trigger.task.title }}</code> is that task; <code>{{ trigger.json }}</code> too.</p>'
      : k === 'schedule' ? flField('At', inp('time', 'type=time')) + flField('Days', sel('days', ['daily', 'weekdays'])) + '<p class=dim>Starts the flow when it is on, at this time on this machine.</p>'
      : flField('Test data (JSON)', ta('data', 5), `<span class="fjv ${flJv(n.data || '')[0]}">${flJv(n.data || '')[1]}</span>`) + '<p class=dim>Starts when you press Run. The test data is <code>trigger.json</code> for the nodes after it.</p>');
  if (n.type === 'prompt') return flField('Text', flX(ta('text', 8))) + flHint(t, n) + '<p class=dim>Join it to an agent node: its text goes before the agent\'s task.</p>';
  if (n.type === 'gate') return flField('Question', flX(ta('text', 3))) + flHint(t, n) + '<p class=dim>The run waits here until you press Allow or Deny.</p>';
  if (n.type === 'if') return `<div class=fseg><button class="${n.all === false ? '' : 'on'}" data-fa=mode data-fv=all>Match ALL</button><button class="${n.all === false ? 'on' : ''}" data-fa=mode data-fv=any>Match ANY</button></div>`
    + n.rules.map((r, i) => `<div class=frule>${flRowHead('<b>Condition ' + (i + 1) + '</b>', 'rules', i)}${flX(flIn(`node.rules.${i}.left`, r.left, 'placeholder="value, e.g. {{ prev.text }}"'))}<div class=frow>${op(`node.rules.${i}.op`, r)}</div></div>`).join('')
    + flAddBtn('rules', 'Add condition') + flHint(t, n) + `<p class=dim>Goes out by <b>true</b> when ${n.all === false ? 'any' : 'all'} of the conditions hold, else by <b>false</b>. Numbers compare as numbers.</p>`;
  if (n.type === 'switch') return flField('Value', flX(inp('value', 'placeholder="e.g. {{ prev.json.status }}"')))
    + n.cases.map((c, i) => `<div class=frule>${flRowHead('<b>Case ' + (i + 1) + '</b>', 'cases', i)}<div class=frow>${op(`node.cases.${i}.op`, c)}</div>${flIn(`node.cases.${i}.label`, c.label, 'placeholder="label (shown on the output)"')}</div>`).join('')
    + flAddBtn('cases', 'Add case') + flHint(t, n) + '<p class=dim>The first case the value fits takes it. <b>else</b> is always there, for the rest.</p>';
  if (n.type === 'set') return n.fields.map((f, i) => `<div class=frule>${flRowHead(flIn(`node.fields.${i}.name`, f.name, 'placeholder="field name"'), 'fields', i)}${flX(flIn(`node.fields.${i}.value`, f.value, 'placeholder="value or {{ expression }}"'))}</div>`).join('')
    + flAddBtn('fields', 'Add field') + `<label class=chk><input type=checkbox data-fa=keep${n.keep ? ' checked' : ''}>Keep the fields that came in</label>` + flHint(t, n)
    + `<p class=dim>Makes an object: later nodes read <code>{{ ${esc(n.id)}.json.name }}</code>. A value that is exactly one <code>{{ }}</code> keeps its type (an object, a number). A field with no name is dropped.</p>`;
  if (n.type === 'agent') return flField('Role', sel('role', [['', 'Pick a role…'], ...t.doc.roles.map(r => [r.id, r.name])], 'data-re') + (n.role ? `<button data-fa=role data-fv="${esc(n.role)}">${ic('edit')}Edit the role</button>` : ''))
    + flField('Task', flX(ta('task', 6))) + flHint(t, n) + flField('Output', sel('output', [['text', 'Text'], ['json', 'JSON object']]), `With JSON, the agent answers with an object and later nodes read <code>{{ ${esc(n.id)}.json.field }}</code>.`)
    + '<p class=dim>The agent runs as a chat: open it from the node to talk to it. Its output is its last reply.</p>';
  return flField('Kind', sel('kind', FL_ACT, 'data-re'))
    + (k === 'task_new' || k === 'task_status' ? flField(k === 'task_new' ? 'In column' : 'Move to column', sel('state', FL_COLS)) : '')
    + (k === 'task_status' ? flField('Task path', flX(inp('path', 'placeholder="empty: the task of the trigger"'))) : flField('Title', flX(inp('title'))) + flField('Text', flX(ta('body', 4)))) + flHint(t, n);
}
const flUp = (f, id) => { const seen = [], q = [id]; while (q.length) { const x = q.shift(); for (const e of f.edges) if (e[1] === x && !seen.includes(e[0])) { seen.push(e[0]); q.push(e[0]); } } return seen.map(i => f.nodes.find(n => n.id === i)).filter(n => n && n.type !== 'prompt'); };  // nodes that lead to id, nearest first
const flPv = v => (typeof v === 'string' ? v : JSON.stringify(v) ?? '').replace(/\s+/g, ' ').slice(0, 48);
const flFlat = (o, pre, deep = 2) => Object.entries(o).filter(([k]) => k !== 'port').flatMap(([k, v]) => [[pre + '.' + k, v], ...(deep > 1 && v && typeof v === 'object' && !Array.isArray(v) ? flFlat(v, pre + '.' + k, deep - 1) : [])]);  // the paths of data, two levels deep
const flSuffix = n => n.type === 'set' ? ['text', ...n.fields.filter(f => f.name).map(f => 'json.' + f.name)] : n.type === 'if' ? ['text', 'json.result'] : n.type === 'switch' ? ['text', 'json.value', 'json.case']
  : n.type === 'agent' && n.output === 'json' ? ['text', 'json'] : n.type === 'trigger' ? ['json'] : ['text'];
function flData(t, n) {  // what a field of node n can read: [{h, items: [[expression, preview]]}]; real values from the run shown, else what each kind of node gives
  const f = flF(t), run = flRun(t), ups = flUp(f, n.id), G = [];
  const ent = (m, pre) => { const o = flOut(run, m.id); return o ? flFlat(o, pre).slice(0, 14) : flSuffix(m).map(x => [pre + '.' + x, '']); };
  const pe = f.edges.find(e => e[1] === n.id && flNode(t, e[0])?.type !== 'prompt'), p = pe && flNode(t, pe[0]);
  if (p) G.push({h: 'prev: ' + flTitle(t, p), items: ent(p, 'prev')});
  const tn = ups.find(m => m.type === 'trigger');
  if (tn) {
    let d = {}; try { d = JSON.parse(tn.data) || {}; } catch { /* invalid test data: no keys */ }
    G.push({h: 'trigger', items: run?.trigger ? flFlat(run.trigger, 'trigger').filter(([k]) => k !== 'trigger.node') : [['trigger.kind', tn.kind], ['trigger.json', ''], ...(tn.kind === 'task' ? [['trigger.task.title', ''], ['trigger.task.path', '']] : Object.keys(d).map(k => ['trigger.json.' + k, d[k]]))]});
  }
  for (const m of ups) if (m.type !== 'trigger') G.push({h: `${flTitle(t, m)} (${m.id})`, items: ent(m, m.id)});
  return [...G, {h: 'Helper functions', items: FL_FN}];
}
const flXPanel = (t, n) => '<div class=fxd>' + flData(t, n).map(g => `<h6>${esc(g.h)}</h6>` + g.items.map(([x, v]) => `<button type=button data-fa=xi data-fv="${esc(x)}"><code>${esc(x)}</code><span class=dim>${esc(flPv(v))}</span></button>`).join('')).join('') + '</div>';
function flBind(t, el) {  // an input with data-b="node.text" (or "node.rules.0.left"): write it to the picked node, role or edge; data-re draws the inspector again
  const [obj, ...path] = el.dataset.b.split('.'), s = t.sel, key = path.pop(); if (!s) return;
  let o = obj === 'node' ? flNode(t, s.id) : obj === 'role' ? flRole(t, s.id) : flF(t).edges[s.i];
  for (const k of path) o = o?.[k];
  if (!o) return;
  o[key] = el.value;
  if (obj === 'role' && key === 'program') Object.assign(o, {model: '', effort: '', mode: ''});  // they belong to the agent
  if (obj === 'role' && key === 'model') o.effort = '';
  flDirty(t); flNodes(t); if (obj === 'role') flPalette(t);
  if (obj === 'node' && key === 'data') flJvSet(t, o);
  if ('re' in el.dataset) flInsp(t); else flInspTitle(t);
}
const flPretty = x => { try { return JSON.stringify(JSON.parse(x), null, 2); } catch { return x; } };
function flInspRun(t) {  // under the title of a node: what the shown run did there. Tabs Settings, Input (what it was given) and Output (what it handed on) once it ran
  const box = fq(t, '.firun'); if (!box) return;
  const run = flRun(t), n = t.sel?.t === 'node' && flNode(t, t.sel.id), s = n && run?.steps[n.id], ran = s && s.state !== 'pending', tab = ran ? t.dtab || 'cfg' : 'cfg';
  const pre = (x, cls = '') => `<pre class="fout ${cls}">${esc(x)}</pre>`, none = x => `<p class=dim>${x}</p>`, skip = s?.state === 'skipped';
  fq(t, '.finsp').dataset.dpane = tab;
  fq(t, '.fitabs').innerHTML = ran ? [['cfg', 'Settings'], ['in', 'Input'], ['out', 'Output']].map(([k, l]) => `<button class="${tab === k ? 'on' : ''}" data-fa=dtab data-fv=${k}>${l}</button>`).join('') : '';
  box.innerHTML = !ran ? none('Run the flow to see data here.') : flStepHead(run, n.id, s, n.type) + (s.warn ? `<p class=fwarn>could not work out: ${esc(s.warn)}</p>` : '')
    + (tab === 'cfg' ? '' : tab === 'in' ? s.in ? pre(flPretty(s.in)) : none(n.type === 'trigger' ? 'A trigger takes no input.' : skip ? 'Not taken: no data came here.' : 'No input was recorded.')
      : s.state === 'failed' ? pre(s.out, 'err') : s.out ? pre(flPretty(s.out)) : none(skip ? 'Not taken: no data came here.' : 'No output yet.'));
}
const flStepHead = (run, id, s, type) => `<div class=frh>${flBadge(s.state)}${s.ms ? `<span class=dim>${flFmt(s.ms)}</span>` : s.state === 'running' || s.state === 'waiting' ? `<span class=dim>${flSince(s.t0)}</span>` : ''}<span class=fsp></span>`
  + `${s.chat ? `<button data-fa=chat data-fv="${s.chat}">${ic('msg')}Open chat</button>` : ''}${type === 'gate' && s.state === 'waiting' ? flGateBtns(run, id) : ''}</div>`;
const flStep = (run, id, s, type) => flStepHead(run, id, s, type) + (s.warn ? `<p class=fwarn>could not work out: ${esc(s.warn)}</p>` : '')
  + (type !== 'trigger' && flText(s) ? `<pre class="fout${s.state === 'failed' ? ' err' : ''}">${esc(flText(s))}</pre>` : '');

// ---- roles ----
function flRoleFields(t, r) {
  const a = flProg(t, r), used = t.doc.flows.flatMap(f => f.nodes).filter(n => n.type === 'agent' && n.role === r.id).length, def = t.agents.find(x => x.name === t.def);
  return flField('Name', flIn('role.name', r.name))
    + flField('Agent', flSel('role.program', [['', 'Default' + (def ? ` (${def.label})` : '')], ...t.agents.map(x => [x.name, x.label + (x.here ? '' : ' (not installed)'), !x.here])], r.program, 'data-re'))
    + '<div class=fmodels><p class=dim>loading models…</p></div>'
    + flField('Permissions', flSel('role.mode', [['', 'Agent default'], ...(a?.modes || []).map(m => [m, CHAT_MODES[m] || m])], r.mode))
    + flField('Folder', flSel('role.folder', [['', 'Project folder'], ...t.repos.map(x => [x, 'Repo ' + x]), ...(r.folder && !t.repos.includes(r.folder) ? [r.folder] : [])], r.folder))
    + flField('Prompt', flTa('role.prompt', r.prompt, 7), 'Added to the system prompt of its chats, below the main prompt and the project notes.')
    + flField('Tools (MCP servers)', '<div class=frtools><p class=dim>loading…</p></div>')
    + `<p class=dim>${used ? `Used by ${used} node${used > 1 ? 's' : ''}.` : 'No node uses it yet.'}</p>`;
}
function flRoleAsync(t, r) {  // the model list and the MCP names come from the server: fill them in when they arrive
  const ag = flProg(t, r)?.name || '';
  flGet(t, `/flow/models?project=${encodeURIComponent(t.slug)}&agent=${encodeURIComponent(ag)}`).then(d => {
    const box = t.sel?.id === r.id && fq(t, '.fmodels'); if (!box) return;
    const ms = d.models || [], cur = ms.find(m => m.id === r.model) || ms.find(m => m.default), effs = cur?.efforts || [];
    box.innerHTML = flField('Model', flSel('role.model', [['', 'Agent default'], ...ms.map(m => [m.id, m.label || m.id]), ...(r.model && !ms.some(m => m.id === r.model) ? [r.model] : [])], r.model, 'data-re'))
      + (effs.length ? flField('Effort', flSel('role.effort', [['', 'Agent default'], ...effs], r.effort)) : '') + (d.error ? `<small class=err>${esc(d.error)}</small>` : '');
  }).catch(() => {});
  flMcpNames(t).then(names => {
    const box = t.sel?.id === r.id && fq(t, '.frtools'); if (!box) return;
    box.innerHTML = `<label class=chk><input type=checkbox data-rtool=""${r.tools === null ? ' checked' : ''}>All servers</label>`
      + names.map(n => `<label class=chk><input type=checkbox data-rtool="${esc(n)}"${r.tools === null ? ' disabled checked' : r.tools.includes(n) ? ' checked' : ''}>${esc(n)}${n === 'dashboard' ? '<span class=dim>tasks and pages</span>' : ''}</label>`).join('');
  });
}
const flMcpNames = t => flGet(t, '/data?src=ai.mcp').then(d => ['dashboard', ...(d.own || []).map(o => o.name)]).catch(() => ['dashboard']);
async function flRoleTools(t, el) {  // the "All servers" box makes tools null (all); the others pick names
  const r = flRole(t, t.sel?.id); if (!r) return;
  if (el.dataset.rtool === '') r.tools = el.checked ? null : await flMcpNames(t);
  else r.tools = el.checked ? [...(r.tools || []), el.dataset.rtool] : (r.tools || []).filter(x => x !== el.dataset.rtool);
  flDirty(t); flRoleAsync(t, r);
}

// ---- runs drawer ----
function flDrawer(t) {
  const box = fq(t, '.fdrawer'), run = flRun(t), live = flLive(t).length; box.classList.toggle('shut', !t.drawer);
  const rows = t.runs.map(r => `<div class="frr${r.id === run?.id ? ' on' : ''}" data-fa=runrow data-fv="${esc(r.id)}">${flBadge(r.state)}<span>${esc(r.flow_name)}</span><span class=dim>${esc(flTrig(r))}</span><span class=dim>${flAgo(r.at)}</span>`
    + `<span>${r.state === 'running' || r.state === 'waiting' ? flSince(r.at) : flFmt(r.ms)}</span></div>`).join('');
  let det = '<p class=dim>No runs yet. Press Run.</p>';
  if (run) {
    const f = t.doc.flows.find(x => x.id === run.flow), steps = Object.entries(run.steps).sort((a, b) => (a[1].t0 || 1e12) - (b[1].t0 || 1e12));
    det = `<div class=frh><b>${esc(run.flow_name)}</b><span class=dim>${esc(flTrig(run))}</span><span class=fsp></span>${flBadge(run.state)}`
      + (run.state === 'running' || run.state === 'waiting' ? `<button data-fa=stop data-fv="${esc(run.id)}">${ic(FLI.stop)}Stop</button>` : '') + '</div>' + (run.error ? `<p class=err>${esc(run.error)}</p>` : '')
      + steps.map(([id, s]) => { const n = f?.nodes.find(x => x.id === id);
        return `<div class="fstep${s.state === 'pending' || s.state === 'skipped' ? ' dimmed' : ''}"><div class=fsh data-fa=step data-fv="${esc(id)}"><span class="fchip ft-${n?.type || 'action'}">${n ? flIcon(t, n) : ''}</span><span class=nm>${esc(n ? flTitle(t, n) : id)}</span></div>${flStep(run, id, s, n?.type)}</div>`; }).join('');
  }
  box.innerHTML = `<div class=fdh data-fa=drawer>${ic(FLI.clock)}<b>Runs</b><span>${t.runs.length}${live ? ` · ${live} going` : ''}</span><span class=fsp></span>${ic('chev')}</div>`
    + `<div class=fdb><div class=frl>${rows || '<p class=dim style="padding:8px 12px">none</p>'}</div><div class=frd>${det}</div></div>`;
}
setInterval(() => { for (const e of document.querySelectorAll('.flowtab [data-since]')) e.textContent = flFmt(Math.max(0, Date.now() - e.dataset.since * 1000)); }, 1000);

// ---- widgets: cards on the chart for the other settings of the project; each fetches when first opened and saves through its route ----
// scope: where the setting lives: 'project' (this project's files) or 'machine' (every project; the client-side ones are kept in this browser)
const flWText = (note, text, rows = 7) => `<p class=dim>${note}</p><textarea class=fwt rows=${rows} spellcheck=false>${esc(text)}</textarea>`;
const flInP = (t, s) => s === t.slug || s.startsWith(t.slug + '/');  // a scope of this project: itself or one of its repos
const flKV = rows => '<div class=fwkv>' + rows.map(([k, v]) => `<span class=dim>${k}</span><code>${esc(v)}</code>`).join('') + '</div>';
const flAdd = (id, ph, extra, btn) => `<div class=fwr><input class=fwc data-enter="${id}" placeholder="${ph}">${extra}<button data-wa="${id}">${btn}</button></div>`;
const FLW = {
  prompt: {title: 'Prompts', icon: 'edit', scope: 'machine', load: t => flGet(t, '/prompts'), html: (t, d) => {
    const p = d.prompts.find(x => x.name === t.pp) || d.prompts[0];
    return `<div class=fwr><select class=fwsel data-wa=prompt.pick title="the dashboard's prompts: files in the store">${d.prompts.map(x => opt(x.name, x.name + (x.custom ? ' (custom)' : ''), p.name)).join('')}</select></div>`
      + flWText(esc(p.about) + (p.name === 'AGENTS.md' ? '<br>Goes to every agent tab, in every project.' : ''), p.text, 9)
      + `<div class=fwa><button class=primary data-wa=prompt.save>Save</button><button data-wa=prompt.reset${p.custom ? '' : ' disabled'} title="put back the dashboard's text">Reset</button>${badge(p.custom ? 'warn' : 'ok', p.custom ? 'custom' : 'default')}</div>`; }},
  notes: {title: 'Project notes', icon: 'pages', scope: 'project', load: t => flGet(t, '/prompts'), html: (t, d) => { const p = d.projects.find(x => x.slug === t.slug);
    return flWText('Facts about this project for its agents (team, systems, links): below the main prompt.', p?.text || '', 6) + '<div class=fwa><button class=primary data-wa=notes.save>Save</button></div>'; }},
  agents: {title: 'Agent defaults', icon: 'spark', scope: 'machine', load: t => flGet(t, '/ai/status'), html: (t, d) => '<p class=dim>The agent every AI button starts, and each one\'s command line (env vars, program, flags) for new tabs.</p>'
    + (d.agents.filter(a => a.installed).map(a => `<div class=fwr><label class=fwl><input type=radio name="fwag-${esc(t.slug)}" value="${esc(a.name)}" data-wa=agents.use${a.name === d.agent ? ' checked' : ''}>${ic(a.icon || 'spark', a.color)}${esc(a.label)}</label>`
      + `<input class=fwc value="${esc(a.cmd)}" placeholder="${esc(a.name)}" title="command line for new ${esc(a.label)} tabs"><button data-wa=agents.cmd data-fv="${esc(a.name)}">Save</button></div>`).join('') || '<p class=dim>No agent is installed.</p>')},
  mcp: {title: 'Tools (MCP)', icon: 'mcp', scope: 'machine', load: t => flGet(t, '/data?src=ai.mcp'), html: (t, d) => {
    if (d.error !== undefined || d.empty !== undefined) return `<p class=dim>${esc(d.error ?? d.empty)}</p>`;
    const own = d.own || [], name = n => `<span class=mname>${ic('spark')}${esc(n)}</span>`;
    return '<p class=dim>Servers for new dashboard tabs. A role takes all of them or some (its Tools).</p>'
      + own.map(o => `<div class=fwr>${name(o.name)}<code class=fwcode title="${esc(o.line)}">${esc(o.line)}</code><button class="ghost ico" data-wa=mcp.del data-fv="${esc(o.name)}" title="remove it">${ic('x')}</button></div>`).join('')
      + '<div class=fwr><input class=fwn placeholder="name"><input class=fwc placeholder="command, or https://…/mcp"><button data-wa=mcp.add>Add</button></div>'
      + d.agents.map(a => `<h5>${esc(a.label)}</h5><div class=fwchk>` + ['dashboard', ...own.map(o => o.name)].map(n => `<label><input type=checkbox data-wa=mcp.use data-agent="${esc(a.name)}" data-server="${esc(n)}"${(n === 'dashboard' ? a.dashboard : !(a.hidden || []).includes(n)) ? ' checked' : ''}>${esc(n)}</label>`).join('') + '</div>').join('');
  }},
  repos: {title: 'Repos & tasks', icon: 'tasks', scope: 'project', load: async () => ({}), html: t => {
    const total = Math.max(1, ...Object.values(t.columns));
    return `<h5>Task board</h5>` + FL_COLS.map(c => `<div class=fwr><button class=ghost data-wa=repos.board title="open the Tasks board">${c}</button><span class=fwbar><i style="width:${100 * t.columns[c] / total}%"></i></span><b>${t.columns[c]}</b></div>`).join('')
      + '<h5>Repos</h5>' + (t.repos.length ? `<div class=fwchips>${t.repos.map(r => `<span class=chip>${esc(r)}</span>`).join('')}</div>` : '<p class=dim>No repos in this project\'s folder.</p>'); }},
  storage: {title: 'Storage', icon: FLI.db, scope: 'machine', load: t => flGet(t, '/api/store'), html: (t, d) => '<p class=dim>Where tasks, pages and prompts live, for every project on this machine. A synced folder shares them with your other computers.</p>'
    + `<div class=fwr><input class=fwc value="${esc(d.store)}" placeholder="${esc(d.conf || '~/Sync/dashboard')}" title="empty: the config file's [work] store"><button class=primary data-wa=storage.save>Save</button></div><p class=dim>This project's folder: <code>${esc(d.homes[t.slug] || '')}</code></p>`},
  tabs: {title: 'Agent tabs', icon: 'msg', scope: 'machine', load: async () => ({}), html: () => '<p class=dim>Kept in this browser, for all projects.</p>'
    + `<label class=fwr><span class=fwk>Own git worktree<small class=dim>a new repo tab works in its own worktree and branch (agent/&lt;tab&gt;)</small></span><input type=checkbox data-wa=tabs.worktree${SET.worktree ? ' checked' : ''}></label>`},
  term: {title: 'Terminal', icon: 'shell', scope: 'machine', load: async () => ({}), html: () => '<p class=dim>Options of the shell tabs, kept in this browser.</p>' + TERM_FIELDS.map(([k, l, , inp]) => {
    const v = SET.term[k], a = `data-wa=term.set data-fv=${k}`;
    return `<label class=fwr><span class=fwk>${l}</span>` + (inp === 'check' ? `<input type=checkbox ${a}${v ? ' checked' : ''}>`
      : typeof inp[0] === 'number' ? `<input type=number ${a} min=${inp[0]} max=${inp[1]} step=${inp[2]} value="${esc(v)}">`
      : `<select ${a}>${(inp.includes(v) ? inp : [v, ...inp]).map(x => opt(String(x), String(x), String(v))).join('')}</select>`) + '</label>';
  }).join('') + '<div class=fwa><button data-wa=term.reset>Reset to defaults</button></div>'},
  look: {title: 'Appearance', icon: 'look', scope: 'machine', load: async () => ({}), html: () => '<p class=dim>Kept in this browser.</p>'
    + `<label class=fwr><span class=fwk>Theme<small class=dim>System follows the computer's light or dark setting</small></span><select data-wa=look.theme>${[['', 'System'], ['light', 'Light'], ['dark', 'Dark']].map(([v, l]) => opt(v, l, SET.theme)).join('')}</select></label>`},
  tasks: {title: 'Tasks', icon: 'tasks', scope: 'project', load: async t => (await getJSON('/api/items')).filter(i => flInP(t, i.scope)), html: (t, d) => {
    const n = c => d.filter(i => i.state === c).length, rank = i => FL_COLS.slice().reverse().indexOf(i.state), done = d.filter(i => i.state === 'done').sort((a, b) => b.mtime - a.mtime);
    const list = [...d.filter(i => i.state !== 'done').sort((a, b) => rank(a) - rank(b) || b.mtime - a.mtime), ...done.slice(0, 5)];
    return `<div class=fwchips>${FL_COLS.map(c => badge(c === 'doing' ? 'warn' : c === 'done' ? 'ok' : '', `${c} ${n(c)}`)).join('')}</div>`
      + list.map(i => `<div class=fwr><button class="ghost fwtl" data-wa=tasks.open data-fv="${esc(i.path)}" title="open it on the Tasks board"><span class=fwtt>${i.id ? `#${i.id} ` : ''}${esc(i.title)}</span></button>`
        + `<select class=fwmv data-wa=tasks.move data-fv="${esc(i.path)}" title="move to">${FL_COLS.map(c => opt(c, c, i.state)).join('')}</select></div>`).join('')
      + (done.length > 5 ? `<p class=dim>${done.length - 5} older done</p>` : '') + (d.length ? '' : '<p class=dim>No tasks yet.</p>')
      + flAdd('tasks.new', 'New task', `<select class=fwcol>${['backlog', 'todo', 'doing'].map(c => opt(c, c, 'todo')).join('')}</select>`, 'Add'); }},
  kb: {title: 'Knowledge base', icon: 'pages', scope: 'project', load: async t => (await getJSON('/api/docs')).filter(x => flInP(t, x.scope)), html: (t, d) =>
    d.map(x => `<div class=fwr><button class="ghost fwtl" data-wa=kb.open data-fv="${esc(x.path)}" title="${esc(x.path)}"><span class=fwtt>${esc(x.title || x.name)}</span></button>${x.scope !== t.slug ? `<span class=chip>${esc(x.scope.slice(t.slug.length + 1))}</span>` : ''}</div>`).join('')
    + (d.length ? '' : '<p class=dim>No pages yet.</p>') + flAdd('kb.new', 'New page', '', 'Add')},
  chats: {title: 'Agent chats', icon: 'spark', scope: 'project', load: async () => ({}), html: t => {
    const ags = t.agents.filter(a => a.here);
    return `<div class=fwcl></div><div class=fwr><select class=fwag title="the agent of the new chat">${ags.map(a => opt(a.name, a.label, t.def)).join('')}</select><button data-wa=chats.new title="a chat in the project's folder">${ic('plus')}New agent chat</button></div>`; }},
  links: {title: 'Links', icon: 'links', scope: 'machine', load: () => getJSON('/data?src=links.links&fresh=1'), html: (t, d) => {
    if (d.error !== undefined) return `<p class=dim>${esc(d.error)}</p>`;
    return d.items.map(l => `<div class=fwr><a class=fwtl href="${esc(l.url)}" target=_blank rel=noopener title="${esc(l.url)}"><span class=fwtt>${esc(l.name)}</span></a><span class="dim fwtt">${esc(l.note)}</span>`
        + (l.own !== undefined ? `<button class="ghost ico" data-wa=links.del data-fv=${l.own} title="remove this link">${ic('x')}</button>` : '') + '</div>').join('')
      + (d.items.length ? '' : '<p class=dim>No links yet.</p>')
      + '<div class=fwr><input class=fwn data-enter=links.add placeholder="name"><input class=fwc data-enter=links.add placeholder="https://…"></div>'
      + '<div class=fwr><input class=fwc data-enter=links.add placeholder="note"><button data-wa=links.add>Add link</button></div>'
      + `<p class=dim>Added here: <code>${esc(d.file)}</code></p>`; }},
  proj: {title: 'Project', icon: 'repos', scope: 'project', load: t => flGet(t, '/prompts'), html: (t, d) => { const p = d.projects.find(x => x.slug === t.slug);
    return flKV([['Name', p?.name], ['Folder', p?.path], ['Store folder', p?.home], ['Notes file', p?.file], ['Flow file', t.file]])
      + `<div class=fwa><button data-wa=proj.shell>${ic('shell')}New shell</button><span class=fsp></span><button data-wa=proj.close title="end its tabs; its files stay">Close</button><button data-wa=proj.remove title="drop it from the list; its files stay">Remove</button></div>`; }},
};
function flChats(t) {  // the list of the chats of this project, from the page's own chat state
  const box = t.wel.chats.querySelector('.fwcl'); if (!box) return;
  const cs = Object.values(chats).filter(c => c.project === t.slug); t.chatSig = flChatSig(t);
  box.innerHTML = cs.map(c => `<div class=fwr data-chat="${esc(c.id)}"><span class="tdot ${c.needs() ? 'ask' : c.busy() ? 'busy' : ''}" title="${esc(c.state())}">${ic(AGENTS[c.agent]?.icon || 'spark', AGENTS[c.agent]?.color)}</span>`
    + `<span class=fwtt title="${esc(AGENTS[c.agent]?.label || c.agent)}: ${esc(c.name)}">${esc(c.name)}</span>${badge(c.m.st === 'ask' ? 'warn' : c.m.st === 'busy' ? 'ok' : '', esc(c.m.st))}`
    + `<button class=ghost data-wa=chats.open data-fv="${esc(c.id)}" title="show the tab">Open</button><button class="ghost ico" data-wa=chats.close data-fv="${esc(c.id)}" title="close the chat">${ic('x')}</button></div>`).join('')
    || '<p class=dim>No chat is open in this project.</p>';
}
async function flWLoad(t, id, push = false) {  // push: the card may change its height, the ones under it move
  const w = FLW[id], el = t.wel[id], body = el.querySelector('.fwb'), h0 = el.offsetHeight; if (t.doc.widgets[id].hidden) return;
  try { body.innerHTML = w.html(t, await w.load(t)); } catch (e) { body.innerHTML = `<p class=err>${esc(e)}</p>`; }
  if (id === 'chats') flChats(t);
  push ? flPush(t, id, h0) : flEdges(t);
}
const flWPost = (t, id, path, body) => post(path, body).then(r => { handle(r); if (r.toast?.kind !== 'err') { t.cache = {}; flWLoad(t, id, true); } });
const flWQuiet = (t, id, path, body) => post(path, body).then(r => { if (r.toast) say(r.toast); else flWLoad(t, id, true); });  // a new task or page answers "open it": the chart stays
const flWText1 = b => b.querySelector('textarea').value, flWIn = b => b.querySelector('input.fwc').value;
const flAsk = (m, f) => confirm(m) && f(), flName = t => PROJECTS.find(p => p.slug === t.slug)?.name || t.slug;
const FLWA = {  // widget actions: fn(tab, body of the widget, the control)
  'prompt.pick': (t, b, c) => { t.pp = c.value; flWLoad(t, 'prompt', true); },
  'prompt.save': (t, b) => flWPost(t, 'prompt', '/prompts', {name: t.pp, text: flWText1(b)}),
  'prompt.reset': (t) => flWPost(t, 'prompt', '/prompts', {name: t.pp, text: ''}),
  'notes.save': (t, b) => flWPost(t, 'notes', '/project/notes', {slug: t.slug, text: flWText1(b)}),
  'agents.use': (t, b, c) => flWPost(t, 'agents', '/agent/use', {agent: c.value}),
  'agents.cmd': (t, b, c) => flWPost(t, 'agents', '/ai/cmd', {agent: c.dataset.fv, cmd: c.closest('.fwr').querySelector('input.fwc').value}),
  'mcp.add': (t, b) => flWPost(t, 'mcp', '/ai/mcp/add', {name: b.querySelector('.fwn').value, cmd: flWIn(b)}),
  'mcp.del': (t, b, c) => flWPost(t, 'mcp', '/ai/mcp/del', {name: c.dataset.fv}),
  'mcp.use': (t, b, c) => flWPost(t, 'mcp', c.dataset.server === 'dashboard' ? '/ai/mcp' : '/ai/mcp/use', {agent: c.dataset.agent, server: c.dataset.server, on: c.checked}),
  'repos.board': (t) => { W.project = t.slug; saveW(); show('tasks'); },
  'storage.save': (t, b) => flWPost(t, 'storage', '/store', {store: flWIn(b)}),
  'tabs.worktree': (t, b, c) => SETTERS.worktree(c),  // the settings of Settings → Agent tabs, Terminal, Appearance: their own setters
  'term.set': (t, b, c) => SETTERS.term({dataset: {termKey: c.dataset.fv}, type: c.type, checked: c.checked, value: c.value}),  // Settings → Terminal's setter reads an input like this
  'term.reset': (t) => { SET.term = TERM_DEFAULTS(); saveSet(); applyTermOpts(); flWLoad(t, 'term'); },
  'look.theme': (t, b, c) => SETTERS.theme(c),
  'tasks.open': (t, b, c) => { focusItem = c.dataset.fv; W.project = t.slug; saveW(); show('tasks'); },
  'tasks.move': (t, b, c) => flWPost(t, 'tasks', '/item/status', {path: c.dataset.fv, state: c.value}),
  'tasks.new': (t, b) => { const i = b.querySelector('input.fwc'); if (i.value.trim()) flWQuiet(t, 'tasks', '/item/new', {title: i.value, scope: t.slug, state: b.querySelector('.fwcol').value}); },
  'kb.open': (t, b, c) => { doc = c.dataset.fv; W.project = t.slug; saveW(); show('pages'); },
  'kb.new': (t, b) => { const i = b.querySelector('input.fwc'); if (i.value.trim()) flWQuiet(t, 'kb', '/kb/new', {scope: t.slug, title: i.value}); },
  'chats.open': (t, b, c) => show('chat:' + c.dataset.fv),
  'chats.close': (t, b, c) => TABS['chat:' + c.dataset.fv]?.close(),
  'chats.new': (t, b) => post('/agent', {kind: 'root', project: t.slug, agent: b.querySelector('.fwag').value}).then(r => { if (r.toast) say(r.toast); }),  // the tab joins the list; no jump away from the chart
  'links.add': (t, b) => { const [name, url, note] = [...b.querySelectorAll('input')].map(i => i.value); if (url.trim()) flWPost(t, 'links', '/links/add', {name, url, note}); },
  'links.del': (t, b, c) => flWPost(t, 'links', '/links/remove', {own: +c.dataset.fv}),
  'proj.shell': (t) => post('/shell', {project: t.slug}).then(r => { if (r.toast) say(r.toast); }),
  'proj.close': (t) => flAsk(`Close ${flName(t)}? Its tabs stop.`, () => post('/projects/close', {slug: t.slug}).then(handle)),
  'proj.remove': (t) => flAsk(`Remove ${flName(t)} from the list? Its tabs stop; its files stay.`, () => post('/projects/remove', {slug: t.slug}).then(handle)),
};
