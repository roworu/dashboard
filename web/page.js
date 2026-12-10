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
};
const ic = (name, color = '') => `<svg class=ic viewBox="0 0 24 24"${color ? ` style="color:${esc(color)}"` : ''}><path d="${PATHS[name] || name}"/></svg>`;
const badge = (lvl, text, title = '') => `<span class="badge ${lvl}"${title ? ` title="${esc(title)}"` : ''}>${text}</span>`;
const btn = (path, body, label, title = '') => `<button data-post="${esc(path)}" data-body="${esc(JSON.stringify(body))}"${title ? ` title="${esc(title)}"` : ''}>${label}</button>`;
const head = (title, extra = '') => `<div class=vh><h2>${title}</h2><span class=dim>${extra}</span></div>`;
const GH = '<svg class=ic viewBox="0 0 16 16"><path fill=currentColor stroke=none d="M8 0a8 8 0 0 0-2.5 15.6c.4 0 .5-.2.5-.4v-1.5c-2.2.5-2.7-1-2.7-1-.4-.9-.9-1.2-.9-1.2-.7-.5.1-.5.1-.5.8.1 1.2.8 1.2.8.7 1.3 1.9.9 2.4.7 0-.5.3-.9.5-1.1-1.8-.2-3.6-.9-3.6-4 0-.9.3-1.6.8-2.1-.1-.2-.4-1 .1-2.1 0 0 .7-.2 2.2.8a7.5 7.5 0 0 1 4 0c1.5-1 2.2-.8 2.2-.8.4 1.1.2 1.9.1 2.1.5.6.8 1.3.8 2.1 0 3.1-1.9 3.8-3.6 4 .3.3.6.8.6 1.5v2.2c0 .2.1.5.6.4A8 8 0 0 0 8 0z"/></svg>';
const agentIcon = () => AGENT ? ic(AGENTS[AGENT.name]?.icon || 'spark', AGENTS[AGENT.name]?.color) : '';
const agentBtn = (d, kind, name) => d.agent && AGENT ? btn('/agent', {kind, name}, agentIcon(), `new ${AGENT.label} tab on ${name}`) : '';
const codeBtn = (d, kind, name) => d.code ? btn('/code', {kind, name}, ic('code'), `VS Code on ${name}`) : '';

