// Tasks (kanban from /api/items) and Pages (/api/docs, /kb/doc): new, edit (raw markdown), agent, remove; 'work' events
// redraw them. Agent tabs get a side panel with the tasks or notes of their repo or project (/api/side).
PATHS.tasks = 'M20 6L9 17l-5-5';
PATHS.pages = 'M4 19.5A2.5 2.5 0 0 1 6.5 17H20V3H6.5A2.5 2.5 0 0 0 4 5.5zM4 19.5A2.5 2.5 0 0 0 6.5 22H20v-5';
PATHS.edit = 'M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z';
const STATES = ['backlog', 'todo', 'doing', 'done'], DONE_SHOWN = 12;
let doc = null, ed = null, focusItem = null;  // the page open in Pages; the file in the editor {path, text, orig, mtime}; a card to open
let items = [], docs = [], scopes = [''];
const W = Object.assign({scope: '', side: 'open'}, JSON.parse(localStorage.getItem('liteWork') || '{}'));  // the space new tasks, pages and uploads go to; the side panel's task filter
const saveW = () => localStorage.setItem('liteWork', JSON.stringify(W));
// W.project: the project Tasks and Pages show ('' for all open ones)
const inProj = s => !W.project || s === W.project || s.startsWith(W.project + '/');
const projPick = () => openProjects().length < 2 ? '' : '<span class=pick>' + [{slug: '', name: 'All'}, ...openProjects()]
  .map(p => `<button data-wproj="${esc(p.slug)}"${W.project === p.slug ? ' class=on' : ''}>${esc(p.name)}</button>`).join('') + '</span>';
const scopeSel = () => `<select data-scope title="where new tasks, pages and uploads go">${scopes.filter(inProj).map(s => opt(s, s || 'project', W.scope)).join('')}</select>`;
async function loadWork() {
  [items, docs, scopes] = await Promise.all([getJSON('/api/items'), getJSON('/api/docs'), getJSON('/api/scopes')]);
  if (!openProjects().some(p => p.slug === W.project)) W.project = '';
  if (!scopes.filter(inProj).includes(W.scope)) W.scope = scopes.find(inProj) ?? '';
}
// [[page]], [[page#part]], [[page|text]] -> a link that opens the page (same space first)
const wiki = (html, scope) => html.replace(/\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|([^\]]+))?\]\]/g, (m, name, text) => {
  const n = name.trim().toLowerCase(), hit = d => d.ext === '.md' && d.name.toLowerCase().replace(/\.md$/, '').split('/').pop() === n;
  const d = docs.find(x => x.scope === scope && hit(x)) || docs.find(hit);
  return d ? `<a href="#" data-work-doc="${esc(d.path)}">${text || name}</a>` : `<span class=dim title="no such page">${text || name}</span>`;
});
const edHtml = () => !ed ? '' : `<div class=editor><div class=edh><b>${esc(ed.path)}</b><span class=right><button data-work-ed=save class=primary>Save</button>`
  + `<button data-work-ed=cancel>Cancel</button></span></div><textarea spellcheck=false>${esc(ed.text)}</textarea></div>`;
