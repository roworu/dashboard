// Page core: a link bar, the projects with their tabs on the left, one view or tab at a time. It keeps to web/API.md.
// Extensions (web/<name>.js) add views (VIEWS), tabs (TABS), project buttons and menu items (PROJ_BTNS, PROJ_MENU), bar
// parts (BAR) and settings (SETTINGS); data comes from /data and their routes, changes from /events.
const $ = s => document.querySelector(s);
const IS_MAC = /Mac/.test(navigator.platform);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => '&#' + c.charCodeAt(0) + ';');
const post = (path, body) => fetch(path, {method: 'POST', headers: {'X-Token': TOKEN, 'Content-Type': 'application/json'}, body: JSON.stringify(body || {})})
  .then(r => r.ok ? r.json() : r.text().then(t => ({toast: {kind: 'err', title: 'HTTP ' + r.status, body: t}})))
  .catch(e => ({toast: {kind: 'err', title: 'dashboard not reachable', body: String(e)}}));
const getJSON = path => fetch(path).then(r => r.json());
let sayTimer;
function say(t, tab = '') {  // a notice under the bar; with a tab key, a click opens that tab
  const m = $('#msg'); clearTimeout(sayTimer);
  m.hidden = !t; m.className = (t?.kind || '') + (tab ? ' click' : ''); m.dataset.tab = tab;
  m.textContent = t ? t.title + (t.body ? '\n' + t.body : '') : '';
  if (t && (t.kind === 'info' || t.kind === 'ok' || tab)) sayTimer = setTimeout(() => say(null), tab ? 15000 : 6000);
}
$('#msg').addEventListener('click', e => { const k = e.currentTarget.dataset.tab; say(null); if (k && TABS[k]) show(k); });
const HANDLERS = [];  // fn(result) after a POST result was handled
function handle(r) {
  if (r.toast) say(r.toast);
  if (r.reload) draw();
  for (const f of HANDLERS) f(r);
}
document.title = 'dashboard';

// Icons: 24px strokes in the text color (Lucide style).
const PATHS = {
  settings: 'M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6',
  spark: 'M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9zM19 16l.8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8z',
  refresh: 'M21 12a9 9 0 1 1-2.6-6.4L21 8M21 3v5h-5',
  ext: 'M15 3h6v6M10 14L21 3M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6',
  msg: 'M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z',
  x: 'M18 6L6 18M6 6l12 12',
  code: 'M16 18l6-6-6-6M8 6l-6 6 6 6',
  look: 'M12 3a9 9 0 1 0 0 18zM12 3a9 9 0 0 1 0 18',
  info: 'M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20zM12 16v-4M12 8h.01',
  plus: 'M12 5v14M5 12h14',
  chev: 'M6 9l6 6 6-6',
  dots: 'M5 12h.01M12 12h.01M19 12h.01',
  sidebar: 'M3 4h18v16H3zM9 4v16',
  search: 'M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM21 21l-5-5',
  pin: 'M12 17v5M9 3h6l-1 7 3 3v2H7v-2l3-3z',
};
const ic = (name, color = '') => `<svg class=ic viewBox="0 0 24 24"${color ? ` style="color:${esc(color)}"` : ''}><path d="${PATHS[name] || name}"/></svg>`;
const badge = (lvl, text, title = '') => `<span class="badge ${lvl}"${title ? ` title="${esc(title)}"` : ''}>${text}</span>`;
const btn = (path, body, label, title = '') => `<button data-post="${esc(path)}" data-body="${esc(JSON.stringify(body))}"${title ? ` title="${esc(title)}"` : ''}>${label}</button>`;
const head = (title, extra = '') => `<div class=vh><h2>${title}</h2><span class=dim>${extra}</span></div>`;
const GH = '<svg class=ic viewBox="0 0 16 16"><path fill=currentColor stroke=none d="M8 0a8 8 0 0 0-2.5 15.6c.4 0 .5-.2.5-.4v-1.5c-2.2.5-2.7-1-2.7-1-.4-.9-.9-1.2-.9-1.2-.7-.5.1-.5.1-.5.8.1 1.2.8 1.2.8.7 1.3 1.9.9 2.4.7 0-.5.3-.9.5-1.1-1.8-.2-3.6-.9-3.6-4 0-.9.3-1.6.8-2.1-.1-.2-.4-1 .1-2.1 0 0 .7-.2 2.2.8a7.5 7.5 0 0 1 4 0c1.5-1 2.2-.8 2.2-.8.4 1.1.2 1.9.1 2.1.5.6.8 1.3.8 2.1 0 3.1-1.9 3.8-3.6 4 .3.3.6.8.6 1.5v2.2c0 .2.1.5.6.4A8 8 0 0 0 8 0z"/></svg>';
const agentIcon = () => AGENT ? ic(AGENTS[AGENT.name]?.icon || 'spark', AGENTS[AGENT.name]?.color) : '';
const agentBtn = (d, kind, name, text = false) => d.agent && AGENT ? btn('/agent', {kind, name}, agentIcon() + (text ? esc(AGENT.label) : ''), `new ${AGENT.label} tab on ${name}`) : '';
const codeBtn = (d, kind, name, text = false) => d.code ? btn('/code', {kind, name}, ic('code') + (text ? 'VS Code' : ''), `VS Code on ${name}`) : '';

