// Flow tab (dash/ext/flow.py): per project one node chart ('flow:<slug>' tab): flows of trigger, prompt, agent, gate and action nodes joined by
// edges, the roles (agents) they use, and widgets: cards on the same canvas that edit the project's other settings through the routes
// Settings uses. The chart is saved whole after each edit (/flow/save); runs are the server's, they arrive as 'flow' events.
PATHS.flow = 'M5 3h4a2 2 0 0 1 2 2v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2zM7 11v4a2 2 0 0 0 2 2h4M15 13h4a2 2 0 0 1 2 2v4a2 2 0 0 1-2 2h-4a2 2 0 0 1-2-2v-4a2 2 0 0 1 2-2z';
const FLI = {trigger: 'M13 2L3 14h9l-1 8 10-12h-9z', prompt: 'M4 6h16M4 12h16M4 18h10', agent: 'M12 8V4H8M4 8h16v12H4zM2 14h2M20 14h2M9 13v2M15 13v2',
  gate: 'M12 3L4 6v6c0 5 3.5 8 8 9 4.5-1 8-4 8-9V6zM9 12l2 2 4-4', action: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM10 8l4 4-4 4',
  play: 'M6 4v16l14-8z', stop: 'M6 6h12v12H6z', minus: 'M5 12h14', fit: 'M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5', check: 'M5 13l4 4L19 7',
  clock: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 7v5l3 2', db: 'M12 3c4.4 0 8 1.3 8 3s-3.6 3-8 3-8-1.3-8-3 3.6-3 8-3zM4 6v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3'};
const FLT = {trigger: 'Trigger', prompt: 'Prompt', agent: 'Agent', gate: 'Gate', action: 'Action'};
const FL_TRIG = [['manual', 'Button (manual)'], ['task', 'Task moves to a column'], ['schedule', 'Schedule']];
const FL_ACT = [['task_new', 'New task'], ['task_status', 'Move a task'], ['note_new', 'New page'], ['notify', 'Notify me']];
const FL_COLS = ['backlog', 'todo', 'doing', 'done'];
const FL_HINT = 'Templates: <code>{{trigger.task.title}}</code> <code>{{trigger.task.path}}</code> <code>{{prev.text}}</code> <code>{{&lt;node id&gt;.text}}</code>';
const FL_LVL = {ok: 'ok', failed: 'bad', denied: 'bad', waiting: 'warn'};
const FL_NS = 'http://www.w3.org/2000/svg', NODE_W = 196, NODE_H = 64, FL_WW = 330;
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
const flBadge = s => badge(FL_LVL[s] || '', esc(s));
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
  if (n.type === 'prompt' || n.type === 'gate') return (n.text || '').replace(/\s+/g, ' ').slice(0, 60) || 'empty';
  return n.kind === 'task_new' ? 'in ' + n.state : n.kind === 'task_status' ? 'to ' + n.state : (n.title || '').slice(0, 40);
}
function flIcon(t, n) { const a = n.type === 'agent' && flProg(t, flRole(t, n.role)); return a ? ic(a.icon || 'spark', a.color) : ic(FLI[n.type]); }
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
  const p = PROJECTS.find(x => x.slug === slug), t = FL[slug] = TABS[key] = {slug, project: slug, name: 'Flow', runs: [], cache: {}, views: {}, wel: {}, wh: {}, drawer: true, sel: null, runSel: '',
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
    Object.assign(t, {doc: d.doc, runs: d.runs, agents: d.agents, repos: d.repos, columns: d.columns, def: d.default, file: d.file, ready: true});
    if (!t.doc.flows.length) t.doc.flows.push(flNewFlow(t));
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
async function flMeta(t) {  // the task counts and repos of the widget
  const d = await getJSON('/flow?project=' + encodeURIComponent(t.slug)); t.repos = d.repos; t.columns = d.columns;
  if (t.wel.repos?.classList.contains('open')) flWLoad(t, 'repos');
}
setTimeout(() => { for (const s of JSON.parse(localStorage.getItem('liteFlow') || '[]')) if (openProjects().some(p => p.slug === s)) flOpen(s, false); });

// ---- the page of the tab ----
const flNewFlow = t => ({id: flId('f', t.doc.flows), name: 'Flow ' + (t.doc.flows.length + 1), on: false, nodes: [{id: flId('n', []), type: 'trigger', x: 120, y: 200, label: '', kind: 'manual', column: 'doing', time: '09:00', days: 'weekdays'}], edges: []});
function flBuild(t) {
  const wg = id => { const w = FLW[id]; return `<div class=fwg data-w="${id}"><div class=fwh>${ic('chev')}${ic(w.icon)}<b>${w.title}</b>${badge(w.scope === 'machine' ? 'warn' : '', w.scope)}</div><div class=fwb><p class=dim>loading…</p></div></div>`; };
  t.el.innerHTML = `<div class=fhead><div class=ftabs></div><button class=ghost data-fa=new title="a new flow">${ic('plus')}Flow</button><span class=fsp></span><span class=fsave>Saved</span><button class=primary data-fa=run></button></div>`
    + '<div class=fmid><div class=fpal></div><div class=fvp><div class=fworld><svg class=fedges><g class=feg></g><g class=ftg></g></svg><div class=fnodes></div>'
    + `<div class=fwid>${Object.keys(FLW).map(wg).join('')}</div></div>`
    + `<div class="fui fzoom"><button class="ghost ico" data-fa=zoom data-fv=out title="zoom out">${ic(FLI.minus)}</button><span class=fz></span><button class="ghost ico" data-fa=zoom data-fv=in title="zoom in">${ic('plus')}</button>`
    + `<button class="ghost ico" data-fa=zoom data-fv=fit title="fit the chart to the view">${ic(FLI.fit)}</button></div><div class="fui fsum"></div>`
    + `<div class="fui flegend">${Object.entries(FLT).map(([k, v]) => `<span class=ft-${k}><i></i>${v}</span>`).join('')}</div></div><aside class=finsp hidden></aside></div><div class=fdrawer></div>`;
  for (const id of Object.keys(FLW)) t.wel[id] = fq(t, `.fwg[data-w=${id}]`);
  flWire(t); flHead(t); flPalette(t); flNodes(t); flDrawer(t); flRunBtn(t);
  if (!t.el.hidden) flShown(t);
}
function flShown(t) {  // on screen: give the widgets a place (below each other, left of the nodes), fit a flow that has no view yet
  if (!t.ready) return;
  if (!t.placed) {
    t.placed = true; let y = 0;
    for (const id of Object.keys(FLW)) {
      const el = t.wel[id], known = t.doc.widgets[id], w = known || (t.doc.widgets[id] = {x: -420, y, open: false});
      if (!known) y += (el.offsetHeight || 42) + 12;
      el.style.left = w.x + 'px'; el.style.top = w.y + 'px'; el.classList.toggle('open', w.open); t.wh[id] = el.offsetHeight;
      if (w.open) flWLoad(t, id);
    }
  }
  if (flView(t).fresh) flFit(t);
  flApply(t); flEdges(t);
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
    {g: 'Agents', type: 'agent', name: 'New role…', fresh: true}, {g: 'Gate', type: 'gate', name: 'Approval gate', init: {}}, ...FL_ACT.map(([kind, name]) => ({g: 'Actions', type: 'action', name, init: {kind}}))];
  let g = '';
  fq(t, '.fpal').innerHTML = t.specs.map((s, i) => (s.g !== g ? `<h4>${g = s.g}</h4>` : '') + `<div class="fpi ft-${s.type}"${s.fresh ? '' : ' draggable=true'} data-fa=add data-fv=${i} title="${s.fresh ? 'make a role: an agent with its prompt, model and tools' : 'click to add, or drag onto the chart'}">`
    + `<span class=fchip>${ic(FLI[s.type])}</span><span class=t>${esc(s.name)}</span>${s.role ? `<button class="ghost ico" data-fa=role data-fv="${esc(s.role)}" title="edit this role">${ic('edit')}</button>` : ''}</div>`).join('')
    + '<p class=fhint>Drag from a dot at the right of a node to another node to join them. Ctrl + wheel zooms, the wheel and dragging the background pan.</p>';
}