async function startEdit(path) {
  if (ed && ed.text !== ed.orig && !confirm('Discard your changes?')) return;
  const r = await post('/item/raw', {path});
  if (r.toast) return say(r.toast);
  ed = {path, text: r.text, orig: r.text, mtime: r.mtime}; draw(); scrollTo(0, 0);
}
const workAgent = (body, title) => AGENT ? `<button data-work-agent="${esc(JSON.stringify(body))}" title="${esc(title)}">${agentIcon()}${esc(AGENT.label)}</button>` : '';
function taskCard(i) {
  const pct = i.total ? Math.round(100 * i.done / i.total) : 0;
  return `<details class=card data-k="${esc(i.path)}" data-work-path="${esc(i.path)}"${i.path === focusItem ? ' open' : ''}><summary>`
    + `<div class=ct>${i.id ? `<span class=num>#${i.id}</span> ` : ''}${esc(i.title)}</div>`
    + `<div class=cm>${i.scope ? `<span class=chip>${esc(i.scope)}</span>` : ''}${i.tags.map(t => `<span class=tag>${esc(t)}</span>`).join('')}</div>`
    + (i.total ? `<div class=prog title="${i.done} of ${i.total} steps"><span style="width:${pct}%"></span></div><div class="cs dim">${i.done}/${i.total}${i.step ? ' · next: ' + esc(i.step) : ''}</div>` : '')
    + `</summary><div class=cb>${wiki(i.html, i.scope)}<div class=cact><select data-work-path="${esc(i.path)}" title="move to">`
    + STATES.map(s => `<option${s === i.state ? ' selected' : ''}>${s}</option>`).join('') + '</select>'
    + (i.editable ? `<button data-work-edit="${esc(i.path)}">${ic('edit')}Edit</button>` : '') + workAgent({kind: 'task', name: (i.scope ? i.scope + '/' : '') + i.name}, 'new agent tab on this task')
    + `<span class=dim>edited ${esc(i.edited)}</span></div></div></details>`;
}
VIEWS.push({id: 'tasks', label: 'Tasks', icon: 'tasks', order: 30, async draw() {
  await loadWork();
  const tasks = items.filter(i => inProj(i.scope)).sort((a, b) => b.mtime - a.mtime);
  return head(ic('tasks') + 'Tasks', `${tasks.filter(i => i.state !== 'done').length} open`)
    + `<div class=tools>${projPick()}${scopeSel()}<button data-work-new=task>${ic('plus')}New task</button></div>` + edHtml() + '<div class=kanban>' + STATES.map(s => {
    const list = tasks.filter(i => i.state === s), cut = s === 'done' ? list.slice(0, DONE_SHOWN) : list;
    return `<div class="col ${s}"><h3>${s} <span class=count>${list.length}</span></h3>${cut.map(taskCard).join('')}`
      + (list.length > cut.length ? `<p class=dim>${list.length - cut.length} older</p>` : '') + '</div>';
  }).join('') + '</div>';
}, after: el => { const c = focusItem && el.querySelector(`details.card[data-work-path="${CSS.escape(focusItem)}"]`); focusItem = null; c?.scrollIntoView({block: 'nearest'}); }});
VIEWS.push({id: 'pages', label: 'Pages', icon: 'pages', order: 40, async draw() {
  await loadWork();
  const d = doc && await getJSON('/kb/doc?path=' + encodeURIComponent(doc)), cur = docs.find(x => x.path === doc);
  const body = !d ? '<p class=dim>Pick a page.</p>' : d.error ? `<p class=err>${esc(d.error)}</p>` : d.html ? `<div class=doc>${wiki(d.html, cur?.scope)}</div>`
    : d.text !== undefined ? `<pre>${esc(d.text)}</pre>` : d.table ? '<table>' + d.table.map(r => '<tr>' + r.map(c => `<td>${esc(c)}</td>`).join('') + '</tr>').join('') + '</table>'
    : d.embed === 'image' ? `<img class=embed src="/kb/file?path=${encodeURIComponent(doc)}" alt="">`
    : d.embed === 'pdf' ? `<iframe class=embed src="/kb/file?path=${encodeURIComponent(doc)}"></iframe>`
    : `<p><a href="/kb/file?path=${encodeURIComponent(doc)}" target=_blank>${ic('ext')}open the file</a></p>`;
  const acts = !doc ? '' : `<div class=cact>${d?.editable && doc.endsWith('.md') ? `<button data-work-edit="${esc(doc)}">${ic('edit')}Edit</button>` : ''}`
    + workAgent({kind: 'doc', name: doc}, 'new agent tab on this page') + `<button data-work-remove="${esc(doc)}" title="move it to the Trash">${ic('x')}Remove</button></div>`;
  const shown = docs.filter(x => inProj(x.scope)), list = [...new Set(shown.map(x => x.scope))];
  return head(ic('pages') + 'Pages', `${shown.length} pages and files`)
    + `<div class=tools>${projPick()}${scopeSel()}<button data-work-new=page>${ic('plus')}New page</button><label class=upload>${ic('plus')}Upload<input type=file multiple hidden></label></div>`
    + edHtml() + '<div class=split><nav class=toc>' + list.map(s => `<h4>${esc(s || 'project')}</h4>`
    + shown.filter(x => x.scope === s).map(x => `<a href="#" data-work-doc="${esc(x.path)}"${x.path === doc ? ' class=on' : ''}>${esc(x.title || x.name)}</a>`).join('')).join('')
    + (list.length ? '' : '<p class=dim>No pages yet.</p>') + `</nav><article>${doc ? `<div class=ah><span class="dim path">${esc(doc)}</span>${acts}</div>` : ''}${body}</article></div>`;
}, after: el => { for (const c of el.querySelectorAll('article input[type=checkbox]')) c.disabled = true; }});  // pages are read-only but in the editor

