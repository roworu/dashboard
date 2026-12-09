
const $ = s => document.querySelector(s);
let active = 'dash', want = null;
// Extension hooks: the extensions' JS (added after this) pushes into these.
const hooks = {
  tabsets: {},    // name -> {id: tab}; a tab has .el (its pane), .tab (its button) and may have .close(anchor, tab)
  show: [],       // fn(id) after a tab is shown
  resize: [],     // fn() after the tab bar or the tab height changed
  handlers: [],   // async fn(result) after core handled an action result (toast, reload, tab)
  refresh: [],    // fn() on the Refresh button
  busy: [],       // fn() -> true while the page holds unsaved edits: no automatic reload then
  health: [],     // fn() -> [{lvl, text, tab, urgent}], or null while loading: the health light
  healthHome: '', // tab the health light opens when nothing is urgent
  tabmenu: [],    // fn(id) -> [[action, label, run]]: extra items in a tab's right-click menu
  termAdd: [],    // fn(term, msg) when a terminal tab is created (terminals extension)
  agentChange: [],  // fn(AGENT) after the active agent changed (terminals extension)
  theme: [],      // fn() after the page theme changed (System / White / Dark in Settings)
  settings: [],   // {title, about, render(el)}: sections of the Settings tab; a change applies at once
  newtab: [],     // fn() -> [{label, sub, icon, color, run}]: choices of the New tab button below the tabs
  viz: {},       // name -> {label, render(body, data, panel), options}: how panels draw data (web/board.js)
};
const TAB_ICONS = {};
// Page theme, kept in localStorage 'pageTheme': system (follows the OS), white (light) or dark; the header and tab bar follow it. The dark CSS sits in @media (prefers-color-scheme:dark) blocks; a fixed theme switches them on or off.
const darkOS = matchMedia('(prefers-color-scheme: dark)');
const pageTheme = () => localStorage.getItem('pageTheme') || 'system';
const pageDark = () => pageTheme() === 'dark' || (pageTheme() === 'system' && darkOS.matches);
const DARK_RULES = [...document.styleSheets].flatMap(sh => { try { return [...sh.cssRules]; } catch { return []; } })
  .filter(r => r.media && r.media.mediaText.includes('prefers-color-scheme: dark')).map(r => [r, r.media.mediaText]);
function applyTheme() {
  const t = pageTheme();
  for (const [r, text] of DARK_RULES) r.media.mediaText = t === 'white' ? 'not all' : t === 'dark' ? 'all' : text;
  document.body.classList.toggle('white', !pageDark());  // light header and tab bar whenever the page is light
  document.documentElement.style.colorScheme = t === 'white' ? 'light' : t === 'dark' ? 'dark' : 'light dark';
  for (const f of hooks.theme) f();
}
darkOS.addEventListener('change', applyTheme);
applyTheme();  // tab kind -> svg path, filled by extensions
function allTabs() { return Object.assign({}, ...Object.values(hooks.tabsets)); }
function refit() { for (const f of hooks.resize) f(); }