// ---- the canvas: nodes, edges, widgets ----
function flNodeHtml(t, n, run) {
  const st = run?.steps[n.id], s = st?.state || '', sel = t.sel?.t === 'node' && t.sel.id === n.id, o = n.type !== 'trigger' && st && s !== 'pending' && s !== 'running' ? flText(st) : '';
  const ask = s !== 'waiting' ? '' : n.type === 'gate' ? `<span class=fnb>${flGateBtns(run, n.id)}</span>` : st.chat ? `<span class=fnb><button data-fa=chat data-fv="${st.chat}">${ic('msg')}Open chat</button></span>` : '';
  return `<div class="fnode ft-${n.type} ${s}${sel ? ' sel' : ''}" data-id="${esc(n.id)}" style="left:${n.x}px;top:${n.y}px">${n.type === 'trigger' || n.type === 'prompt' ? '' : '<i class="fport in"></i>'}`
    + `<span class=fchip>${flIcon(t, n)}</span><div class=ftx><div class=fkind>${FLT[n.type]}</div><div class=fti>${esc(flTitle(t, n))}</div><div class=fsu>${esc(flSub(t, n))}</div></div>`
    + `<span class=fst>${s === 'ok' ? ic(FLI.check) : s === 'failed' || s === 'denied' ? ic('x') : ''}</span><i class="fport out"></i>${ask}`
    + (o && !ask ? `<div class="fbub${s === 'failed' ? ' err' : ''}">${esc(o.replace(/\s+/g, ' ').slice(0, 90))}</div>` : '') + '</div>';
}
const flGateBtns = (run, id) => `<button class=primary data-fa=gate data-fv=allow data-run="${esc(run.id)}" data-node="${esc(id)}">Allow</button><button data-fa=gate data-fv=deny data-run="${esc(run.id)}" data-node="${esc(id)}">Deny</button>`;
function flNodes(t) {  // the nodes layer, from the flow and the run shown
  if (t.drag) { t.stale = true; return; }  // not under a drag: it holds one of the nodes
  const f = flF(t), run = flRun(t);
  fq(t, '.fnodes').innerHTML = f.nodes.map(n => flNodeHtml(t, n, run)).join('');
  flEdges(t);
}
const flGeom = (a, b) => { const x1 = a.x + NODE_W, y1 = a.y + NODE_H / 2, x2 = b.x, y2 = b.y + NODE_H / 2, dx = Math.max(50, Math.abs(x2 - x1) * .5); return [[x1, y1], [x1 + dx, y1], [x2 - dx, y2], [x2, y2]]; };
const flBez = (g, t) => { const u = 1 - t, c = [u * u * u, 3 * u * u * t, 3 * u * t * t, t * t * t]; return {x: g.reduce((s, p, i) => s + p[0] * c[i], 0), y: g.reduce((s, p, i) => s + p[1] * c[i], 0)}; };
const flPath = g => `M${g[0]}C${g[1]} ${g[2]} ${g[3]}`;
function flEdges(t) {  // edges (green once data went through, with dots while it does), then the dashed lines from the prompt widgets to every agent
  const f = flF(t), run = flRun(t), by = Object.fromEntries(f.nodes.map(n => [n.id, n])), S = id => run?.steps[id]?.state;
  let h = f.edges.map((e, i) => {
    const g = flGeom(by[e[0]], by[e[1]]), m = flBez(g, .5), d = flPath(g), live = S(e[0]) === 'ok' && ['running', 'waiting'].includes(S(e[1])), done = S(e[0]) === 'ok' && ['ok', 'failed', 'denied'].includes(S(e[1]));
    const w = (e[2] || '').length * 6.3 + 18, sel = t.sel?.t === 'edge' && t.sel.i === i;
    return `<g class="eg${live ? ' live' : done ? ' done' : ''}${sel ? ' sel' : ''}" data-i=${i}><path class=hit d="${d}"/><path class=e d="${d}"/><path class=ah d="M0,-4.5L8,0L0,4.5z" transform="translate(${g[3][0] - 15},${g[3][1]})"/>`
      + (e[2] ? `<g class=lbl transform="translate(${m.x},${m.y})"><rect x=${-w / 2} y=-10 width=${w} height=20 rx=10 /><text y=4>${esc(e[2])}</text></g>` : '')
      + (live ? [0, 1].map(k => `<circle class=fdot r=4><animateMotion dur=1.2s begin="${-k * .6}s" repeatCount=indefinite path="${d}"/></circle>`).join('') : '') + '</g>';
  }).join('');
  const agents = f.nodes.filter(n => n.type === 'agent');
  ['prompt', 'notes'].forEach(id => { const w = t.doc.widgets[id], el = t.wel[id]; if (!w || !el) return;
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
function flFit(t) {  // the nodes of the flow and the widgets in the view
  const v = flView(t), r = fq(t, '.fvp').getBoundingClientRect(); if (!r.width) return;
  const boxes = [...flF(t).nodes.map(n => [n.x, n.y, NODE_W, NODE_H + 24]), ...Object.entries(t.doc.widgets).filter(([k]) => t.wel[k]).map(([k, w]) => [w.x, w.y, FL_WW, t.wel[k].offsetHeight])];
  const x0 = Math.min(...boxes.map(b => b[0])), x1 = Math.max(...boxes.map(b => b[0] + b[2])), y0 = Math.min(...boxes.map(b => b[1])), y1 = Math.max(...boxes.map(b => b[1] + b[3]));
  v.k = flClamp(Math.min((r.width - 80) / (x1 - x0), (r.height - 80) / (y1 - y0)), .3, 1);
  v.tx = (r.width - (x1 - x0) * v.k) / 2 - x0 * v.k; v.ty = (r.height - (y1 - y0) * v.k) / 2 - y0 * v.k; v.fresh = false; flApply(t);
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
  if (s.type === 'trigger') Object.assign(n, {kind: 'manual', column: 'doing', time: '09:00', days: 'weekdays'});
  if (s.type === 'prompt') n.text = '';
  if (s.type === 'agent') Object.assign(n, {role: '', task: ''});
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
function flToggle(t, id) {  // fold or unfold a widget; the ones under it move out of the way
  const w = t.doc.widgets[id], el = t.wel[id], h0 = el.offsetHeight, open = w.open = !w.open;
  el.classList.toggle('open', open); flDirty(t);
  const shift = () => { const dh = el.offsetHeight - h0;
    if (dh) for (const [k, o] of Object.entries(t.doc.widgets)) if (k !== id && t.wel[k] && Math.abs(o.x - w.x) < FL_WW && o.y > w.y) { o.y += dh; t.wel[k].style.top = o.y + 'px'; }
    flEdges(t); if (open) flReveal(t, el); };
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
  const link = (e, from) => {  // from an output port to a node that takes input; never around in a circle
    const f = flF(t), a = flNode(t, from), x1 = a.x + NODE_W, y1 = a.y + NODE_H / 2, path = document.createElementNS(FL_NS, 'path'); let tgt = null;
    path.setAttribute('class', 'tmp'); fq(t, '.ftg').append(path); vp.classList.add('link');
    const ok = n => n && n.id !== from && n.type !== 'trigger' && n.type !== 'prompt' && !f.edges.some(x => x[0] === from && x[1] === n.id) && !flReach(f, n.id, from);
    const mv = ev => {
      const p = wpt(ev), dx = Math.max(50, Math.abs(p.x - x1) * .5), nd = document.elementFromPoint(ev.clientX, ev.clientY)?.closest('.fnode');
      path.setAttribute('d', `M${x1},${y1}C${x1 + dx},${y1} ${p.x - dx},${p.y} ${p.x},${p.y}`);
      tgt = nd && ok(flNode(t, nd.dataset.id)) ? nd : null;
      for (const x of t.el.querySelectorAll('.fnode.tgt')) if (x !== tgt) x.classList.remove('tgt');
      tgt?.classList.add('tgt');
    };
    track(mv, () => {
      path.remove(); vp.classList.remove('link'); tgt?.classList.remove('tgt');
      if (tgt) { f.edges.push([from, tgt.dataset.id, '']); flDirty(t); flSelect(t, {t: 'edge', i: f.edges.length - 1}); }
    });
    mv(e);
  };
  vp.addEventListener('pointerdown', e => {
    if (e.button !== 0 || e.target.closest('.fui, .fwb, button, input, select, textarea')) return;
    const nd = e.target.closest('.fnode'), wg = e.target.closest('.fwg');
    if (nd && e.target.closest('.fport.out')) { e.preventDefault(); link(e, nd.dataset.id); }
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
  t.el.addEventListener('keydown', e => { if (e.key === 'Enter' && e.target.matches('.nm[contenteditable]')) { e.preventDefault(); e.target.blur(); } });
  t.el.addEventListener('focusout', e => {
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
  zoom(t, how) { const r = fq(t, '.fvp').getBoundingClientRect(); how === 'fit' ? flFit(t) : flZoom(t, r.width / 2, r.height / 2, how === 'in' ? 1.25 : 1 / 1.25); },
  close(t) { flSelect(t, null); },
  del(t) { flDelSel(t); },
  chat(t, id) { TABS['chat:' + id] ? show('chat:' + id) : say({kind: 'warn', title: 'That chat is closed'}); },
  gate(t, allow, b) { post('/flow/gate', {project: t.slug, run: b.dataset.run, node: b.dataset.node, allow: allow === 'allow'}).then(handle); },
  stop(t, id) { post('/flow/stop', {project: t.slug, run: id}).then(handle); },
  runrow(t, id) { const r = t.runs.find(x => x.id === id); if (r.flow !== t.flowId) FLA.tab(t, r.flow); t.runSel = id; flNodes(t); flDrawer(t); flInspRun(t); },
  step(t, id) { if (flNode(t, id)) flSelect(t, {t: 'node', id}); },
  drawer(t) { t.drawer = !t.drawer; flDrawer(t); },
};

// ---- the inspector: the node, edge or role picked ----
const flField = (label, html, hint = '') => `<div class=ffld><span class=fl>${label}</span>${html}${hint ? `<small class=dim>${hint}</small>` : ''}</div>`;
const flIn = (b, v, a = '') => `<input data-b="${b}" value="${esc(v)}" ${a}>`;
const flTa = (b, v, rows = 4) => `<textarea data-b="${b}" rows=${rows} spellcheck=false>${esc(v)}</textarea>`;
const flSel = (b, opts, cur, a = '') => `<select data-b="${b}" ${a}>${opts.map(o => { o = [].concat(o); return `<option value="${esc(o[0])}"${o[0] === cur ? ' selected' : ''}${o[2] ? ' disabled' : ''}>${esc(o[1] ?? o[0])}</option>`; }).join('')}</select>`;
function flInsp(t) {
  const box = fq(t, '.finsp'), s = t.sel; fq(t, '.fmid').classList.toggle('open', !!s); box.hidden = !s;
  if (!s) return;
  const f = flF(t), head = (cls, icon, kind, title) => `<div class="fih ${cls}"><span class=fchip>${icon}</span><div class=fit><div class=fkind>${kind}</div><div class=fti>${esc(title)}</div></div>`
    + `<button class="ghost ico" data-fa=del title="delete (Del)">${ic('trash')}</button><button class="ghost ico" data-fa=close title="close (Esc)">${ic('x')}</button></div>`;
  if (s.t === 'edge') {
    const e = f.edges[s.i]; if (!e) { box.hidden = true; return; }
    const a = f.nodes.find(n => n.id === e[0]), b = f.nodes.find(n => n.id === e[1]);
    box.innerHTML = head('ft-agent', ic(FLI.agent), 'Edge', flTitle(t, a) + ' → ' + flTitle(t, b)) + '<div class=fib>' + flField('Label', flIn('edge.2', e[2], 'placeholder="e.g. review"'), 'Shown on the line. The next step reads the output of this one as {{prev.text}}.') + '</div>';
  } else if (s.t === 'role') {
    const r = flRole(t, s.id); if (!r) { box.hidden = true; return; }
    box.innerHTML = head('ft-agent', ic(FLI.agent), 'Role', r.name) + `<div class=fib>${flRoleFields(t, r)}</div>`; flRoleAsync(t, r);
  } else {
    const n = flNode(t, s.id); if (!n) { box.hidden = true; return; }
    box.innerHTML = head('ft-' + n.type, flIcon(t, n), FLT[n.type], flTitle(t, n)) + `<div class=fib>${flField('Name', flIn('node.label', n.label, 'placeholder="' + esc(flTitle(t, {...n, label: ''})) + '"'))}${flFields(t, n)}`
      + `<p class=dim>Id <code>${esc(n.id)}</code>: later steps read its output as <code>{{${esc(n.id)}.text}}</code>.</p></div><div class=firun></div>`;
    flInspRun(t);
  }
}
function flInspTitle(t) { const e = fq(t, '.fih .fti'), n = t.sel?.t === 'node' && flNode(t, t.sel.id), r = t.sel?.t === 'role' && flRole(t, t.sel.id); if (e && (n || r)) e.textContent = n ? flTitle(t, n) : r.name; }
function flFields(t, n) {
  const sel = (k, o, x) => flSel('node.' + k, o, n[k], x), inp = (k, a) => flIn('node.' + k, n[k], a), ta = (k, rows) => flTa('node.' + k, n[k], rows), k = n.kind;
  if (n.type === 'trigger') return flField('Kind', sel('kind', FL_TRIG, 'data-re'))
    + (k === 'task' ? flField('When a task moves to', sel('column', FL_COLS)) + '<p class=dim>Starts the flow when it is on and a task moves into this column. {{trigger.task.title}} is that task.</p>'
      : k === 'schedule' ? flField('At', inp('time', 'type=time')) + flField('Days', sel('days', ['daily', 'weekdays'])) + '<p class=dim>Starts the flow when it is on, at this time on this machine.</p>' : '<p class=dim>Starts when you press Run.</p>');
  if (n.type === 'prompt') return flField('Text', ta('text', 8), FL_HINT) + '<p class=dim>Join it to an agent node: its text goes before the agent\'s task.</p>';
  if (n.type === 'gate') return flField('Question', ta('text', 3), FL_HINT) + '<p class=dim>The run waits here until you press Allow or Deny.</p>';
  if (n.type === 'agent') return flField('Role', sel('role', [['', 'Pick a role…'], ...t.doc.roles.map(r => [r.id, r.name])], 'data-re') + (n.role ? `<button data-fa=role data-fv="${esc(n.role)}">${ic('edit')}Edit the role</button>` : ''))
    + flField('Task', ta('task', 6), FL_HINT) + '<p class=dim>The agent runs as a chat: open it from the node to talk to it. Its output is its last reply.</p>';
  return flField('Kind', sel('kind', FL_ACT, 'data-re'))
    + (k === 'task_new' || k === 'task_status' ? flField(k === 'task_new' ? 'In column' : 'Move to column', sel('state', FL_COLS)) : '')
    + (k === 'task_status' ? flField('Task path', inp('path', 'placeholder="empty: the task of the trigger"'), FL_HINT) : flField('Title', inp('title')) + flField('Text', ta('body', 4), FL_HINT));
}
function flBind(t, el) {  // an input with data-b="node.text": write it to the picked node, role or edge; data-re draws the inspector again
  const [obj, key] = el.dataset.b.split('.'), s = t.sel; if (!s) return;
  const o = obj === 'node' ? flNode(t, s.id) : obj === 'role' ? flRole(t, s.id) : flF(t).edges[s.i]; if (!o) return;
  o[key] = el.value;
  if (obj === 'role' && key === 'program') Object.assign(o, {model: '', effort: '', mode: ''});  // they belong to the agent
  if (obj === 'role' && key === 'model') o.effort = '';
  flDirty(t); flNodes(t); if (obj === 'role') flPalette(t);
  if ('re' in el.dataset) flInsp(t); else flInspTitle(t);
}
function flInspRun(t) {  // what the shown run did at the picked node: state, output, the chat, a gate's buttons
  const box = fq(t, '.firun'); if (!box) return;
  const run = flRun(t), s = t.sel?.t === 'node' && run?.steps[t.sel.id], n = s && flNode(t, t.sel.id);
  box.innerHTML = !s || s.state === 'pending' ? '' : `<div class=fsec><h5>Last run</h5>${flStep(run, n.id, s, n.type)}</div>`;
}
const flStep = (run, id, s, type) => `<div class=frh>${flBadge(s.state)}${s.ms ? `<span class=dim>${flFmt(s.ms)}</span>` : s.state === 'running' || s.state === 'waiting' ? `<span class=dim>${flSince(s.t0)}</span>` : ''}<span class=fsp></span>`
  + `${s.chat ? `<button data-fa=chat data-fv="${s.chat}">${ic('msg')}Open chat</button>` : ''}${type === 'gate' && s.state === 'waiting' ? flGateBtns(run, id) : ''}</div>`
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
const flWText = (note, text, rows = 7) => `<p class=dim>${note}</p><textarea class=fwt rows=${rows} spellcheck=false>${esc(text)}</textarea>`;
const FLW = {
  prompt: {title: 'Main prompt', icon: 'edit', scope: 'machine', load: t => flGet(t, '/prompts'), html: (t, d) => { const p = d.prompts.find(x => x.name === 'AGENTS.md');
    return flWText('AGENTS.md: what the dashboard tells every agent tab, in every project (not only this one).', p.text, 9)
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
};
async function flWLoad(t, id) {
  const w = FLW[id], body = t.wel[id].querySelector('.fwb');
  try { body.innerHTML = w.html(t, await w.load(t)); } catch (e) { body.innerHTML = `<p class=err>${esc(e)}</p>`; }
  flEdges(t);
}
const flWPost = (t, id, path, body) => post(path, body).then(r => { handle(r); if (r.toast?.kind !== 'err') { t.cache = {}; flWLoad(t, id); } });
const flWText1 = b => b.querySelector('textarea').value, flWIn = b => b.querySelector('input.fwc').value;
const FLWA = {  // widget actions: fn(tab, body of the widget, the control)
  'prompt.save': (t, b) => flWPost(t, 'prompt', '/prompts', {name: 'AGENTS.md', text: flWText1(b)}),
  'prompt.reset': (t) => flWPost(t, 'prompt', '/prompts', {name: 'AGENTS.md', text: ''}),
  'notes.save': (t, b) => flWPost(t, 'notes', '/project/notes', {slug: t.slug, text: flWText1(b)}),
  'agents.use': (t, b, c) => flWPost(t, 'agents', '/agent/use', {agent: c.value}),
  'agents.cmd': (t, b, c) => flWPost(t, 'agents', '/ai/cmd', {agent: c.dataset.fv, cmd: c.closest('.fwr').querySelector('input.fwc').value}),
  'mcp.add': (t, b) => flWPost(t, 'mcp', '/ai/mcp/add', {name: b.querySelector('.fwn').value, cmd: flWIn(b)}),
  'mcp.del': (t, b, c) => flWPost(t, 'mcp', '/ai/mcp/del', {name: c.dataset.fv}),
  'mcp.use': (t, b, c) => flWPost(t, 'mcp', c.dataset.server === 'dashboard' ? '/ai/mcp' : '/ai/mcp/use', {agent: c.dataset.agent, server: c.dataset.server, on: c.checked}),
  'repos.board': (t) => { W.project = t.slug; saveW(); show('tasks'); },
  'storage.save': (t, b) => flWPost(t, 'storage', '/store', {store: flWIn(b)}),
};