// ---- registries the extensions fill ----
const VIEWS = [];     // {id, label, icon, order, src?, draw(data) -> html (may be async), after?(el)}: a view in the bar
const TABS = {};      // key -> {el, name, project, bar() -> html, show(), tip?(), needs?() -> text, rename?(name), describe?(desc), retitle?(), close?()}: tabs under their project ('term:<id>')
const BAR = [];       // fn() -> html: buttons under the projects in the left column
const SEARCH = [];    // {id, label, find: async fn(words) -> [{icon, label, sub, go()}]}: what the search in the bar finds, by source
const PROJ_BTNS = []; // fn(slug) -> html: buttons in a project's header (new agent, shell)
const PROJ_MENU = []; // fn(slug) -> [label, fn()] or null: items of a project's menu, before Close and Remove
const SETTINGS = [];  // {id, label, icon, order, html() -> html (may be async)}: sections of the Settings view, listed on its left; inputs carry data-set=<key>
const SETTERS = {};   // key -> fn(input): a Settings input changed
const TAB_SHOW = [];  // fn() after a view or tab was shown
const terms = {};     // terminal id -> its tab (terminals.js)
const TERM_ADD = [];  // fn(term, msg) when a terminal tab is made (PR bar, AI server output)
const activeTerm = () => view.startsWith('term:') ? terms[view.slice(5)] : null;

// ---- settings kept in this browser ----
const SET = Object.assign({theme: ''}, JSON.parse(localStorage.getItem('liteSettings') || '{}'));
const saveSet = () => localStorage.setItem('liteSettings', JSON.stringify(SET));
const darkOS = matchMedia('(prefers-color-scheme: dark)');
const isDark = () => SET.theme === 'dark' || (SET.theme !== 'light' && darkOS.matches);
const THEME = [];  // fn() after the theme changed
function applyTheme() { document.documentElement.dataset.theme = SET.theme; for (const f of THEME) f(); }
darkOS.addEventListener('change', applyTheme);
const opt = (v, l, cur) => `<option value="${esc(v)}"${v === cur ? ' selected' : ''}>${esc(l)}</option>`;
// Settings rows (macOS / Plasma style): a title with an optional line under it, the control on the right; rows sit in rounded groups.
const rowHead = (title, about) => `<span class=rh>${title}${about ? `<small class=dim>${about}</small>` : ''}</span>`;
const setRow = (title, about, input) => `<label>${rowHead(title, about)}${input}</label>`;  // one control: clicking the title uses it
const infoRow = (title, about, html, cls = '') => `<div class="srow${cls ? ' ' + cls : ''}">${rowHead(title, about)}<span class=rval>${html}</span></div>`;
const group = (...rows) => `<div class=group>${rows.join('')}</div>`;
SETTINGS.push({id: 'look', label: 'Appearance', icon: 'look', order: 10, html: () => '<h3>Appearance</h3>' + group(setRow('Theme', "System follows the computer's light or dark setting",
  '<select data-set=theme>' + [['', 'System'], ['light', 'Light'], ['dark', 'Dark']].map(([v, l]) => opt(v, l, SET.theme)).join('') + '</select>'))});
