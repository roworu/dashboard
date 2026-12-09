// Boards (dash/boards.py): each is a fixed tab with a grid of panels (gridstack). A panel draws one data source
// (core.Source) with a visualization from hooks.viz; position, size, title and options are saved in boards.json.

const lvlOf = (q, warn = 75, bad = 90) => q >= bad ? 'bad' : q >= warn ? 'warn' : 'ok';
// ---- visualizations: name -> {label, render(body, data, panel), options}. Data shapes (from core.Source.fn):
//   list   {items: [{lvl: ok|warn|bad|off, name, value, hint, cmd, title, post: [path, body]}], none}
//   table  {cols, rows} (or list items)
//   html   {html}                                     any    {act: header html, empty: text, error: text}
// options are extra panel options the editor shows for that visualization. VIZ_ALT: what else can draw a shape.
// Extensions add their own in web/<name>.js (links, mcp, repos, prs, kanban), each with its data shape written above it.
const VIZ = hooks.viz;
const rowsOf = d => (d.items || []).map(i => ({lvl: i.lvl || (i.pct != null ? lvlOf(i.pct) : 'off'), name: i.name, value: i.value ?? i.text ?? '', ...i}));
VIZ.list = {label: 'List', render(el, d) {
  const items = rowsOf(d);
  el.innerHTML = !items.length ? `<p class=meta>${esc(d.none || 'nothing')}</p>` : '<ul class=kv>' + items.map(i =>
    `<li${i.post ? ` class=click data-post="${esc(i.post[0])}" data-body="${esc(JSON.stringify(i.post[1] || {}))}"` : ''}><span class="dot ${i.lvl}"></span>`
    + `<span class=nm title="${esc(i.title || i.name)}">${esc(i.name)}${i.hint ? `<div class=meta>${esc(i.hint)}</div>` : ''}</span>`
    + (i.cmd ? `<code class=fixcmd>${esc(i.cmd)}</code><button class=btn data-copy="${esc(i.cmd)}" title="copy; run it in your terminal">Copy</button>`
             : `<span class=meta title="${esc(i.value)}">${esc(i.value)}</span>`) + '</li>').join('') + '</ul>';
}};
VIZ.table = {label: 'Table', render(el, d) {
  const cols = d.cols || ['', 'Name', 'Value'], rows = d.rows || rowsOf(d).map(i => [{dot: i.lvl}, i.name, i.cmd || i.value]);
  const cell = c => c && c.dot ? `<span class="dot ${c.dot}"></span>` : esc(c ?? '');
  el.innerHTML = `<table class=vt><tr>${cols.map(c => `<th>${esc(c)}</th>`).join('')}</tr>`
    + rows.map(r => `<tr>${r.map(c => `<td>${cell(c)}</td>`).join('')}</tr>`).join('') + '</table>';
}};
VIZ.html = {label: 'HTML', render(el, d) {
  el.innerHTML = d.html || '';
  const shut = JSON.parse(localStorage.getItem('grpFolded') || '[]');
  el.querySelectorAll('details.grp').forEach(x => x.open = !shut.includes(x.dataset.g));
}};
const VIZ_ALT = {list: ['list', 'table'], table: ['table']};
const LABELS = {};  // option key -> label in the panel editor (else the key)
const CHOICES = {};  // option key -> [[value, label]]: options shown as a select
document.addEventListener('click', e => {  // list rows that run an action
  const li = e.target.closest('.kv li[data-post]'); if (li) post(li.dataset.post, JSON.parse(li.dataset.body)).then(handle);
});
document.addEventListener('click', e => {  // fixes are shown, not run: SSO and logins need your own terminal and browser
  const b = e.target.closest('[data-copy]'); if (!b) return;
  const ok = () => { b.textContent = 'Copied'; setTimeout(() => b.textContent = 'Copy', 1500); };
  navigator.clipboard.writeText(b.dataset.copy).then(ok, () => {  // no clipboard API access: copy the selected command
    getSelection().selectAllChildren(b.previousElementSibling);
    if (document.execCommand('copy')) ok(); else b.textContent = 'Press Cmd+C';
  });
});