// Search: tasks and pages with every word; the first line that has them under the title (/work/lines reads the files).
const workGo = (x, fn) => () => { if (!inProj(x.scope)) W.project = ''; fn(); };
async function workHits(w, list) {
  const top = list.sort((a, b) => hit(b.title || b.name, w) - hit(a.title || a.name, w)).slice(0, 8);
  const lines = top.length ? await getJSON('/work/lines?q=' + encodeURIComponent(w.join(' ')) + top.map(x => '&p=' + encodeURIComponent(x.path)).join('')).catch(() => ({})) : {};
  return top.map(x => [x, lines[x.path] || '']);
}
SEARCH.push({id: 'tasks', label: 'Tasks', find: async w => { await loadWork();
  return (await workHits(w, items.filter(i => hit(i.text, w)))).map(([i, l]) => ({icon: 'tasks', label: i.title,
    sub: [i.id ? '#' + i.id : '', i.state, i.scope, l].filter(Boolean).join(' · '), go: workGo(i, () => { focusItem = i.path; show('tasks'); })}));
}});
SEARCH.push({id: 'pages', label: 'Pages', find: async w => { await loadWork();
  return (await workHits(w, docs.filter(d => hit(d.text + ' ' + d.name, w)))).map(([d, l]) => ({icon: 'pages', label: d.title || d.name,
    sub: [d.scope, l].filter(Boolean).join(' · '), go: workGo(d, () => { doc = d.path; show('pages'); })}));
}});
HANDLERS.push(r => {
  if (r.open && !inProj(r.open)) W.project = '';  // show the project of the task or page it opens
  if (r.open) { if (r.items) { focusItem = r.open; show('tasks'); } else { doc = r.open; show('pages'); } }
  else if (r.items || r.docs) draw();
  if (r.edit && r.open) startEdit(r.open);
});
on('work', () => { if (view === 'tasks' || view === 'pages') draw(); sideRender(); });
$('#view').addEventListener('click', async e => {
  const el = e.target.closest('[data-work-doc], [data-work-new], [data-work-edit], [data-work-ed], [data-work-agent], [data-work-remove], [data-wproj]'); if (!el) return;
  e.preventDefault();
  const d = el.dataset;
  if (d.wproj !== undefined) { W.project = d.wproj; if (d.wproj) W.scope = d.wproj; saveW(); draw(); }
  else if (d.workDoc) { doc = d.workDoc; if (view !== 'pages') show('pages'); else { draw(); scrollTo(0, 0); } }
  else if (d.workNew) { const t = prompt(`New ${d.workNew} in ${W.scope || 'the project'}: title`); if (t && t.trim())
    post(d.workNew === 'task' ? '/item/new' : '/kb/new', {title: t.trim(), scope: W.scope, state: 'todo'}).then(handle); }
  else if (d.workEdit) startEdit(d.workEdit);
  else if (d.workEd === 'cancel') { if (ed.text === ed.orig || confirm('Discard your changes?')) { ed = null; draw(); } }
  else if (d.workEd === 'save') {
    const r = await post('/item/save', {path: ed.path, text: ed.text, mtime: ed.mtime});
    if (r.toast?.kind === 'err') return say(r.toast);
    ed = null; handle(r); draw();
  } else if (d.workAgent) post('/agent', JSON.parse(d.workAgent)).then(handle);
  else if (d.workRemove && confirm(`Remove ${d.workRemove}? It goes to the Trash.`)) { doc = null; post('/kb/remove', {path: d.workRemove}).then(handle); }
});
$('#view').addEventListener('input', e => { if (ed && e.target.matches('.editor textarea')) ed.text = e.target.value; });
$('#view').addEventListener('change', async e => {
  const el = e.target, card = el.closest('details.card');
  if (el.matches('[data-scope]')) { W.scope = el.value; saveW(); }
  else if (el.matches('.upload input')) {
    for (const f of el.files) {
      const b64 = await new Promise(res => { const r = new FileReader(); r.onload = () => res(r.result.split(',')[1]); r.readAsDataURL(f); });
      await post('/kb/upload', {scope: W.scope, name: f.name, b64}).then(handle);
    }
  } else if (el.matches('select[data-work-path]')) post('/item/status', {path: el.dataset.workPath, state: el.value}).then(handle);
  else if (card && el.matches('input[type=checkbox][data-md-line]'))
    post('/item/check', {path: card.dataset.workPath, line: +el.dataset.mdLine, checked: el.checked}).then(handle);
});
addEventListener('beforeunload', e => { if (ed && ed.text !== ed.orig) e.preventDefault(); });