SETTERS.theme = el => { SET.theme = el.value; saveSet(); applyTheme(); };
VIEWS.push({id: 'settings', label: 'Settings', icon: 'settings', order: 1000, draw: async () => {  // two panes: the sections, then the one picked (kept in the browser)
  const ss = SETTINGS.sort((a, b) => a.order - b.order), cur = ss.find(s => s.id === SET.setPane) || ss[0];
  return head(ic('settings') + 'Settings') + '<div class=setwrap><nav class=setnav>'
    + ss.map(s => `<a href="#" data-setpane="${esc(s.id)}"${s === cur ? ' class=on' : ''}>${ic(s.icon || 'settings')}${esc(s.label)}</a>`).join('')
    + `</nav><div class=form data-pane="${esc(cur.id)}">${await cur.html()}</div></div>`;
}});
$('#view').addEventListener('click', e => {
  const a = e.target.closest('[data-setpane]'); if (!a) return;
  e.preventDefault(); SET.setPane = a.dataset.setpane; saveSet(); draw(true);
});
// About: version, restart and the keys.
SETTINGS.push({id: 'about', label: 'About', icon: 'info', order: 920, html: () => '<h3>About</h3>'
  + group(setRow('Version ' + esc(VERSION), 'pull the dashboard code (fast-forward only); it restarts by itself', btn('/update', {}, 'Update')),
    setRow('Server', 'restart on the current code; tabs keep running in tmux', btn('/reload', {}, 'Restart')))
  + '<h4>Keys</h4>' + group(...[['Go to tab 1…9', IS_MAC ? 'Option + 1…9' : 'Ctrl + Alt + 1…9'], ['Pin, rename or describe a tab', 'right-click it'],
    ...HELP.map(([w, mac, lin]) => [w, IS_MAC ? mac : lin])].map(([w, k]) => infoRow(esc(w), '', `<kbd>${esc(k)}</kbd>`, 'key')))});
// ---- link bar on top, tabs in the left column ----
let view = sessionStorage.getItem('liteView') || '';
const viewOf = id => VIEWS.find(v => v.id === id);
function bar() {
  const link = (k, label, icon) => `<a href="#" data-v="${esc(k)}"${k === view ? ' class=on' : ''}>${icon}${esc(label)}</a>`;
  if (!$('#bar .mid')) $('#bar').innerHTML = `<button data-sidebar title="fold the tabs column to icons, or unfold it">${ic('sidebar')}</button>`  // built once: the search keeps its text and focus
    + `<span class=mid><span class=views></span><label class=search>${ic('search')}<input type=search data-search placeholder="Search" title="search views, tabs and their chats, repos, PRs, tasks and pages"></label></span>`
    + '<span class="right upd"></span>';
  $('#bar .views').innerHTML = VIEWS.map(v => link(v.id, v.label, ic(v.icon))).join('');
  $('#bar .upd').innerHTML = updHtml();
  $('#tabs').innerHTML = tabsHtml() + `<div class=tacts>${BAR.map(f => f()).join('')}</div>`;
  favicon();
}
// ---- the tabs column can fold to a rail of icons (localStorage 'liteSidebar') ----
const sidebar = hide => { document.body.classList.toggle('notabs', hide); localStorage.setItem('liteSidebar', hide ? 'hide' : ''); dispatchEvent(new Event('resize')); };
sidebar(localStorage.getItem('liteSidebar') === 'hide');
// ---- drag the column's right edge to make it wider or narrower (localStorage 'liteTabW') ----
const tabW = w => { w = Math.max(160, Math.min(480, Math.round(w))); document.body.style.setProperty('--tabw', w + 'px'); return w; };
tabW(+localStorage.getItem('liteTabW') || 200);
document.body.append(Object.assign(document.createElement('div'), {id: 'tabsize', title: 'drag to resize the tabs column; double-click: default width'}));
$('#tabsize').addEventListener('pointerdown', e => {
  e.preventDefault(); const h = e.target; h.setPointerCapture(e.pointerId); document.body.classList.add('sizing');
  const move = ev => tabW(ev.clientX), up = ev => { h.removeEventListener('pointermove', move); h.removeEventListener('pointerup', up);
    document.body.classList.remove('sizing'); localStorage.setItem('liteTabW', tabW(ev.clientX)); dispatchEvent(new Event('resize')); };
  h.addEventListener('pointermove', move); h.addEventListener('pointerup', up);
});
$('#tabsize').addEventListener('dblclick', () => { localStorage.setItem('liteTabW', tabW(200)); dispatchEvent(new Event('resize')); });
// ---- the update button: a click pulls the code, then restarts; hover shows the version and whether the code's remote has newer commits ----
let upd = null, updAt = 0;  // the last /update/check result: {new: [lines]} or {error}
const updHtml = () => `<button data-upd>${ic('refresh')}${upd?.new?.length ? '<i class=dot></i>' : ''}</button>`
  + `<div class=pop><b>${esc(VERSION || 'unknown version')}</b><div class=dim${upd?.new?.length ? ` title="${esc(upd.new.join('\n'))}"` : ''}>${!upd ? 'checking for updates…'
    : upd.error ? esc(upd.error) : upd.new.length ? `${upd.new.length} new commit${upd.new.length > 1 ? 's' : ''}` : 'up to date'}</div>`
  + '<div class=dim>Click: update and restart; tabs keep running.</div></div>';