// ---- boards and panels ----
const GRIDS = {}, PANELS = {};  // board id -> GridStack; panel id -> {p: saved panel, b: its board, el, body, at, data}
let booting = true, saveTimer;
const srcTitle = p => p.title || SOURCES[p.src]?.title || p.src;
const newId = src => src.replace(/\W/g, '-') + '-' + Math.random().toString(36).slice(2, 6);
function saveBoards(now) {  // positions from the grids, then the whole file; debounced
  clearTimeout(saveTimer);
  const go = () => {
    for (const b of BOARDS) for (const n of GRIDS[b.id]?.save(false) || []) {
      const p = b.panels.find(x => x.id === n.id); if (p) Object.assign(p, {x: n.x, y: n.y, w: n.w, h: n.h});
    }
    return post('/boards/save', {boards: BOARDS}).then(r => { if (r.toast) toast(r.toast); });
  };
  if (now) return go();
  saveTimer = setTimeout(go, 400);
}
function initBoards() {
  for (const b of BOARDS) {
    const g = GRIDS[b.id] = GridStack.init({column: 12, cellHeight: 40, margin: 6, handle: '.sh', animate: true,
      resizable: {handles: 'e,se,s,sw,w'}}, document.querySelector(`#${b.id} .grid-stack`));
    for (const p of b.panels) mountPanel(b, p);
    g.on('change', () => { if (!booting) saveBoards(); });
  }
  booting = false;
}
function mountPanel(b, p) {
  const s = SOURCES[p.src], it = document.createElement('div');
  it.className = 'grid-stack-item'; it.setAttribute('gs-id', p.id);
  it.setAttribute('gs-w', p.w || s?.w || 3); it.setAttribute('gs-h', p.h || s?.h || 6);
  if (p.x != null) { it.setAttribute('gs-x', p.x); it.setAttribute('gs-y', p.y); } else it.setAttribute('gs-auto-position', 'true');
  it.innerHTML = '<section class="grid-stack-item-content panel"><div class=sh><h2></h2><span class=sact></span>'
    + '<button class="ib more" title="panel menu"><i class="i i-more"></i></button></div><div class=sb><p class=meta>loading…</p></div></section>';
  it.querySelector('h2').textContent = srcTitle(p);
  GRIDS[b.id].el.append(it); GRIDS[b.id].makeWidget(it);
  const P = PANELS[p.id] = {p, b, el: it, body: it.querySelector('.sb'), at: 0};
  if (s && !s.every) { P.data = {}; drawPanel(P); }  // the visualization loads its own data
  return P;
}
function drawPanel(P) {
  const d = P.data, s = SOURCES[P.p.src], name = P.p.viz || s?.viz, v = VIZ[name];
  P.body.className = 'sb v-' + name;
  if (d.act !== undefined || d.error || d.empty) P.el.querySelector('.sact').innerHTML = d.act || '';  // custom ones set their own
  if (d.error) P.body.innerHTML = `<p class=err>${esc(d.error)}</p>`;
  else if (d.empty) P.body.innerHTML = `<p class=meta>${esc(d.empty)}</p>`;
  else if (!v) P.body.innerHTML = `<p class=err>unknown visualization: ${esc(name)}</p>`;
  else v.render(P.body, d, P);
}
async function refreshPanel(P, fresh) {
  const s = SOURCES[P.p.src];
  if (!s) { P.at = Infinity; P.body.innerHTML = `<p class=err>No source ${esc(P.p.src)}: its extension is not enabled.</p>`; return; }
  if (!s.every || P.busy) return;
  const a = document.activeElement;
  if (!fresh && a && P.el.contains(a) && a.value) return;  // don't wipe text being typed
  P.busy = true; P.at = Date.now();
  try {
    const v = VIZ[P.p.viz || s.viz]?.options || {};  // the visualization's options too
    const q = new URLSearchParams({src: P.p.src, opts: JSON.stringify({...v, ...P.p.opts})}); if (fresh) q.set('fresh', 1);
    const raw = await (await fetch('/data?' + q)).text();
    if (raw === P.raw && P.data) { P.busy = false; return; }  // nothing new: keep what is drawn
    P.raw = raw; P.data = JSON.parse(raw);
  } catch (e) { P.data = {error: 'dashboard not reachable'}; P.raw = null; }
  P.busy = false;
  if (PANELS[P.p.id] === P) drawPanel(P);
}
async function loadPanel(fresh) {  // every panel on every board (Refresh button, actions that change data)
  const b = $('#refbtn'); b.classList.add('loading');
  await Promise.all(Object.values(PANELS).map(P => refreshPanel(P, fresh)));
  b.classList.remove('loading'); b.title = `Updated ${new Date().toLocaleTimeString()}. Click to refresh every panel, skipping caches.`;
}
const stale = P => { const s = SOURCES[P.p.src]; return s && s.every && Date.now() - P.at > 1000 * (P.p.every || s.every); };
setInterval(() => {  // panels of the board in view, each at its own interval
  if (!document.hidden) for (const P of Object.values(PANELS)) if (P.b.id === active && stale(P)) refreshPanel(P);
}, 1000);
hooks.show.push(id => {
  $('#boardbtn').hidden = !GRIDS[id];
  for (const P of Object.values(PANELS)) if (P.b.id === id && stale(P)) refreshPanel(P);
});
function removePanel(P) {
  GRIDS[P.b.id].removeWidget(P.el); delete PANELS[P.p.id];
  P.b.panels = P.b.panels.filter(x => x !== P.p); saveBoards();
}
function addPanel(b, src, extra = {}) {
  const s = SOURCES[src], p = {id: newId(src), src, w: s.w, h: s.h, opts: {}, ...extra};
  delete p.x; delete p.y;
  b.panels.push(p);
  const P = mountPanel(b, p); refreshPanel(P); saveBoards();
  P.el.scrollIntoView({block: 'nearest'});
}
function maxPanel(P, on) {
  document.querySelectorAll('.panel.max').forEach(x => x.classList.remove('max'));
  if (on) P.el.querySelector('.panel').classList.add('max');
}
addEventListener('keydown', e => { if (e.key === 'Escape' && $('.panel.max') && $('#tabmenu').hidden && !$('dialog[open]')) maxPanel(null, false); });
document.addEventListener('contextmenu', e => {  // right-click a panel's title bar: the same menu as ⋯
  const h = e.target.closest('.panel > .sh'); if (!h || e.target.closest('a,input,select,textarea')) return;
  e.preventDefault(); h.querySelector('.more').click();
});
document.addEventListener('click', e => {  // panel menu (⋯)
  const btn = e.target.closest('.panel .more'); if (!btn) return;
  const P = PANELS[btn.closest('.grid-stack-item').getAttribute('gs-id')], r = btn.getBoundingClientRect(), max = !!P.el.querySelector('.panel.max');
  setTimeout(() => menuAt(r.left - 150, r.bottom + 4, '<button data-a=edit>Edit…</button><button data-a=dup>Duplicate</button>'
    + `<button data-a=max>${max ? 'Restore size' : 'View'}</button><button data-a=refresh>Refresh</button><hr><button data-a=remove>Remove</button>`, a => {
    if (a === 'edit') editPanel(P);
    if (a === 'dup') addPanel(P.b, P.p.src, structuredClone(P.p));
    if (a === 'max') maxPanel(P, !max);
    if (a === 'refresh') refreshPanel(P, true);
    if (a === 'remove') ask({title: `Remove the panel "${srcTitle(P.p)}"?`, ok: 'Remove', danger: true}).then(y => y && removePanel(P));
  }));  // after this click reaches the document, which closes menus
});
function dlg(id) {
  let d = document.getElementById(id);
  if (!d) { d = document.createElement('dialog'); d.id = id; d.className = 'bdlg'; document.body.append(d); }
  return d;
}
function editPanel(P) {  // title, visualization, refresh interval, and the source's and visualization's options
  const s = SOURCES[P.p.src] || {options: {}, viz: P.p.viz}, name = P.p.viz || s.viz, alts = VIZ_ALT[s.viz] || [s.viz];
  const defs = {...s.options, ...VIZ[name]?.options}, opts = {...defs, ...P.p.opts};
  const input = (k, v) => CHOICES[k] ? `<select data-o="${k}">${(CHOICES[k].some(([x]) => x === v) ? CHOICES[k] : [...CHOICES[k], [v, v]])
      .map(([x, l]) => `<option value="${esc(x)}"${x === v ? ' selected' : ''}>${esc(l)}</option>`).join('')}</select>`
    : typeof v === 'boolean' ? `<input type=checkbox data-o="${k}"${v ? ' checked' : ''}>`
    : typeof v === 'number' ? `<input type=number step=any data-o="${k}" value="${v}">`
    : `<input data-o="${k}"${Array.isArray(v) ? ' data-list=1' : ''} value="${esc(Array.isArray(v) ? v.join(', ') : v)}">`;
  const d = dlg('pedlg');
  d.innerHTML = `<h3>Panel</h3><p class=meta>${esc(s.title || P.p.src)}${s.about ? ' · ' + esc(s.about) : ''}</p>`
    + `<label>Title <input data-k=title value="${esc(P.p.title || '')}" placeholder="${esc(s.title || '')}"></label>`
    + (alts.length > 1 ? `<label>Visualization <select data-k=viz>${alts.map(v => `<option value=${v}${v === name ? ' selected' : ''}>${VIZ[v]?.label || v}</option>`).join('')}</select></label>` : '')
    + (s.every ? `<label>Refresh every (s) <input type=number min=1 data-k=every value="${P.p.every || s.every}"></label>` : '')
    + Object.entries(opts).filter(([k]) => k in defs).map(([k, v]) => `<label>${esc(LABELS[k] || k)} ${input(k, v)}</label>`).join('')
    + '<div class=dlgb><button class=btn data-a=cancel>Cancel</button><button class="btn primary" data-a=save>Save</button></div>';
  d.onclick = e => {
    const a = e.target.dataset.a; if (!a) return;
    if (a === 'save') {
      const t = d.querySelector('[data-k=title]').value.trim(), v = d.querySelector('[data-k=viz]'), ev = d.querySelector('[data-k=every]');
      if (t && t !== s.title) P.p.title = t; else delete P.p.title;
      if (v && v.value !== s.viz) P.p.viz = v.value; else delete P.p.viz;
      if (ev && +ev.value > 0 && +ev.value !== s.every) P.p.every = +ev.value; else delete P.p.every;
      P.p.opts = {};
      for (const el of d.querySelectorAll('[data-o]')) {
        const k = el.dataset.o, val = el.type === 'checkbox' ? el.checked : el.type === 'number' || typeof defs[k] === 'number' ? +el.value
          : el.dataset.list ? el.value.split(',').map(x => x.trim()).filter(Boolean) : el.value;
        if (JSON.stringify(val) !== JSON.stringify(defs[k])) P.p.opts[k] = val;
      }
      P.el.querySelector('h2').textContent = srcTitle(P.p);
      saveBoards(); if (P.data) drawPanel(P); refreshPanel(P, true);
    }
    d.close();
  };
  d.showModal();
}
function addDialog(b) {  // every source, grouped by extension
  const used = new Set(BOARDS.flatMap(x => x.panels.map(p => p.src))), groups = {};
  for (const [k, s] of Object.entries(SOURCES)) (groups[s.group] ||= []).push([k, s]);
  const d = dlg('adlg');
  d.innerHTML = `<h3>Add a panel to ${esc(b.title)}</h3><div class=adl>` + Object.entries(groups).map(([g, l]) => `<h4>${esc(g)}</h4>` + l.map(([k, s]) =>
    `<button class=adi data-src="${esc(k)}"${s.single && used.has(k) ? ' disabled' : ''}><b>${esc(s.title)}</b>`
    + `<span class=meta>${esc(s.about || VIZ[s.viz]?.label || s.viz)}${used.has(k) ? ' · on a board' : ''}</span></button>`).join('')).join('')
    + '</div><div class=dlgb><button class=btn data-a=close>Close</button></div>';
  d.onclick = e => {
    const x = e.target.closest('[data-src]');
    if (x && !x.disabled) { d.close(); addPanel(b, x.dataset.src); }
    if (e.target.dataset.a) d.close();
  };
  d.showModal();
}
function boardMenu(ev) {  // header Board button: panels and boards
  ev.stopPropagation();
  const b = BOARDS.find(x => x.id === active), r = ev.currentTarget.getBoundingClientRect();
  menuAt(r.right - 220, r.bottom + 6, `<div class=menu-h>${esc(b ? b.title : 'Boards')}</div>`
    + (b ? '<button data-a=add>Add panel…</button><hr><button data-a=rename>Rename board…</button><button data-a=reset>Reset board</button>'
      + '<button data-a=del>Delete board</button><hr>' : '') + '<button data-a=new>New board…</button>', async a => {
    const reload = async id => { await saveBoards(true); if (id) sessionStorage.setItem('active', id); location.reload(); };
    if (a === 'add') return addDialog(b);
    if (a === 'rename') {
      const t = await ask({title: 'Rename board', text: true, value: b.title, ok: 'Save'});
      if (t && t.trim()) { b.title = t.trim(); reload(b.id); }
    }
    if (a === 'reset' && await ask({title: `Reset "${b.title}"?`, body: 'Back to its default panels; your panels on it are removed.', ok: 'Reset', danger: true})) {
      b.panels = structuredClone(DEFAULT_BOARDS.find(x => x.id === b.id)?.panels || []); reload(b.id);
    }
    if (a === 'del') {
      if (BOARDS.length < 2) return toast({kind: 'err', title: 'The last board cannot be deleted'});
      if (await ask({title: `Delete the board "${b.title}"?`, body: 'Its panels go with it.', ok: 'Delete', danger: true})) { BOARDS.splice(BOARDS.indexOf(b), 1); reload(BOARDS[0].id); }
    }
    if (a === 'new') {
      const t = await ask({title: 'New board', text: true, placeholder: 'name', ok: 'Create'}); if (!t || !t.trim()) return;
      let id = 'b-' + (t.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'board');
      while (BOARDS.some(x => x.id === id)) id += '-2';
      BOARDS.push({id, title: t.trim(), icon: 'layout', panels: []}); reload(id);
    }
  });
}
// Workspace switcher (dash/hub.py): every workspace has its own server; behind the hub each is a page /<slug>/, on its
// own it is a port. The list is shared in ~/.config/dashboard.
async function wsMenu(e) {
  e.stopPropagation();  // else the document click handler closes the menu at once
  const r = e.currentTarget.getBoundingClientRect();
  const go = w => location.href = w ? (BASE ? `/${w.slug}/` : `http://${location.hostname}:${w.port}/`) : (BASE ? '/' : `http://${location.hostname}:${HUB}/`);
  const ws = await (await fetch('/workspaces')).json();
  const row = w => `<div class=wsrow><button class="wsgo${w.path === ROOT ? ' cur' : ''}" data-a=go data-id="${esc(w.path)}" title="${esc(w.path)} · port ${w.port}">`
    + `<span class="wdot${w.running ? ' on' : ''}"></span><span class=nm><b>${esc(w.name)}</b><span class=meta>${esc(w.short)}</span></span></button>`
    + (w.running ? `<button class=ix data-a=stop data-id="${esc(w.path)}" title="stop its server, tabs and editors">■</button>` : '')
    + `<button class=ix data-a=forget data-id="${esc(w.path)}" title="stop it and remove it from the list">×</button></div>`;
  menuAt(r.left, r.bottom + 4, '<div class=menu-h>Dashboards</div>' + (ws.map(row).join('') || '<div class="meta wsopen">none yet</div>')
    + '<hr><div class=wsopen><input placeholder="open a folder: ~/Git/project"><button class=btn data-a=open>Open</button></div>'
    + `<button data-a=hub>All dashboards</button>`, async (a, path) => {
    if (a === 'hub') return go(null);
    if (a === 'go' && path === ROOT) return;
    if (a === 'open') path = $('#tabmenu input').value.trim();
    if (!path) return;
    if (a === 'go' || a === 'open') {
      toast({kind: 'info', title: 'Opening ' + path + '…'});
      const res = await post('/workspaces/open', {path});
      return res.port ? go(res) : handle(res);
    }
    const res = await post('/workspaces/' + a, {path});
    if (path === ROOT) return go(null);  // this server is stopping
    handle(res);
  });
  const inp = $('#tabmenu input');
  inp.onkeydown = ev => { if (ev.key === 'Enter') $('#tabmenu [data-a=open]').click(); };
}
// Our own prompt/confirm: a small popover at the last mouse position (or at), never the browser's dialogs.
// ask({title, text: true, value}) resolves to the text (null on cancel); without text it resolves true / null.
let PTR = {x: innerWidth / 2, y: innerHeight / 3};
addEventListener('pointerdown', e => { PTR = {x: e.clientX, y: e.clientY}; }, true);
addEventListener('contextmenu', e => { PTR = {x: e.clientX, y: e.clientY}; }, true);
function ask({title, body = '', text = false, value = '', placeholder = '', ok = 'OK', danger = false, at = PTR}) {
  return new Promise(res => setTimeout(() => {  // after the click that asked, which closes menus
    const m = $('#tabmenu');
    m.className = 'askbox';
    m.innerHTML = `<div class=askt>${esc(title)}</div>` + (body ? `<p class=meta>${esc(body)}</p>` : '')
      + (text ? `<input class=askin placeholder="${esc(placeholder)}">` : '')
      + `<div class=askb><button class=btn data-a=no>Cancel</button><button class="btn ${danger ? 'danger' : 'primary'}" data-a=yes>${esc(ok)}</button></div>`;
    m.hidden = false;
    m.style.left = Math.max(8, Math.min(at.x, innerWidth - m.offsetWidth - 8)) + 'px';
    m.style.top = Math.max(8, Math.min(at.y, innerHeight - m.offsetHeight - 8)) + 'px';
    const inp = m.querySelector('input');
    if (inp) { inp.value = value; inp.focus(); inp.select(); } else m.querySelector('[data-a=yes]').focus();
    const done = v => { m.hidden = true; m.onclick = m.onkeydown = null; res(v); };
    m.onclick = e => { const a = e.target.dataset.a; if (a) done(a === 'yes' ? (inp ? inp.value : true) : null); };
    m.onkeydown = e => {
      if (e.key === 'Escape') done(null);
      if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); done(inp ? inp.value : true); }
    };
    const watch = new MutationObserver(() => { if (m.hidden || m.className !== 'askbox') { watch.disconnect(); if (m.onclick) res(null); } });
    watch.observe(m, {attributes: true});  // closed by a click elsewhere: cancel
  }));
}
function menuAt(x, y, html, onpick, cls = '') {  // the shared popover (#tabmenu), kept inside the window; cls styles it
  const m = document.getElementById('tabmenu');
  m.className = cls; m.innerHTML = html; m.hidden = false;
  m.style.left = Math.min(x, innerWidth - m.offsetWidth - 8) + 'px'; m.style.top = Math.min(y, innerHeight - m.offsetHeight - 8) + 'px';
  m.onclick = ev => { const b = ev.target.closest('button'); if (!b || b.disabled) return; m.hidden = true; onpick(b.dataset.a, b.dataset.id); };
  m.onkeydown = ev => { if (ev.key === 'Escape') m.hidden = true; };
}