// ---- registries the extensions fill ----
const VIEWS = [];     // {id, label, icon, order, src?, draw(data) -> html (may be async), after?(el)}: a view in the bar
const TABS = {};      // key -> {el, name, project, bar() -> html, show(), tip?(), needs?() -> text, rename?(name), close?()}: tabs under their project ('term:<id>')
const BAR = [];       // fn() -> html: buttons under the projects in the left column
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
VIEWS.push({id: 'settings', label: '', icon: 'settings', order: 1000, draw: async () => {  // two panes: the sections, then the one picked (kept in the browser)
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
  + '<h4>Keys</h4>' + group(...[['Go to tab 1…9', IS_MAC ? 'Option + 1…9' : 'Ctrl + Alt + 1…9'], ['Pin or rename a tab', 'right-click it'],
    ...HELP.map(([w, mac, lin]) => [w, IS_MAC ? mac : lin])].map(([w, k]) => infoRow(esc(w), '', `<kbd>${esc(k)}</kbd>`, 'key')))});
// ---- link bar on top, tabs in the left column ----
let view = sessionStorage.getItem('liteView') || '';
const viewOf = id => VIEWS.find(v => v.id === id);
function bar() {
  const link = (k, label, icon, title = '') => `<a href="#" data-v="${esc(k)}"${k === view ? ' class=on' : ''}${title ? ` title="${esc(title)}"` : ''}>${icon}${esc(label)}</a>`;
  const vs = VIEWS.filter(v => v.id !== 'settings');
  $('#bar').innerHTML = vs.map(v => link(v.id, v.label, ic(v.icon))).join('')
    + `<span class=right><button data-refresh title="reload this view, skipping caches">${ic('refresh')}</button>` + link('settings', '', ic('settings'), 'Settings') + '</span>';
  $('#tabs').innerHTML = tabsHtml() + `<div class=tacts>${BAR.map(f => f()).join('')}</div>`;
  favicon();
}
for (const el of [$('#bar'), $('#tabs')]) el.addEventListener('click', e => {
  const a = e.target.closest('[data-v], [data-refresh]'); if (!a) return;
  e.preventDefault();
  if (e.target.closest('[data-x]')) return TABS[a.dataset.v]?.close();
  if (a.dataset.v) show(a.dataset.v);
  else draw(true);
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
const tabOrder = () => { const keys = Object.keys(TABS);
  return openProjects().flatMap(p => { const ks = keys.filter(k => tabProject(k) === p.slug);
    return [...ks.filter(k => TS.pin.includes(k)), ...ks.filter(k => !TS.pin.includes(k))]; }); };
const TAB_MOD = IS_MAC ? 'Option+' : 'Ctrl+Alt+';
const tabHtml = (k, i) => { const t = TABS[k];
  return `<a href="#" data-v="${esc(k)}" class="tab${k === view ? ' on' : ''}${TS.pin.includes(k) ? ' pin' : ''}${t.needs?.() ? ' needs' : ''}"`
    + ` title="${esc((t.tip?.() || t.name) + (i < 9 ? `\n${TAB_MOD}${i + 1}` : ''))}">${t.bar()}${t.close ? `<span class=tclose data-x title="close this tab">${ic('x')}</span>` : ''}</a>`; };
const tabsHtml = () => { const order = tabOrder();
  return openProjects().map(p => { const fold = FOLD.has(p.slug), ks = order.filter(k => tabProject(k) === p.slug);
    return `<div class="proj${fold ? ' fold' : ''}" data-proj="${esc(p.slug)}"><div class="ph${fold && ks.some(k => TABS[k].needs?.()) ? ' needs' : ''}" title="${esc(p.short)}">`
      + `<span class=pf>${ic('chev')}</span><b class=pn>${esc(p.name)}</b>${fold && ks.length ? `<span class=count>${ks.length}</span>` : ''}`
      + `<span class=pb>${PROJ_BTNS.map(f => f(p.slug)).join('')}<button data-pmenu title="new tabs, close or remove">${ic('dots')}</button></span></div>`
      + (fold ? '' : ks.map(k => tabHtml(k, order.indexOf(k))).join('') || '<p class="dim pe">no tabs</p>') + '</div>';
  }).join('') + `<button class=padd data-padd title="open a folder as a project, or reopen a closed one">${ic('plus')}Open project</button>`; };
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
  menu.innerHTML = [['pin', TS.pin.includes(k) ? 'Unpin' : 'Pin'], t.rename && ['rename', 'Rename…']].filter(Boolean).map(([x, l]) => `<button data-a=${x}>${l}</button>`).join('');
  Object.assign(menu.style, {left: e.clientX + 'px', top: e.clientY + 'px'}); menu.hidden = false; menu.dataset.k = k;
});
let menuActs = [];  // what the buttons of a project menu do (data-pa = index)
function menuAt(el, html, acts = []) {  // a menu under el
  const r = el.getBoundingClientRect(); menuActs = acts;
  menu.innerHTML = html; Object.assign(menu.style, {left: r.left + 'px', top: r.bottom + 4 + 'px'}); menu.hidden = false;
}
const projMenu = slug => { const p = PROJECTS.find(x => x.slug === slug);
  return [...PROJ_MENU.map(f => f(slug)).filter(Boolean),
    ['Close', () => confirm(`Close ${p.name}? Its tabs and editors stop.`) && post('/projects/close', {slug}).then(handle)],
    ['Remove', () => confirm(`Remove ${p.name} from the list? Its tabs and editors stop; its files stay.`) && post('/projects/remove', {slug}).then(handle)]]; };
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
  } else if (add) {
    e.stopPropagation();
    const closed = PROJECTS.filter(p => !p.open);
    menuAt(add, closed.map((p, i) => `<button data-pa=${i} title="${esc(p.path)}">Reopen ${esc(p.name)} <span class=dim>${esc(p.short)}</span></button>`).join('')
      + '<div class=porow><input data-popen placeholder="folder: ~/Git/project"><button data-pgo>Open</button></div>', closed.map(p => () => openProject({slug: p.slug})));
    menu.querySelector('[data-popen]').focus();
  } else if (ph && !e.target.closest('button')) { const s = ph.parentElement.dataset.proj; FOLD.has(s) ? FOLD.delete(s) : FOLD.add(s); saveFold(); }
});
menu.addEventListener('keydown', e => { if (e.key === 'Enter' && e.target.matches('[data-popen]')) menu.querySelector('[data-pgo]').click(); });
menu.addEventListener('click', e => {
  const pa = e.target.closest('[data-pa]'), go = e.target.closest('[data-pgo]');
  if (pa) { menu.hidden = true; return menuActs[+pa.dataset.pa]?.(); }
  if (go) { const v = menu.querySelector('[data-popen]').value.trim(); if (v) { menu.hidden = true; openProject({path: v}); } return; }
  if (!e.target.dataset.a) return;
  const a = e.target.dataset.a, k = menu.dataset.k, t = TABS[k]; menu.hidden = true; if (!t) return;
  if (a === 'rename') { const n = prompt('Tab name (empty = automatic)', t.name); if (n !== null) t.rename(n); }
  else if (a === 'pin') { TS.pin = TS.pin.includes(k) ? TS.pin.filter(x => x !== k) : [...TS.pin, k]; saveTabs(); }
});
addEventListener('click', e => { if (!e.target.closest('#menu input')) menu.hidden = true; });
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