async function updCheck() { if (Date.now() - updAt < 60e3) return; updAt = Date.now(); upd = await post('/update/check'); bar(); }
$('#bar').addEventListener('mouseover', e => { if (e.target.closest('.upd')) updCheck(); });
$('#bar').addEventListener('click', e => {
  if (e.target.closest('[data-upd]')) post('/update').then(r => {  // pull (fast-forward only), then restart on the code
    upd = null; updAt = 0;
    if (r.toast?.kind === 'err') return handle(r);
    post('/reload').then(handle);
  });
  else if (e.target.closest('[data-sidebar]')) sidebar(!document.body.classList.contains('notabs'));
});
// ---- search: every SEARCH source, the hits in a menu under the box; Enter opens the first, ↓ goes into the list ----
const hit = (text, words) => words.every(w => text.toLowerCase().includes(w));
SEARCH.push({id: 'tabs', label: 'Tabs', find: w => [...VIEWS.map(v => ({icon: v.icon, label: v.label, sub: 'view', go: () => show(v.id)})),
  ...tabOrder().map(k => ({icon: 'code', label: TABS[k].name, sub: 'tab · ' + tabProject(k), go: () => show(k)}))].filter(x => hit(x.label + ' ' + x.sub, w))});
const SOFF = new Set(JSON.parse(localStorage.getItem('liteSearchOff') || '[]'));  // search sources turned off in the menu
let searchN = 0, searchTimer;
async function search(box) {
  const n = ++searchN, words = box.value.toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) { menu.hidden = true; return; }
  const on = SEARCH.filter(s => !SOFF.has(s.id));
  const found = await Promise.all(on.map(s => Promise.resolve(s.find(words)).catch(() => [])  // per source: title hits first, at most 8
    .then(r => r.sort((a, b) => !!a.last - !!b.last || hit(b.label, words) - hit(a.label, words)).slice(0, 8))));  // last: stays at the end
  if (n !== searchN) return;  // a newer search runs
  const all = found.flat(), acts = all.map(x => () => { box.value = ''; x.go(); });
  let i = 0;
  const body = on.map((s, k) => found[k].length ? `<h4>${esc(s.label)}</h4>` + found[k].map(x => `<button data-pa=${i++}>${ic(x.icon)}${esc(x.label)}<span class=dim>${esc(x.sub || '')}</span></button>`).join('') : '').join('');
  menuAt(box, '<div class=ssrc>' + SEARCH.map(s => `<button data-ssrc="${esc(s.id)}"${SOFF.has(s.id) ? ' class=off' : ''} title="search ${esc(s.label.toLowerCase())}: on or off">${esc(s.label)}</button>`).join('')
    + '</div>' + (body || '<p class="dim sempty">nothing found</p>'), acts);
  menu.classList.add('found');
}
$('#bar').addEventListener('input', e => { if (e.target.matches('[data-search]')) { clearTimeout(searchTimer); searchTimer = setTimeout(() => search(e.target), 150); } });
$('#bar').addEventListener('keydown', e => {
  if (!e.target.matches('[data-search]')) return;
  if (e.key === 'Escape') { e.target.value = ''; menu.hidden = true; e.target.blur(); }
  else if (e.key === 'Enter') menu.querySelector('[data-pa]')?.click();
  else if (e.key === 'ArrowDown') { e.preventDefault(); menu.querySelector('[data-pa]')?.focus(); }
});
$('#bar').addEventListener('focusin', e => { if (e.target.matches('[data-search]') && e.target.value.trim()) search(e.target); });
for (const el of [$('#bar'), $('#tabs')]) el.addEventListener('click', e => {
  const a = e.target.closest('[data-v]'); if (!a) return;
  e.preventDefault();
  if (e.target.closest('[data-tab-close]')) return TABS[a.dataset.v]?.close();
  if (e.target.closest('[data-tf]')) { const k = a.dataset.v; TFOLD.has(k) ? TFOLD.delete(k) : TFOLD.add(k); localStorage.setItem('liteTabFold', JSON.stringify([...TFOLD])); return bar(); }
  show(a.dataset.v);
});