function post(path, body) {
  return fetch(path, {method: 'POST', headers: {'X-Token': TOKEN, 'Content-Type': 'application/json'},
                      body: JSON.stringify(body || {})})
    .then(r => r.ok ? r.json() : r.text().then(t => ({toast: {kind: 'err', title: 'HTTP ' + r.status, body: t}})))
    .catch(e => ({toast: {kind: 'err', title: 'dashboard not reachable', body: String(e)}}));
}
function esc(s) { const d = document.createElement('div'); d.textContent = s; return d.innerHTML; }
const attr = s => esc(s).replace(/"/g, '&quot;');  // for a double-quoted attribute value
function inline(t) {  // like core.inline: escape, then markdown links, `code`, **bold** and bare URLs become HTML
  let out = '', pos = 0;
  for (const m of t.matchAll(/\[([^\]]+)\]\((\S+?)(?:\s+"[^"]*")?\)/g)) {
    out += esc(t.slice(pos, m.index)) + `<a href="${attr(m[2])}" target=_blank>${esc(m[1])}</a>`; pos = m.index + m[0].length;
  }
  return (out + esc(t.slice(pos))).replace(/`([^`]+)`/g, '<code>$1</code>').replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>')
    .replace(/(?<![\w"'/=])(https?:\/\/[^\s<>"')]+)/g, "<a href='$1' target=_blank>$1</a>");
}
function actForm(action, label, fields, primary = false) {  // a button the 'submit' handler below posts as JSON (like core.form)
  return `<form action=${action} class=act>` + Object.entries(fields).map(([k, v]) => `<input type=hidden name=${k} value="${attr(v)}">`).join('')
    + `<button${primary ? ' class=primary' : ''}>${label}</button></form>`;
}
function toast(t) {
  const el = document.createElement('div');
  el.className = 'toast ' + t.kind;
  el.innerHTML = '<button class=x>×</button><b title="' + esc(t.title) + '">' + esc(t.title) + '</b>' + (t.body ? '<pre>' + esc(t.body) + '</pre>' : '');
  el.querySelector('.x').onclick = () => el.remove();
  el.querySelector('pre')?.addEventListener('click', e => { if (!el.dataset.tab) { e.stopPropagation(); el.classList.toggle('open'); } });  // 2 lines, click for all
  $('#toasts').prepend(el);
  [...$('#toasts').children].slice(4).forEach(x => x.remove());  // at most 4, newest on top
  if (t.kind === 'info' || t.kind === 'ok') setTimeout(() => el.remove(), 6000);
  return el;
}
async function handle(res) {
  if (res.toast) toast(res.toast);
  const tab = res.term ?? res.editor;
  if (tab != null) { want = tab; if (allTabs()[tab]) show(tab); }
  if (res.reload) loadPanel();
  for (const f of hooks.handlers) await f(res);
}
function refreshAll() { loadPanel(true); for (const f of hooks.refresh) f(); }
// Endless animations (spinners) all count from the page's start, so every tab moves in step,
// also when one starts later or a tab is moved (moving an element restarts its animations).
document.addEventListener('animationstart', e => {
  for (const a of e.target.getAnimations({subtree: true})) if (a.effect.getTiming().iterations === Infinity) a.startTime = 0;
});
document.addEventListener('toggle', e => {  // toggle does not bubble, so capture
  const d = e.target;
  if (!d.matches || !d.matches('details.grp')) return;
  const shut = JSON.parse(localStorage.getItem('grpFolded') || '[]').filter(g => g !== d.dataset.g);
  localStorage.setItem('grpFolded', JSON.stringify(d.open ? shut : [...shut, d.dataset.g]));
}, true);
document.addEventListener('submit', async e => {
  e.preventDefault();
  const f = e.target, b = f.querySelector('button'), label = b.innerHTML;  // innerHTML: keep the icon
  b.disabled = true; b.textContent = '…';
  const res = await post(f.getAttribute('action'), Object.fromEntries(new FormData(f)));
  b.disabled = false; b.innerHTML = label;
  f.querySelectorAll('input[name=extra]').forEach(i => i.value = '');
  handle(res);
});
const ago = s => s < 90 ? Math.round(s) + ' s' : s < 5400 ? Math.round(s / 60) + ' min' : s < 172800 ? Math.round(s / 3600) + ' h' : Math.round(s / 86400) + ' days';
const when = iso => { const s = (new Date(iso) - Date.now()) / 1000; return s > 0 ? 'in ' + ago(s) : ago(-s) + ' ago'; };
function updateHealth() {  // the light next to the tabs: what needs a look, from every extension
  const parts = hooks.health.map(f => f()), items = parts.filter(Boolean).flat(), h = $('#health');
  h.className = 'health ' + (items.some(i => i.lvl === 'bad') ? 'bad' : items.length ? 'warn' : parts.includes(null) ? '' : 'ok');
  h.querySelector('.hcount').textContent = items.length || '';
  h.title = items.map(i => i.text).join('\n') || 'all good';
  if (typeof markGroups === 'function') markGroups();
}
function goHealth() {  // a tab that needs you first, else the extension's home tab (Dashboard)
  const it = hooks.health.map(f => f()).filter(Boolean).flat().find(i => i.urgent);
  show(it ? it.tab : hooks.healthHome || 'dash');
}

// ---- tabs ----
function show(id) {
  active = String(id);
  sessionStorage.setItem('active', active);  // restored after a reload
  document.querySelectorAll('.tab').forEach(t => t.classList.toggle('active', t.dataset.id === active));
  document.querySelectorAll('body>main').forEach(m => m.hidden = m.id !== active);
  for (const [i, o] of Object.entries(allTabs())) o.el.hidden = i !== active;
  $('#toasts').querySelector(`[data-tab="${active}"]`)?.remove();
  for (const f of hooks.show) f(active);
}
$('#tabs').addEventListener('click', e => {
  const tab = e.target.closest('.tab');
  if (!tab) return;
  const x = e.target.closest('.x');  // the × holds an icon, so the click target may be inside it
  if (x) {
    e.stopPropagation();  // else the document click handler closes the popover at once
    closeTab(tab, x);
  } else show(tab.dataset.id);
});
function closeTab(tab, anchor) {  // running tabs ask first (each tab's close())
  const o = allTabs()[tab.dataset.id];
  if (o && o.close) o.close(anchor, tab);
}
function confirmClose(x, tab, yes) {  // small popover next to the ×, instead of the browser's confirm()
  const m = $('#tabmenu'), r = x.getBoundingClientRect();
  m.className = '';
  m.innerHTML = '<div class=cf><span>Stop <b>' + esc(tab.querySelector('.tl').textContent) + '</b>?</span>'
    + '<div><button class=btn data-a=no>Cancel</button><button class="btn danger" data-a=yes>Stop</button></div></div>';
  m.style.left = r.right + 10 + 'px'; m.style.top = Math.min(r.top - 8, innerHeight - 90) + 'px'; m.hidden = false;
  m.querySelector('[data-a=yes]').focus();
  m.onkeydown = ev => { if (ev.key === 'Escape') m.hidden = true; };
  m.onclick = ev => {
    const a = ev.target.dataset.a; if (!a) return;
    m.hidden = true;
    if (a === 'yes') yes();
  };
}
const es = new EventSource('/events?token=' + TOKEN);
es.addEventListener('hello', e => {  // after a server restart or a web/ change: reload the page if the code changed
  const d = JSON.parse(e.data); if (d.build === BUILD && d.web === WEB) return;
  if (hooks.busy.some(f => f())) toast({kind: 'warn', title: 'Dashboard was updated', body: 'Save your edit, then reload the page.'});
  else location.reload();
});
es.addEventListener('notice', e => toast(JSON.parse(e.data)));

// ---- tab order, pins, groups, left bar; kept in localStorage 'tabs' ----
// Pinned tabs come first, then ungrouped, then each group under its label. Drag a tab onto a tab or a label to move it.
const TS = Object.assign({order: [], pin: [], grp: {}, gorder: [], fold: {}, gcol: {}}, JSON.parse(localStorage.getItem('tabs') || '{}'));
function applyTW() {  // the bar's width, or icons only when folded (TS.mini)
  document.body.classList.toggle('tabsmini', !!TS.mini);
  document.body.style.setProperty('--tw', (TS.mini ? 52 : TS.w || 220) + 'px');
}
applyTW();
function foldTabs() { TS.mini = !TS.mini; applyTW(); saveTabs(); refit(); }
document.documentElement.style.setProperty('--tabh', (TS.tabh || 38) + 'px');
$('#vgrip').addEventListener('mousedown', e => {  // drag to resize the left tab bar
  e.preventDefault();
  const move = ev => { TS.mini = ev.clientX < 90; if (!TS.mini) TS.w = Math.min(600, Math.max(120, ev.clientX)); applyTW(); };  // narrower than 90 px folds it
  const up = () => {
    removeEventListener('mousemove', move); removeEventListener('mouseup', up); saveTabs();
    refit();
  };
  addEventListener('mousemove', move); addEventListener('mouseup', up);
});
// New tab: below the last tab; a menu of what the extensions can open (agent session, shell, VS Code).
const NEWTAB = document.createElement('button');
NEWTAB.className = 'newtab'; NEWTAB.title = 'open a new tab'; NEWTAB.innerHTML = '<i class="i i-plus"></i>New tab';
NEWTAB.onclick = e => {
  e.stopPropagation();  // else the document click closes the menu at once
  const r = NEWTAB.getBoundingClientRect(), items = hooks.newtab.flatMap(f => f());
  menuAt(8, r.bottom + 4, '<div class=menu-h>New tab</div>' + items.map((t, i) =>
    `<button class=ntitem data-a=${i}><svg viewBox="0 0 24 24" style="color:${t.color || 'currentColor'}"><path d="${t.icon}"/></svg>`
    + `<span class=tt><b>${esc(t.label)}</b><span class=meta>${esc(t.sub || '')}</span></span></button>`).join(''), a => items[a].run(), 'ntmenu');
};
// Page text: size (--fs, every px font size in the CSS is scaled by it) and font, kept in localStorage 'pageText'.
const PT = Object.assign({size: 108, font: ''}, JSON.parse(localStorage.getItem('pageText') || '{}'));
const UI_FONTS = ['Inter', 'SF Pro Text', 'Helvetica Neue', 'Avenir Next', 'IBM Plex Sans', 'Roboto', 'Source Sans 3', 'Noto Sans',
  'Open Sans', 'Lato', 'Ubuntu', 'Cantarell', 'Segoe UI', 'Fira Sans', 'Atkinson Hyperlegible', 'Georgia', 'JetBrainsMono NF'];
function applyText() {
  const r = document.documentElement.style;
  r.setProperty('--fs', PT.size / 100);
  if (PT.font) r.setProperty('--uifont', `"${PT.font}", system-ui, sans-serif`); else r.removeProperty('--uifont');
  refit();
}
applyText();
function fontThere(f) {  // installed = draws differently from both fallbacks
  const c = fontThere.c ??= document.createElement('canvas').getContext('2d'), t = 'mmmmmmmmmmlli10OQW@';
  const w = font => { c.font = '32px ' + font; return c.measureText(t).width; };
  return ['serif', 'sans-serif'].some(b => w(`"${f}", ${b}`) !== w(b)) || f === 'JetBrainsMono NF';
}
hooks.settings.push({title: 'Page', about: 'Theme and text of the dashboard (terminals have their own below).', render: el => {
  el.innerHTML = '<label><span>Theme</span><select data-k=theme><option value=system>System (follows the OS)</option><option value=white>Light</option><option value=dark>Dark</option></select></label>'
    + '<label><span>Text size<small class=meta data-v></small></span><input type=range min=90 max=130 step=2 data-k=size></label>'
    + '<label><span>Font<small class=meta>fonts installed on this computer</small></span><select data-k=font><option value="">System</option>'
    + UI_FONTS.filter(fontThere).map(f => `<option style="font-family:'${f}'">${esc(f)}</option>`).join('') + '</select></label>';
  const q = k => el.querySelector(`[data-k=${k}]`), v = () => el.querySelector('[data-v]').textContent = ' ' + PT.size + '%';
  q('theme').value = pageTheme(); q('size').value = PT.size; q('font').value = PT.font; v();
  el.oninput = e => {
    const k = e.target.dataset.k;
    if (k === 'theme') { localStorage.setItem('pageTheme', e.target.value); applyTheme(); return; }
    PT[k] = k === 'size' ? +e.target.value : e.target.value; v();
    localStorage.setItem('pageText', JSON.stringify(PT)); applyText();
  };
}});
hooks.settings.push({title: 'Tab bar', about: 'The list of tabs on the left.', render: el => {
  el.innerHTML = '<label><span>Fold to icons<small class=meta>or drag its edge narrow</small></span><input type=checkbox data-k=mini></label>'
    + '<label><span>Tab height</span><input type=range min=28 max=64 data-k=tabh></label>';
  el.querySelector('[data-k=mini]').checked = !!TS.mini; el.querySelector('[data-k=tabh]').value = TS.tabh || 38;
  el.oninput = e => {
    if (e.target.dataset.k === 'mini') { if (!!TS.mini !== e.target.checked) foldTabs(); return; }
    TS.tabh = +e.target.value; document.documentElement.style.setProperty('--tabh', TS.tabh + 'px'); saveTabs(); refit();
  };
}});
hooks.settings.push({title: 'Dashboard server', about: 'It restarts by itself when its code or a config file changes. Tabs keep running in tmux.', render: el => {
  el.innerHTML = '<label><span>Restart on the current code</span><button class=btn>Restart now</button></label>';
  el.querySelector('button').onclick = () => post('/reload').then(handle);
}});
function saveTabs() { localStorage.setItem('tabs', JSON.stringify(TS)); renderTabs(); }
// Sections: pinned tabs first, then one section per tab type (Agents, Shells, Code; with icons), then your groups
// (TS.grp: tab -> name, TS.gorder; each its own color, TS.gcol). A section label folds it (TS.fold: 't:<type>' / 'm:<group>').
const TYPES = {agent: 'Agents', shell: 'Shells', code: 'Code'};
const TYPE_ICONS = {agent: 'M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9z', shell: 'M4 17l6-6-6-6M12 19h8', code: 'M16 18l6-6-6-6M8 6l-6 6 6 6'};
const GROUP_COLORS = ['#3b82f6', '#ef4444', '#f59e0b', '#22c55e', '#ec4899', '#a855f7', '#06b6d4', '#84cc16'];  // hues far apart
const tabType = t => t.dataset.type || t.dataset.kind || 'other';
const CHEV = '<svg class=gchev viewBox="0 0 24 24"><path d="M6 9l6 6 6-6"/></svg>';
function groupColor(g) {  // a random color no other group has (any color once all are taken)
  if (!TS.gcol[g]) {
    const used = Object.values(TS.gcol), free = GROUP_COLORS.filter(c => !used.includes(c));
    const from = free.length ? free : GROUP_COLORS;
    TS.gcol[g] = from[Math.floor(Math.random() * from.length)];
  }
  return TS.gcol[g];
}
function grpLabel(key, name, n) {
  const l = document.createElement('div'), mine = key.startsWith('m:');
  l.className = 'grp ' + (mine ? 'mine' : 'native') + (TS.fold[key] ? ' folded' : ''); l.dataset.g = key;
  l.draggable = mine;  // your groups move by drag; type sections stay in their order
  if (mine) l.style.setProperty('--gc', groupColor(name));
  const ic = !mine && `<svg class=gico viewBox="0 0 24 24"><path d="${TYPE_ICONS[key.slice(2)] || TAB_ICONS[key.slice(2)] || TYPE_ICONS.agent}"/></svg>`;
  l.innerHTML = `${CHEV}${ic || '<span class=gsw></span>'}<span class=gn>${esc(name)}</span><span class=gdot></span><span class=gc>${n}</span>`;
  l.title = (TS.fold[key] ? 'unfold' : 'fold') + (l.draggable ? '; drag to move the group, right-click to rename or ungroup' : '');
  return l;
}
function renderTabs() {
  const all = allTabs(), ids = Object.keys(all);
  const order = TS.order.filter(i => ids.includes(i)).concat(ids.filter(i => !TS.order.includes(i)));
  const rest = order.filter(i => !TS.pin.includes(i)), els = [...$('#tabs').querySelectorAll('.tab.fixed')];
  for (const i of order.filter(i => TS.pin.includes(i))) { all[i].tab.dataset.grp = ''; all[i].tab.classList.remove('fold'); all[i].tab.style.removeProperty('--gc'); els.push(all[i].tab); }
  const named = [...new Set(rest.map(i => TS.grp[i]).filter(Boolean))];
  TS.gorder = [...(TS.gorder || []).filter(g => named.includes(g)), ...named.filter(g => !(TS.gorder || []).includes(g))];
  const types = [...new Set(rest.filter(i => !TS.grp[i]).map(i => tabType(all[i].tab)))]
    .sort((a, b) => (Object.keys(TYPES).indexOf(a) + 1 || 99) - (Object.keys(TYPES).indexOf(b) + 1 || 99));
  for (const g of Object.keys(TS.gcol)) if (!named.includes(g)) delete TS.gcol[g];
  const sections = [...types.map(t => ['t:' + t, TYPES[t] || t[0].toUpperCase() + t.slice(1), rest.filter(i => !TS.grp[i] && tabType(all[i].tab) === t)]),
                    ...TS.gorder.map(g => ['m:' + g, g, rest.filter(i => TS.grp[i] === g)])];
  for (const [key, name, tids] of sections) {
    const vis = tids.filter(i => !all[i].tab.classList.contains('hide'));
    if (!vis.length) continue;
    els.push(grpLabel(key, name, vis.length));
    for (const i of tids) {
      const t = all[i].tab; t.dataset.grp = key; t.classList.toggle('fold', !!TS.fold[key]);
      if (key.startsWith('m:')) t.style.setProperty('--gc', TS.gcol[name]); else t.style.removeProperty('--gc');
      els.push(t);
    }
  }
  for (const i of ids) all[i].tab.classList.toggle('pinned', TS.pin.includes(i));
  $('#tabs').replaceChildren(...els);
  if (hooks.newtab.length) $('#tabs').append(NEWTAB);
  tabKeys(); markGroups();
}
function markGroups() {  // a folded section still shows that one of its tabs works or needs you
  for (const l of $('#tabs').querySelectorAll('.grp')) {
    const ts = [...$('#tabs').querySelectorAll(`.tab[data-grp="${CSS.escape(l.dataset.g)}"]`)];
    l.classList.toggle('bell', ts.some(t => t.classList.contains('bell')));
    l.classList.toggle('busy', !l.classList.contains('bell') && ts.some(t => t.classList.contains('busy')));
  }
}
function renameGroup(old, name) {
  for (const [i, g] of Object.entries(TS.grp)) if (g === old) { if (name) TS.grp[i] = name; else delete TS.grp[i]; }
  TS.gorder = TS.gorder.map(g => g === old ? name : g).filter(Boolean);
  if (name && TS.fold['m:' + old]) TS.fold['m:' + name] = true;
  if (name && TS.gcol[old]) TS.gcol[name] = TS.gcol[old];
  delete TS.gcol[old];
  delete TS.fold['m:' + old]; saveTabs();
}
function newGroupName() {  // Group 1, Group 2, ... (renamed right after)
  let n = 1; while (Object.values(TS.grp).includes('Group ' + n)) n++;
  return 'Group ' + n;
}
function nameGroup(name, title) {  // ask for a group's name next to its label
  const r = $(`#tabs .grp[data-g="${CSS.escape('m:' + name)}"]`)?.getBoundingClientRect();
  ask({title, text: true, value: name, ok: 'Save', at: r ? {x: r.left, y: r.bottom + 4} : PTR})
    .then(n => { if (n && n.trim() && n.trim() !== name) renameGroup(name, n.trim()); });
}
$('#tabs').addEventListener('click', e => {  // a section label folds or unfolds it
  const l = e.target.closest('.grp'); if (!l) return;
  TS.fold[l.dataset.g] = !TS.fold[l.dataset.g]; if (!TS.fold[l.dataset.g]) delete TS.fold[l.dataset.g];
  saveTabs();
});
// Each of the first 9 tabs shows its hotkey (see 'tab hotkeys' below), in the page's OS style.
const IS_MAC = /mac|iphone|ipad/i.test(navigator.userAgentData?.platform || navigator.platform || navigator.userAgent);
// Not Alt alone off a Mac: Alt + 1..9 switches Firefox tabs on Linux. Ctrl + Alt is free in Firefox, Chrome and common desktops.
const TAB_MOD = IS_MAC ? ['⌥', 'Option'] : ['Ctrl+Alt+', 'Ctrl + Alt'];
function tabKeys() {  // fixed tabs (Dashboard, Settings) have no number
  $('#tabs').querySelectorAll('.tab:not(.fixed):not(.hide):not(.fold)').forEach((t, i) => {
    let k = t.querySelector('.kbd');
    if (!k) { k = document.createElement('kbd'); k.className = 'kbd'; t.insertBefore(k, t.querySelector('.x')); }
    k.textContent = i < 9 ? TAB_MOD[0] + (i + 1) : '';
    k.title = i < 9 ? `${TAB_MOD[1]} + ${i + 1} opens this tab` : '';
  });
}
// Drag a tab: a line shows where it lands (before/after the tab under the mouse, or into a group label).
let dragId = null, dropAt = null;
function dropMark(d) {
  $('#tabs').querySelectorAll('.drop-before,.drop-after,.drop-in,.drop-on').forEach(x => x.classList.remove('drop-before', 'drop-after', 'drop-in', 'drop-on'));
  dropAt = d; if (d) d.el.classList.add(d.grp ? 'drop-before' : d.el.dataset.g !== undefined ? 'drop-in' : d.after === 'on' ? 'drop-on' : d.after ? 'drop-after' : 'drop-before');
}
let dragGrp = null;  // a group label being dragged: it lands before another group's label
$('#tabs').addEventListener('dragstart', e => {
  const g = e.target.closest?.('.grp[draggable=true]');
  if (g) { dragGrp = g.dataset.g; e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', dragGrp); setTimeout(() => g.classList.add('dragging')); return; }
  const t = e.target.closest('.tab'); dragId = t?.dataset.id;
  if (t) { e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', dragId); setTimeout(() => t.classList.add('dragging')); }
});
$('#tabs').addEventListener('dragend', () => { $('#tabs').querySelector('.dragging')?.classList.remove('dragging'); dragId = dragGrp = null; dropMark(null); });
$('#tabs').addEventListener('dragover', e => {
  if (dragGrp) {
    const l = e.target.closest('.grp');
    if (!l || !l.dataset.g.startsWith('m:') || l.dataset.g === dragGrp) return dropMark(null);
    e.preventDefault(); if (dropAt?.el !== l) dropMark({el: l, after: false, grp: true});
    return;
  }
  if (!dragId) return;
  let el = e.target.closest('.tab:not(.fixed),.grp'), after = false;
  if (!el) {  // empty space below the tabs: after the last one
    const all = [...$('#tabs').querySelectorAll('.tab:not(.fixed):not(.hide):not(.fold)')], last = all[all.length - 1];
    if (!last || e.clientY < last.getBoundingClientRect().bottom) return dropMark(null);
    el = last; after = true;
  } else if (el.dataset.g === undefined) {  // top quarter: before, bottom quarter: after, the middle: onto it (a group of the two)
    const r = el.getBoundingClientRect(), y = (e.clientY - r.top) / r.height;
    after = y > .75 ? true : y < .25 || TS.pin.includes(el.dataset.id) ? false : 'on';
  }
  if (el.dataset.id === dragId) return dropMark(null);
  e.preventDefault(); e.dataTransfer.dropEffect = 'move';
  if (dropAt?.el !== el || dropAt.after !== after) dropMark({el, after});
});
$('#tabs').addEventListener('dragleave', e => { if (!$('#tabs').contains(e.relatedTarget)) dropMark(null); });
$('#tabs').addEventListener('drop', e => {
  e.preventDefault();
  const d = dropAt, id = dragId, gk = dragGrp; dropMark(null); dragId = dragGrp = null;
  if (d && gk) {  // move a group before another one
    const o = TS.gorder.filter(g => 'm:' + g !== gk); o.splice(o.indexOf(d.el.dataset.g.slice(2)), 0, gk.slice(2));
    TS.gorder = o; return saveTabs();
  }
  if (!d || !id) return;
  const to = d.el, order = [...$('#tabs').querySelectorAll('.tab:not(.fixed):not(.hide):not(.fold)')].map(x => x.dataset.id).filter(i => i !== id);
  let tid, pin, g, k;  // the dropped tab takes the target's pin state and group, next to it
  // your group's label or tab: join that group; a type section: leave your group (the tab goes to its own type's section)
  if (to.dataset.g !== undefined) { g = to.dataset.g.startsWith('m:') ? to.dataset.g.slice(2) : ''; pin = false; tid = order.find(i => to.dataset.g === allTabs()[i]?.tab.dataset.grp); k = order.indexOf(tid); }
  else { tid = to.dataset.id; pin = TS.pin.includes(tid); g = TS.grp[tid]; k = order.indexOf(tid) + (d.after ? 1 : 0); }
  let fresh = '';  // onto a tab outside your groups: a new group of the two
  if (d.after === 'on' && !g) { g = fresh = newGroupName(); TS.grp[tid] = g; }
  order.splice(k < 0 ? order.length : k, 0, id);
  TS.order = order; TS.pin = TS.pin.filter(i => i !== id); if (pin) TS.pin.push(id);
  if (g) TS.grp[id] = g; else delete TS.grp[id];
  saveTabs();
  if (fresh) nameGroup(fresh, 'Name the new group');
});
$('#tabs').addEventListener('contextmenu', e => {
  const l = e.target.closest('.grp');
  if (l) {
    e.preventDefault();
    const g = l.dataset.g, mine = g.startsWith('m:'), others = [...$('#tabs').querySelectorAll('.grp')].filter(x => x !== l);
    menuAt(e.clientX, e.clientY, (mine ? '<button data-a=rename>Rename group…</button><button data-a=color>Another color</button><button data-a=ungroup>Ungroup</button><hr>' : '')
      + `<button data-a=fold>${TS.fold[g] ? 'Unfold' : 'Fold'}</button>` + (others.length ? '<button data-a=solo>Fold the others</button>' : '')
      + '<button data-a=all>Unfold all</button>', a => {
      if (a === 'rename') return nameGroup(g.slice(2), 'Rename group');
      if (a === 'ungroup') return renameGroup(g.slice(2), '');
      if (a === 'color') { const n = g.slice(2), old = TS.gcol[n]; do { delete TS.gcol[n]; groupColor(n); } while (TS.gcol[n] === old); }
      if (a === 'fold') TS.fold[g] = !TS.fold[g];
      if (a === 'solo') { for (const x of others) TS.fold[x.dataset.g] = true; delete TS.fold[g]; }
      if (a === 'all') TS.fold = {};
      saveTabs();
    });
    return;
  }
  const tab = e.target.closest('.tab'); if (!tab) return;
  e.preventDefault();
  const id = tab.dataset.id, pinned = TS.pin.includes(id), m = $('#tabmenu'), fixed = tab.classList.contains('fixed');
  m.className = '';
  const extra = fixed ? [] : hooks.tabmenu.flatMap(f => f(id));
  const groups = (TS.gorder || []).filter(g => g !== TS.grp[id]);
  m.innerHTML = (fixed ? '' : '<button data-a=pin>' + (pinned ? 'Unpin' : 'Pin') + '</button><button data-a=grp>Add to new group…</button>'
                + groups.map((g, i) => `<button data-a=to${i}>Move to ${esc(g)}</button>`).join('')
                + (TS.grp[id] ? '<button data-a=ungrp>Remove from group</button>' : '')
                + extra.map(([a, label]) => `<button data-a="${esc(a)}">${esc(label)}</button>`).join('') + '<button data-a=close>Close</button><hr>')
                + `<label>Tab height <input type=range min=28 max=64 value=${TS.tabh || 38}></label>`;
  m.style.left = e.clientX + 'px'; m.style.top = e.clientY + 'px'; m.hidden = false;
  m.querySelector('input').oninput = ev => {  // all tabs, fixed ones too; the header grows with them
    TS.tabh = +ev.target.value; document.documentElement.style.setProperty('--tabh', TS.tabh + 'px');
    localStorage.setItem('tabs', JSON.stringify(TS));
    refit();
  };
  m.onclick = ev => {
    const a = ev.target.dataset.a; if (!a) return;
    m.hidden = true;
    const x = extra.find(i => i[0] === a);
    if (x) return x[2]();
    if (a === 'pin') TS.pin = pinned ? TS.pin.filter(i => i !== id) : [...TS.pin, id];
    if (a === 'grp') { TS.grp[id] = newGroupName(); saveTabs(); return nameGroup(TS.grp[id], 'Name the new group'); }
    if (a.startsWith('to')) TS.grp[id] = groups[+a.slice(2)];
    if (a === 'close') return closeTab(tab, tab);
    if (a === 'ungrp') delete TS.grp[id];
    saveTabs();
  };
});
document.addEventListener('click', e => { if (!e.target.closest('#tabmenu')) $('#tabmenu').hidden = true; });

// ---- tab hotkeys: Option (Mac) or Ctrl + Alt (else) + 1..9 = tab N, + [ or ] = previous / next ----
// Capture phase, so the terminal never gets them. e.code, because Option+digit types a symbol on a Mac.
addEventListener('keydown', e => {
  if (!e.altKey || e.metaKey || e.ctrlKey === IS_MAC) return;  // Ctrl is needed off a Mac and must be off on a Mac
  const ids = [...$('#tabs').querySelectorAll('.tab')].map(x => x.dataset.id), i = ids.indexOf(active);
  let to;
  if (/^Digit[1-9]$/.test(e.code)) to = [...$('#tabs').querySelectorAll('.tab:not(.fixed):not(.hide):not(.fold)')][+e.code.slice(5) - 1]?.dataset.id;
  else if (e.code === 'BracketLeft') to = ids[(i - 1 + ids.length) % ids.length];
  else if (e.code === 'BracketRight') to = ids[(i + 1) % ids.length];
  else return;
  e.preventDefault(); e.stopPropagation();
  if (to) show(to);
}, true);
tabKeys();
function showHelp() {
  let d = $('#helpdlg');
  if (!d) {
    const rows = [
      ['Go to tab 1…9 (Dashboard and Settings have no number)', 'Option + 1…9', 'Ctrl + Alt + 1…9'],
      ['Previous / next tab', 'Option + [ / ]', 'Ctrl + Alt + [ / ]'],
      ...HELP,
      ['Tab menu: rename, pin, add to a group, tab height', 'right-click a tab', 'right-click a tab'],
      ['Fold a section; rename or ungroup your group', 'click its label; right-click it', 'click its label; right-click it'],
      ['Move a tab into a group / move a group', 'drag the tab onto it / drag its label', 'drag the tab onto it / drag its label'],
      ['Move a tab', 'drag it', 'drag it'],
      ['Move a panel', 'drag its title bar', 'drag its title bar'],
      ['Resize a panel', 'drag an edge or corner', 'drag an edge or corner'],
      ['Panel menu: edit, duplicate, view, remove', '⋯ on the panel', '⋯ on the panel'],
      ['Add panels; new, rename, reset or delete boards', 'Board button (top right)', 'Board button (top right)'],
    ];
    d = document.createElement('dialog'); d.id = 'helpdlg';
    d.innerHTML = '<h3>Keys</h3><table><tr><th></th><th>Mac</th><th>Linux</th></tr>'
      + rows.map(r => '<tr>' + r.map(c => '<td>' + esc(c) + '</td>').join('') + '</tr>').join('')
      + '</table><p class=meta>Cmd/Ctrl + 1…9 and Ctrl + Tab belong to the browser; a page cannot take them.</p>'
      + '<div class=dlgb><button class=btn onclick="this.closest(\'dialog\').close()">Close</button></div>';
    document.body.append(d);
  }
  d.showModal();
}
// Tooltips: [title] shows at once in a small box (the browser's own waits about a second). A popover, so it shows above dialogs.
// The title moves to data-tip on hover, else the browser's tooltip shows too; code that sets title again just moves it again.
const tip = document.createElement('div'); tip.id = 'tip'; tip.popover = 'manual'; document.body.append(tip);
let tipEl = null;
function hideTip() { tipEl = null; if (tip.matches(':popover-open')) tip.hidePopover(); }
document.addEventListener('mouseover', e => {
  const el = e.target.closest?.('[title],[data-tip]');
  if (el === tipEl) return;
  hideTip();
  if (!el) return;
  if (el.title) { el.dataset.tip = el.title; el.removeAttribute('title'); }
  if (!el.dataset.tip) return;
  tipEl = el; tip.textContent = el.dataset.tip; tip.showPopover();
  const r = el.getBoundingClientRect(), w = tip.offsetWidth, h = tip.offsetHeight;
  tip.style.left = Math.max(4, Math.min(r.left + r.width / 2 - w / 2, innerWidth - w - 4)) + 'px';
  tip.style.top = (r.bottom + 6 + h > innerHeight ? r.top - h - 6 : r.bottom + 6) + 'px';
});
document.addEventListener('mousedown', hideTip, true);
document.documentElement.addEventListener('mouseleave', hideTip);
addEventListener('scroll', hideTip, true);