// ---- side panel of an agent tab: the tasks (open, or of one status) or the pages of its repo or project, right of the terminal ----
let side = {projects: {}, repos: {}, open: {}};
// An agent tab's scope: its repo, its project in the project folder, else undefined (no panel).
const sideScope = t => {
  if (!t.agent || t.tag) return undefined;
  const inside = d => t.cwd === d || t.cwd?.startsWith(d + '/');
  return Object.keys(side.repos).find(n => inside(side.repos[n])) ?? Object.keys(side.projects).find(n => inside(side.projects[n]));
};
function sideBtns(t, id) {  // the tasks and notes switches at the right edge of the tab, where the panel opens
  const sc = sideScope(t); let b = t.el.querySelector('.sbtns');
  if (sc === undefined) { b?.remove(); return; }
  if (!b) { b = Object.assign(document.createElement('div'), {className: 'sbtns'}); t.el.append(b); }
  b.innerHTML = ['tasks', 'notes'].map(v => `<button data-side=${v} class="${side.open[id] === v ? 'on' : ''}" title="${v === 'tasks' ? 'tasks' : 'pages'} of ${esc(sc || 'the project')}">${ic(v === 'tasks' ? 'tasks' : 'pages')}</button>`).join('');
}
$('#terms').addEventListener('click', e => {
  const b = e.target.closest('[data-side]'); if (!b) return;
  const id = view.slice(5), v = side.open[id] === b.dataset.side ? '' : b.dataset.side;
  if (v) side.open[id] = v; else delete side.open[id];
  post('/side', {id: +id, view: v}); sideRender();
});
async function sideRender() {
  const t = activeTerm(), id = view.slice(5), v = t && side.open[id], repo = t && sideScope(t);
  for (const x of Object.values(terms)) if (x !== t) x.el.classList.remove('hasside');
  if (!t) return;
  sideBtns(t, id);
  let p = t.el.querySelector('.side');
  if (!v || repo === undefined) { if (p) { p.previousElementSibling.remove(); p.remove(); t.el.classList.remove('hasside'); t.fit.fit(); } return; }
  if (!p) {
    p = Object.assign(document.createElement('div'), {className: 'side'}); t.el.insertBefore(p, t.el.querySelector('.sbtns'));
    p.before(Object.assign(document.createElement('div'), {className: 'sidesize', title: 'drag to resize the panel; double-click: default width'}));
  }
  t.el.classList.add('hasside'); t.fit.fit();
  await loadWork();
  const sd = p.dataset.sideDoc && docs.find(d => d.path === p.dataset.sideDoc);
  const mine = items.filter(i => i.scope === repo), of = s => mine.filter(i => s === 'open' ? i.state !== 'done' : i.state === s);
  p.innerHTML = `<h3>${esc(repo || 'project')} · ${v}</h3>` + (v === 'tasks'
    ? `<div class=sst>${['open', ...STATES].map(s => `<button data-sst=${s}${s === W.side ? ' class=on' : ''}>${s}<span class=count>${of(s).length}</span></button>`).join('')}</div>`
      + (of(W.side).sort((a, b) => STATES.indexOf(b.state) - STATES.indexOf(a.state) || b.mtime - a.mtime).slice(0, W.side === 'done' ? DONE_SHOWN : undefined)
        .map(taskCard).join('') || `<p class=dim>No ${W.side} tasks.</p>`) + (W.side === 'done' && of('done').length > DONE_SHOWN ? `<p class=dim>${of('done').length - DONE_SHOWN} older</p>` : '')
    : sd ? `<p><a href="#" data-sdoc="">← pages</a></p><div class=doc>${wiki((await getJSON('/kb/doc?path=' + encodeURIComponent(sd.path))).html || '', repo)}</div>`
    : docs.filter(d => d.scope === repo && d.ext === '.md').map(d => `<a href="#" class=sl data-sdoc="${esc(d.path)}">${esc(d.title || d.name)}</a>`).join('') || '<p class=dim>No pages.</p>');
}
$('#terms').addEventListener('click', e => {
  const a = e.target.closest('[data-sdoc], [data-work-doc], [data-work-edit], [data-work-agent], [data-sst]'); if (!a) return;
  e.preventDefault();
  if (a.dataset.sst) { W.side = a.dataset.sst; saveW(); sideRender(); return; }
  if (a.dataset.workDoc) { doc = a.dataset.workDoc; show('pages'); return; }
  if (a.dataset.workEdit) { show('tasks'); startEdit(a.dataset.workEdit); return; }
  if (a.dataset.workAgent) { post('/agent', JSON.parse(a.dataset.workAgent)).then(handle); return; }
  a.closest('.side').dataset.sideDoc = a.dataset.sdoc; sideRender();
});
$('#terms').addEventListener('change', e => {
  const el = e.target, card = el.closest('details.card');
  if (el.matches('select[data-work-path]')) post('/item/status', {path: el.dataset.workPath, state: el.value}).then(handle);
  else if (card && el.matches('input[type=checkbox][data-md-line]')) post('/item/check', {path: card.dataset.workPath, line: +el.dataset.mdLine, checked: el.checked}).then(handle);
});
// ---- drag the panel's left edge to make it wider or narrower (localStorage 'liteSideW') ----
const sideW = w => { w = Math.max(240, Math.min(800, Math.round(w))); document.body.style.setProperty('--sidew', w + 'px'); return w; };
sideW(+localStorage.getItem('liteSideW') || 340);
$('#terms').addEventListener('pointerdown', e => {
  const h = e.target.closest('.sidesize'); if (!h) return;
  e.preventDefault(); h.setPointerCapture(e.pointerId); document.body.classList.add('sizing');
  const right = h.nextElementSibling.getBoundingClientRect().right;
  const move = ev => sideW(right - ev.clientX), up = ev => { h.removeEventListener('pointermove', move); h.removeEventListener('pointerup', up);
    document.body.classList.remove('sizing'); localStorage.setItem('liteSideW', sideW(right - ev.clientX)); dispatchEvent(new Event('resize')); };
  h.addEventListener('pointermove', move); h.addEventListener('pointerup', up);
});
$('#terms').addEventListener('dblclick', e => { if (e.target.closest('.sidesize')) { localStorage.setItem('liteSideW', sideW(340)); dispatchEvent(new Event('resize')); } });
TAB_SHOW.push(sideRender);
const loadSide = () => getJSON('/api/side').then(d => { side = d; bar(); sideRender(); });
loadSide();
TERM_ADD.push(t => { if (t.agent && sideScope(t) === undefined) loadSide(); });  // a repo or project made after the page loaded
on('projects', loadSide);
// Settings → Storage: the folder every project's tasks and pages live in (/api/store), saved machine-wide over [work] store.
SETTINGS.push({id: 'store', label: 'Storage', icon: 'pages', order: 35, html: async () => {
  const d = await getJSON('/api/store');
  return '<h3>Storage</h3><p class=dim>Where tasks and pages live, for every project on this machine. A synced folder shares them with your other computers: the same project folder name uses the same folder.</p><form data-form=store><div class=group>'
    + setRow('Folder', `empty: the config file's [work] store${d.conf ? ` (${esc(d.conf)})` : ''}`, `<input data-store value="${esc(d.store)}" placeholder="${esc(d.conf || '~/Sync/dashboard')}">`)
    + Object.entries(d.homes).map(([p, h]) => infoRow(esc(p), '', `<code>${esc(h || 'in the project folder')}</code>`)).join('') + '</div>'
    + '<div class=cact><button type=button class=primary data-storeact>Save</button></div></form>';
}});
$('#view').addEventListener('click', e => {
  const f = e.target.closest('[data-storeact]')?.closest('form'); if (!f) return;
  post('/store', {store: f.querySelector('[data-store]').value}).then(r => { handle(r); if (r.toast?.kind !== 'err') { delete f.dataset.dirty; draw(true); } });
});
// Settings → Prompts: the dashboard's prompts (/prompts), files in the store; defaults in prompts/. Settings → Projects: each
// project's notes for its agent tabs, added below the main prompt (optional). Both use the same forms (data-pform).
const parea = text => `<textarea class=ptext spellcheck=false>${esc(text)}</textarea>`;
SETTINGS.push({id: 'prompts', label: 'Prompts', icon: 'edit', order: 36, html: async () => {
  const d = await getJSON('/prompts');
  return '<h3>Prompts</h3><p class=dim>What the dashboard tells every agent tab, in every project. Each is a file in the store; Default puts back the text from the dashboard\'s <code>prompts/</code> folder. $words are filled in.</p>'
    + d.prompts.map(x => `<h4>${esc(x.name)}${x.custom ? ' ' + badge('', 'edited', 'differs from ' + x.default) : ''}</h4><p class="dim note">${esc(x.about)}</p>`
      + `<form data-pform=prompt data-work-key="${esc(x.name)}">${parea(x.text)}<div class=cact><button type=button class=primary data-psave>Save</button>`
      + `<button type=button data-pdefault${x.custom ? '' : ' disabled'}>Default</button><span class=dim>${esc(x.file)}</span></div></form>`).join('');
}});
SETTINGS.push({id: 'projects', label: 'Projects', icon: PATHS.repos ? 'repos' : 'settings', order: 37, html: async () => {
  const d = await getJSON('/prompts');
  return '<h3>Projects</h3><p class=dim>Optional notes for each project\'s agent tabs: its own facts (team, systems, links, where things are). They go below the main prompt (Settings → Prompts → AGENTS.md); empty: the main prompt only.</p>'
    + d.projects.map(x => `<h4 data-pnotes="${esc(x.slug)}">${esc(x.name)}</h4><p class="dim note">${esc(x.path)} · data: ${esc(x.home)}</p>`
      + `<form data-pform=notes data-work-key="${esc(x.slug)}">${parea(x.text)}<div class=cact><button type=button class=primary data-psave>Save</button>`
      + `<span class=dim>${esc(x.file)}</span></div></form>`).join('');
}});
async function projectNotes(slug) {  // Settings → Projects at one project's notes
  SET.setPane = 'projects'; saveSet(); show('settings');
  for (let i = 0; i < 100; i++) {
    const f = $(`#view form[data-pform=notes][data-work-key="${CSS.escape(slug)}"]`);
    if (f) { $(`#view [data-pnotes="${CSS.escape(slug)}"]`).scrollIntoView({block: 'start'}); return f.querySelector('textarea').focus(); }
    await new Promise(r => setTimeout(r, 50));
  }
}
PROJ_MENU.push(slug => ['Notes for agents…', () => projectNotes(slug)]);
$('#view').addEventListener('click', e => {
  const b = e.target.closest('[data-psave], [data-pdefault]'), f = b?.closest('[data-pform]'); if (!f) return;
  const text = b.matches('[data-pdefault]') ? '' : f.querySelector('textarea').value;
  post(f.dataset.pform === 'notes' ? '/project/notes' : '/prompts', f.dataset.pform === 'notes' ? {slug: f.dataset.workKey, text} : {name: f.dataset.workKey, text})
    .then(r => { if (r.toast?.kind !== 'err') delete f.dataset.dirty; handle(r); });
});