// ---- tabs: pinned ones first (localStorage 'liteTabs'); right-click a tab to pin or rename it ----
const TS = Object.assign({pin: []}, JSON.parse(localStorage.getItem('liteTabs') || '{}'));
const saveTabs = () => { localStorage.setItem('liteTabs', JSON.stringify(TS)); bar(); };
let want = null;  // a tab a POST asked for ({term} or {editor}), shown once it exists
HANDLERS.push(r => { const k = r.term != null ? 'term:' + r.term : r.editor != null ? 'code:' + r.editor : null; if (k) { want = k; if (TABS[k]) show(k); } });
function tabAdded(k) { bar(); if (want === k || view === k) { want = null; show(k); } }
function tabGone(k) { delete TABS[k]; forgetTab(k); if (view === k) show(VIEWS[0].id); }
function forgetTab(k) { TS.pin = TS.pin.filter(x => x !== k); saveTabs(); }
// ---- projects: each with its tabs under it (pinned ones first); fold one, or use its menu ----
const FOLD = new Set(JSON.parse(localStorage.getItem('liteFold') || '[]'));
const saveFold = () => { localStorage.setItem('liteFold', JSON.stringify([...FOLD])); bar(); };
const openProjects = () => PROJECTS.filter(p => p.open);
const tabProject = k => openProjects().some(p => p.slug === TABS[k].project) ? TABS[k].project : openProjects()[0]?.slug;
// A tab started by another (MCP tab_new) sits under it, indented; a tab with such children folds them (localStorage 'liteTabFold').
const TFOLD = new Set(JSON.parse(localStorage.getItem('liteTabFold') || '[]'));
const tabParent = k => { const t = TABS[k]; return t.parent ? Object.keys(TABS).find(x => x !== k && TABS[x].project === t.project && TABS[x].session === t.parent) : undefined; };
const tabKids = k => Object.keys(TABS).filter(c => tabParent(c) === k);
const tabDown = (k, d = 0) => d < 9 ? tabKids(k).flatMap(c => [c, ...tabDown(c, d + 1)]) : [];  // its children, grandchildren, ...
const tabUp = k => { const up = []; for (let x = tabParent(k); x && up.length < 9; x = tabParent(x)) up.push(x); return up; };  // its parent, grandparent, ...
const tabOrder = () => { const keys = Object.keys(TABS), tree = (k, d = 0) => [k, ...(d < 9 ? tabKids(k).flatMap(c => tree(c, d + 1)) : [])];
  return openProjects().flatMap(p => { const ks = keys.filter(k => tabProject(k) === p.slug && !tabParent(k));
    return [...ks.filter(k => TS.pin.includes(k)), ...ks.filter(k => !TS.pin.includes(k))].flatMap(k => tree(k)); }); };
const TAB_MOD = IS_MAC ? 'Option+' : 'Ctrl+Alt+';
const parentDot = (k, fold) => {  // a parent's dot: the busiest status of it and the tabs under it; a click folds them
  const all = [k, ...tabDown(k)].map(x => TABS[x]), st = all.some(x => x.needs?.()) ? 'ask' : all.some(x => x.busy?.()) ? 'busy' : null;
  return TABS[k].bar().replace(/class="tdot([^"]*)"/, (_, c) => `class="tdot ${st || c.trim()} tf${fold ? ' fold' : ''}" data-tf title="${fold ? 'show' : 'hide'} the tabs it started"`);
};
const tabHtml = (k, i) => { const t = TABS[k], d = tabUp(k).length, kids = tabKids(k), fold = TFOLD.has(k) && kids.length;
  return `<a href="#" data-v="${esc(k)}" class="tab${k === view ? ' on' : ''}${TS.pin.includes(k) ? ' pin' : ''}${t.needs?.() || fold && kids.some(c => TABS[c].needs?.()) ? ' needs' : ''}${d ? ' sub' : ''}"`
    + `${d ? ` style="--d:${d}"` : ''} title="${esc(t.name + (i < 9 ? `\n${TAB_MOD}${i + 1}` : ''))}">`
    + (kids.length ? parentDot(k, fold) : t.bar())
    + (fold ? `<span class=count>${kids.length}</span>` : '') + `${TS.pin.includes(k) ? `<span class=tpin title="pinned (right-click to unpin)">${ic('pin')}</span>` : t.close ? `<span class=tclose data-tab-close title="close this tab">${ic('x')}</span>` : ''}</a>`; };
const initials = n => (n.match(/[A-Za-z0-9]+/g) || [n]).slice(0, 2).map(w => w[0]).join('').toUpperCase().slice(0, 2);  // the folded column's project label
const tabsHtml = () => { const order = tabOrder();
  return openProjects().map(p => { const fold = FOLD.has(p.slug), ks = order.filter(k => tabProject(k) === p.slug);
    return `<div class="proj${fold ? ' fold' : ''}" data-proj="${esc(p.slug)}"><div class="ph${fold && ks.some(k => TABS[k].needs?.()) ? ' needs' : ''}" title="${esc(p.name + '\n' + p.short)}">`
      + `<span class=pf>${ic('chev')}</span><span class=pi>${esc(initials(p.name))}</span><b class=pn>${esc(p.name)}</b>${fold && ks.length ? `<span class=count>${ks.length}</span>` : ''}`
      + `<span class=pb>${PROJ_BTNS.map(f => f(p.slug)).join('')}<button data-pmenu title="new tabs, close or remove">${ic('dots')}</button></span></div>`
      + (fold ? '' : ks.filter(k => !tabUp(k).some(x => TFOLD.has(x))).map(k => tabHtml(k, order.indexOf(k))).join('') || '<p class="dim pe">no tabs</p>') + '</div>';
  }).join('') + `<button class=padd data-padd title="choose a folder to open as a project (or reopen a closed one)">${ic('plus')}Open project</button>`; };
addEventListener('keydown', e => {  // Ctrl+Alt+1..9 (Option on a Mac): the tabs in bar order
  if (!/^Digit[1-9]$/.test(e.code) || !(IS_MAC ? e.altKey && !e.ctrlKey && !e.metaKey : e.ctrlKey && e.altKey)) return;
  const k = tabOrder()[+e.code.slice(5) - 1]; if (k) { e.preventDefault(); e.stopPropagation(); show(k); }
}, true);
const menu = Object.assign(document.createElement('div'), {id: 'menu', hidden: true});
document.body.append(menu);
$('#tabs').addEventListener('contextmenu', e => {
  const a = e.target.closest('a.tab'); if (!a) return;
  e.preventDefault();
  const k = a.dataset.v, t = TABS[k];
  menu.innerHTML = (t.tip ? `<div class=tinfo>${esc(t.tip())}</div>` : '')
    + [['pin', TS.pin.includes(k) ? 'Unpin' : 'Pin'], t.rename && ['rename', 'Rename…'], t.describe && ['describe', 'Describe…'], t.canRetitle && t.agent && ['retitle', 'New description']]
      .filter(Boolean).map(([x, l]) => `<button data-tab-act=${x}>${l}</button>`).join('');
  Object.assign(menu.style, {left: e.clientX + 'px', top: e.clientY + 'px'}); menu.hidden = false; menu.dataset.tab = k;
});
let menuActs = [];  // what the buttons of a project menu do (data-pa = index)
function menuAt(el, html, acts = []) {  // a menu under el
  const r = el.getBoundingClientRect(); menuActs = acts; menu.classList.remove('found');
  menu.innerHTML = html; Object.assign(menu.style, {left: r.left + 'px', top: r.bottom + 4 + 'px'}); menu.hidden = false;
}
const projMenu = slug => { const p = PROJECTS.find(x => x.slug === slug);
  return [...PROJ_MENU.map(f => f(slug)).filter(Boolean),
    ['Close', () => confirm(`Close ${p.name}? Its tabs and editors stop.`) && post('/projects/close', {slug}).then(handle)],
    ['Remove', () => confirm(`Remove ${p.name} from the list? Its tabs and editors stop; its files stay.`) && post('/projects/remove', {slug}).then(handle)]]; };
async function pickProject() {  // the system's folder picker (it reopens a closed project too); without one, a typed path
  say({kind: 'info', title: 'Choose a folder in the window that opened…'});
  const r = await post('/projects/pick'); say(null);
  if (r.nopicker) { const v = prompt('No folder picker on this system. Folder to open as a project:', '~/'); if (v?.trim()) openProject({path: v.trim()}); return; }
  handle(r); if (r.project) { FOLD.delete(r.project); saveFold(); }
}
async function openProject(body) {
  say({kind: 'info', title: 'Opening ' + (body.path || body.slug) + '…'});
  const r = await post('/projects/open', body); handle(r);
  if (r.project) { FOLD.delete(r.project); saveFold(); say(null); }
}
$('#tabs').addEventListener('click', e => {
  const m = e.target.closest('[data-pmenu]'), add = e.target.closest('[data-padd]'), ph = e.target.closest('.ph');
  if (m) {
    e.stopPropagation();  // the page click closes menus
    const items = projMenu(m.closest('[data-proj]').dataset.proj);
    menuAt(m, items.map(([l], i) => `<button data-pa=${i}>${esc(l)}</button>`).join(''), items.map(x => x[1]));
  } else if (add) pickProject(); else if (ph && !e.target.closest('button')) { const s = ph.parentElement.dataset.proj; FOLD.has(s) ? FOLD.delete(s) : FOLD.add(s); saveFold(); }
});
menu.addEventListener('click', e => {
  const pa = e.target.closest('[data-pa]');
  if (pa) { menu.hidden = true; return menuActs[+pa.dataset.pa]?.(); }
  if (!e.target.dataset.tabAct) return;
  const a = e.target.dataset.tabAct, k = menu.dataset.tab, t = TABS[k]; menu.hidden = true; if (!t) return;
  if (a === 'rename') { const n = prompt('Tab name (empty = automatic)', t.name); if (n !== null) t.rename(n); }
  else if (a === 'describe') { const d = prompt('What this tab is about, in a few words (shown under its name)', t.desc || ''); if (d !== null) t.describe(d); }
  else if (a === 'retitle') t.retitle();
  else if (a === 'pin') { TS.pin = TS.pin.includes(k) ? TS.pin.filter(x => x !== k) : [...TS.pin, k]; saveTabs(); }
});
addEventListener('click', e => { if (!e.target.closest('#menu input, [data-search], [data-ssrc]')) menu.hidden = true; });
menu.addEventListener('click', e => {  // a source chip in the search menu: turn it on or off, search again
  const b = e.target.closest('[data-ssrc]'); if (!b) return;
  const k = b.dataset.ssrc; SOFF.has(k) ? SOFF.delete(k) : SOFF.add(k);
  localStorage.setItem('liteSearchOff', JSON.stringify([...SOFF]));
  const box = $('[data-search]'); search(box); box.focus();
});
menu.addEventListener('keydown', e => {  // arrows move through a menu's buttons
  if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
  const bs = [...menu.querySelectorAll('button')], i = bs.indexOf(document.activeElement); e.preventDefault();
  (bs[i + (e.key === 'ArrowDown' ? 1 : -1)] || (e.key === 'ArrowUp' ? $('#bar [data-search]') : null))?.focus();
});
// ---- what needs you (tabs that ask or finished, and what extensions add): a dot on the favicon ----
const HEALTH = [];  // fn() -> [{text, key}]
const needs = () => [...tabOrder().filter(k => TABS[k].needs?.()).map(k => ({text: `${TABS[k].name}: ${TABS[k].needs()}`, key: k})), ...HEALTH.flatMap(f => f())];
const favLink = Object.assign(document.createElement('link'), {rel: 'icon'}); document.head.append(favLink);
function favicon() {
  const n = needs(), busy = Object.values(TABS).some(t => t.busy?.());
  const dot = n.length ? '<circle cx="20" cy="20" r="9" fill="#3b82f6"/>' : busy ? '<path d="M20 12.5a7.5 7.5 0 1 1-7.5 7.5" fill="none" stroke="#f59e0b" stroke-width="4" stroke-linecap="round"/>' : '';
  const href = 'data:image/svg+xml,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" rx="7" fill="#27272a"/>'
    + '<path transform="translate(1.6 1.6) scale(1.2)" d="M3 3h7v9H3zM14 3h7v5h-7zM14 12h7v9h-7zM3 16h7v5H3z" fill="none" stroke="#e4e4e7" stroke-width="1.8" stroke-linejoin="round"/>'
    + (dot && '<circle cx="20" cy="20" r="12" fill="#18181b"/>' + dot) + '</svg>');
  if (favLink.href !== href) favLink.href = href;
}

const shown = {};  // view -> its last HTML: back at once, then fresh data
function show(k) {  // a view id or a tab key
  const t = TABS[k], el = $('#view');
  if (viewOf(view)) shown[view] = el.innerHTML;
  if (!t && k !== view) el.innerHTML = shown[k] || '<p class=dim>loading…</p>';
  if (t && k !== view && FOLD.delete(tabProject(k))) saveFold();  // going to a tab of a folded project: unfold it
  if (t && tabUp(k).some(x => TFOLD.delete(x))) localStorage.setItem('liteTabFold', JSON.stringify([...TFOLD]));  // and of a folded parent tab
  view = k; sessionStorage.setItem('liteView', k);
  el.hidden = !!t; el.dataset.v = k;
  for (const [key, x] of Object.entries(TABS)) x.el.hidden = key !== k;
  if (t) t.show(); else draw();
  for (const f of TAB_SHOW) f();
  bar();
}

let drawing = 0;
async function draw(fresh = false) {
  const v = viewOf(view); if (!v) return;
  const n = ++drawing, el = $('#view');
  let html;
  try {
    const d = v.src ? await getJSON(`/data?src=${v.src}${fresh ? '&fresh=1' : ''}`) : null;
    html = d && (d.error !== undefined || d.empty !== undefined) ? `<p class=${d.error !== undefined ? 'err' : 'dim'}>${esc(d.error ?? d.empty)}</p>` : await v.draw(d, fresh);
  } catch (e) { html = `<p class=err>${esc(e)}</p>`; }
  if (n !== drawing || v.id !== view) return;  // a newer draw runs
  if (el.contains(document.activeElement) && document.activeElement.matches('input:not([type=checkbox]), textarea')) return;  // not under an edit
  if (!fresh && el.querySelector('[data-dirty]')) return;  // a form with unsaved edits
  const open = new Set([...el.querySelectorAll('details[data-k]')].map(x => (x.open ? '+' : '-') + x.dataset.k));
  el.innerHTML = html; el.dataset.v = v.id;
  for (const x of el.querySelectorAll('details[data-k]')) {  // keep what was folded or unfolded over redraws
    if (open.has('+' + x.dataset.k)) x.open = true; else if (open.has('-' + x.dataset.k)) x.open = false;
  }
  v.after?.(el);
}
$('#view').addEventListener('click', e => {
  const b = e.target.closest('button[data-post]');
  if (b) { b.disabled = true; post(b.dataset.post, JSON.parse(b.dataset.body)).then(r => { b.disabled = false; handle(r); }); }
});
$('#view').addEventListener('change', e => { const k = e.target.dataset.set; if (k && SETTERS[k]) SETTERS[k](e.target); });
$('#view').addEventListener('input', e => { const f = e.target.closest('form'); if (f) f.dataset.dirty = 1; });  // see draw: no redraw over unsaved edits

// ---- events ----
const es = new EventSource('/events?token=' + TOKEN);
const on = (ev, f) => es.addEventListener(ev, e => f(JSON.parse(e.data)));
on('hello', d => { if (d.build !== BUILD || d.web !== WEB) location.reload(); });
on('notice', say);
on('projects', l => { PROJECTS = l; bar(); });
