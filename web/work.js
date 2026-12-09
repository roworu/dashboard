
// ---- tasks (board, /api/items) and the knowledge base (its own page, /api/docs) ----
const W = Object.assign({tscope: '*', tq: '', nscope: '*', nq: '', ntab: 'pages', sel: '', fold: {}}, JSON.parse(localStorage.getItem('work2') || '{}'));
const STATES = ['backlog', 'todo', 'doing', 'done'], LABEL = {backlog: 'Backlog', todo: 'To do', doing: 'Doing', done: 'Done'};
let items = [], scopes = [''], ed = null, detail = '';  // ed: {path, text, orig, mtime} while editing; detail: task open in the popup
const scopeName = s => s || 'Workspace';
const itemName = it => (it.scope ? it.scope + '/' : '') + it.name;  // agent target name
const saveW = () => localStorage.setItem('work2', JSON.stringify(W));
const byEdited = (a, b) => b.edited.localeCompare(a.edited);
const matches = (it, q) => q.toLowerCase().split(/\s+/).filter(Boolean).every(w => it.text.includes(w) || it.tags.some(t => t.includes(w)));
function relDay(s) {  // 'YYYY-MM-DD HH:MM' -> today, yesterday, 3 d ago, or the date
  const d = Math.round((new Date(new Date().toDateString()) - new Date(s.slice(0, 10) + 'T00:00')) / 864e5);
  return d <= 0 ? 'today' : d === 1 ? 'yesterday' : d < 7 ? d + ' d ago' : s.slice(0, 10);
}
const scopeOptions = v => ['*', ...scopes].map(s => `<option value="${esc(s)}"${s === v ? ' selected' : ''}>${s === '*' ? 'All: workspace and repos' : esc(scopeName(s))}</option>`).join('');
const tagsHtml = (it, n = 99) => it.tags.length ? `<div class=tags>${it.tags.slice(0, n).map(t => `<span class=tag data-tag="${esc(t)}">#${esc(t)}</span>`).join('')}`
  + (it.tags.length > n ? `<span title="${esc(it.tags.slice(n).join(', '))}">+${it.tags.length - n}</span>` : '') + '</div>' : '';
async function loadItems() {
  if (ed || !($('#kanban') || $('#nlist'))) return;  // don't re-render under the editor; no panel on a board
  [items, scopes, docs] = await Promise.all(['/api/items', '/api/scopes', '/api/docs'].map(async u => (await fetch(u)).json()));
  docView = null;  // documents may have changed
  for (const k of ['tscope', 'nscope']) if (W[k] !== '*' && !scopes.includes(W[k])) W[k] = '*';
  const has = p => items.some(i => i.path === p), other = p => p.includes('/open/') ? p.replace('/open/', '/done/') : p.replace('/done/', '/open/');
  if (detail && !has(detail)) detail = has(other(detail)) ? other(detail) : '';
  saveW(); renderAll();
}
function renderAll() { renderBoard(); renderKB(); renderSides(); }
// One task, read or edited: title, facts, buttons, body (checkboxes tick in place, [[page]] links open the knowledge base).
function reader(it, closable) {
  const facts = [`<span class=kscope>${esc(scopeName(it.scope))}</span>`, it.total ? `<span>${it.done}/${it.total} done</span>` : '',
    `<span title="${esc(it.edited)}">edited ${relDay(it.edited)}</span>`, it.created ? `<span>created ${esc(it.created.slice(0, 10))}</span>` : ''];
  const acts = [
    `<select data-ract=state title="status">${STATES.map(s => `<option value=${s}${s === it.state ? ' selected' : ''}>${LABEL[s]}</option>`).join('')}</select>`,
    AGENT ? `<button class="btn primary" data-ract=agent><i class="i i-agent"></i>${esc(AGENT.label)}</button>` : '',
    it.editable ? '<button class=btn data-ract=edit><i class="i i-edit"></i>Edit</button>' : '<span class=meta title="secret-looking lines: edit it in your editor"><i class="i i-lock"></i> read only</span>',
    closable ? '<span class=grow></span><button class=ib data-ract=close title="close"><i class="i i-x"></i></button>' : ''];
  const body = ed && ed.path === it.path
    ? `<textarea class=ed></textarea><div class=act><button class=primary data-ed=save>Save</button><button data-ed=cancel>Cancel</button><span class=meta>Ctrl+S saves · Esc cancels</span></div>`
    : `<div class=rd-b>${wikiHtml(it.html, '', it.scope)}</div><div class=rd-p>${esc(it.path)}</div>`;
  return `<div class=reader data-path="${esc(it.path)}"><div class=rd-t>${kid(it)}${esc(it.title)}</div><div class=rd-m>${facts.join('')}</div>`
    + `${tagsHtml(it)}<div class=rd-a>${acts.join('')}</div>${body}</div>`;
}
function bindEditor() {
  const ta = document.querySelector('.reader textarea.ed'); if (!ta || !ed) return;
  ta.value = ed.text;
  ta.style.height = Math.min(Math.max(ta.scrollHeight + 10, 320), innerHeight * 0.7) + 'px';
  ta.oninput = () => { ed.text = ta.value; };
  ta.onkeydown = e => {
    if ((e.ctrlKey || e.metaKey) && e.key === 's') { e.preventDefault(); saveEdit(); }
    if (e.key === 'Escape') cancelEdit();
  };
  if (!ta.dataset.f) { ta.dataset.f = 1; ta.focus(); }
}
// ---- board ----
const kid = it => it.id ? `<span class=kid>#${it.id}</span> ` : '';  // the task number, like a ticket's
function kcard(it) {
  const pct = it.total ? Math.round(100 * it.done / it.total) : null;
  return `<div class="kcard${detail === it.path ? ' on' : ''}" draggable=true data-path="${esc(it.path)}"><div class=kt>${kid(it)}${esc(it.title)}</div>${tagsHtml(it, 3)}
    <div class=km>${W.tscope === '*' && it.scope ? `<span class=kscope>${esc(it.scope)}</span>` : ''}
    ${pct === null ? '' : `<span>${it.done}/${it.total}</span><span class=mini><span style="width:${pct}%"></span></span>`}<span class=grow></span><span>${relDay(it.edited)}</span></div></div>`;
}
function renderDetail() {  // the task popup, over any page (the board, a terminal's side panel)
  if (!$('#tpop')) {
    document.body.insertAdjacentHTML('beforeend', '<div id=tpop hidden><div id=tdetail></div></div>');
    $('#tpop').addEventListener('mousedown', e => { if (e.target.id === 'tpop') closeDetail(); });  // a click outside the box
  }
  const it = items.find(i => i.path === detail);
  $('#tpop').hidden = !it; $('#tdetail').innerHTML = it ? reader(it, true) : '';
  bindEditor();
}
async function closeDetail() { if (!ed || await cancelEdit()) { detail = ''; renderBoard(); } }
addEventListener('keydown', e => { if (e.key === 'Escape' && detail && !e.target.closest('textarea.ed') && !$('#tpop').hidden) closeDetail(); });  // Esc in the editor cancels only the edit
function renderBoard() {
  renderDetail();
  if (!$('#kanban')) return;
  const list = items.filter(it => it.kind === 'task' && (W.tscope === '*' || it.scope === W.tscope) && matches(it, W.tq)).sort(byEdited);
  $('#kanban').innerHTML = STATES.map(st => {
    const col = list.filter(it => it.state === st);
    return `<div class=kcol data-st=${st}><div class=kh><span class="kdot ${st}"></span>${LABEL[st]}<span class=kn>${col.length}</span>`
      + `<button class=ib data-new=${st} title="new task here"><i class="i i-plus"></i></button></div>`
      + `<div class=kl>${col.map(kcard).join('') || '<p class=kempty>Drop a task here</p>'}</div></div>`;
  }).join('');
  $('#tscope').innerHTML = scopeOptions(W.tscope);
  $('#tcount').textContent = `${list.length} task${list.length === 1 ? '' : 's'}`;
  if ($('#tq') !== document.activeElement) $('#tq').value = W.tq;
}
// Drop on another column: change the status, then offer an agent session that knows about the change.
async function moveTask(path, st, at) {
  const it = items.find(i => i.path === path);
  if (!it || it.state === st) return;
  if (ed && ed.path === path && !(await cancelEdit())) return;
  const res = await post('/item/status', {path, state: st});
  await handle(res);
  if (!res.moved || !AGENT) return;
  const {from, to} = res.moved;
  if (await ask({title: `${it.title}: ${LABEL[from]} → ${LABEL[to]}`, ok: 'Start session', at,
                 body: `Start a new ${AGENT.label} session? It is told the status changed and checks the task, its tickets, PRs and knowledge base pages against it.`}))
    post('/agent', {kind: 'task', name: itemName(it), extra: `Its status on the task board just changed from "${LABEL[from]}" to "${LABEL[to]}". `
      + 'Take that into account: check the task file, its tickets, PRs and the knowledge base pages it links against the new status, update what needs it, and tell me what you changed or what is missing.'}).then(handle);
}
function boardMount() {
  const kb = $('#kanban');
  kb.addEventListener('dragstart', e => { const c = e.target.closest('.kcard'); if (!c) return; e.dataTransfer.setData('text/plain', c.dataset.path); c.classList.add('drag'); });
  kb.addEventListener('dragend', e => { e.target.closest('.kcard')?.classList.remove('drag'); kb.querySelectorAll('.over').forEach(c => c.classList.remove('over')); });
  kb.addEventListener('dragover', e => { const c = e.target.closest('.kcol'); if (!c) return; e.preventDefault();
    kb.querySelectorAll('.over').forEach(x => x !== c && x.classList.remove('over')); c.classList.add('over'); });
  kb.addEventListener('drop', e => { const c = e.target.closest('.kcol'); if (!c) return; e.preventDefault(); c.classList.remove('over');
    moveTask(e.dataTransfer.getData('text/plain'), c.dataset.st, {x: e.clientX, y: e.clientY}); });
  kb.addEventListener('click', e => {
    const tag = e.target.closest('.tag'); if (tag) { W.tq = tag.dataset.tag; saveW(); return renderBoard(); }
    const n = e.target.closest('[data-new]'); if (n) return newItem('task', n.dataset.new);
    const c = e.target.closest('.kcard'); if (!c) return;
    if (ed && ed.path !== c.dataset.path) return;  // finish the edit first
    detail = c.dataset.path; renderBoard();
  });
  $('#tq').addEventListener('input', e => { W.tq = e.target.value; saveW(); renderBoard(); });
  $('#tscope').addEventListener('change', e => { W.tscope = e.target.value; saveW(); renderBoard(); });
  $('#newtask').onclick = () => newItem('task', 'todo');
}
// ---- knowledge base: spaces (workspace, repos) | list (pages or files) | reader; pages link with [[page-name]] ----
let docs = [], docView = null, kbHist = [];  // docView: {path, data} of the item on screen (/kb/doc); kbHist: where links came from
const docCache = new Map();  // path -> /kb/doc result, for link previews
const FTYPE = {'.md': 'md', '.pdf': 'pdf', '.csv': 'csv', '.tsv': 'csv', '.xlsx': 'csv', '.xls': 'csv', '.png': 'img', '.jpg': 'img', '.jpeg': 'img',
               '.gif': 'img', '.svg': 'img', '.docx': 'doc', '.doc': 'doc', '.pptx': 'ppt', '.txt': 'txt', '.json': 'txt'};
const fsize = n => n < 1024 ? n + ' B' : n < 1048576 ? Math.round(n / 1024) + ' KB' : (n / 1048576).toFixed(1) + ' MB';
const pageTitle = d => d.title || d.name.split('/').pop();
const norm = s => s.toLowerCase().replace(/\.md$/, '').replace(/[\s_]+/g, '-');
function resolveLink(target, from, scope) {  // [[name]] or a relative .md path -> a page path ('' if none); the same space wins
  try { target = decodeURIComponent(target); } catch {}
  const pages = docs.filter(d => d.ext === '.md');
  if (/\.md$/i.test(target) && from) {
    const out = [];
    for (const p of (from.slice(0, from.lastIndexOf('/')) + '/' + target).split('/')) p === '..' ? out.pop() : p && p !== '.' && out.push(p);
    if (pages.some(d => d.path === out.join('/'))) return out.join('/');
  }
  const n = norm(target.split('/').pop()), hits = pages.filter(d => norm(d.name.split('/').pop()) === n || norm(d.title || '') === n);
  return (hits.find(d => d.scope === scope) || hits[0])?.path || '';
}
function wikiHtml(html, from, scope) {  // [[page]], [[page#part]], [[page|label]] -> in-page links (html is already escaped); not in code
  return html.split(/(<pre[\s\S]*?<\/pre>|<code>[\s\S]*?<\/code>)/).map((part, i) => i % 2 ? part : part.replace(/\[\[([^\]|#]+)(#[^\]|]*)?(?:\|([^\]]+))?\]\]/g, (m, t, h, label) => {
    const p = resolveLink(t.trim().replace(/&amp;/g, '&'), from, scope);
    return p ? `<a class=kbl data-kb="${esc(p)}" href="#">${label || esc(pageTitle(docs.find(d => d.path === p)))}</a>` : `<span class=kbmiss title="no page named ${t}">${label || t}</span>`;
  })).join('');
}
function wikiAnchors(el, from, scope) {  // relative [text](other.md) links in rendered pages open in the knowledge base too
  for (const a of el.querySelectorAll('.rd-b a[href]')) {
    const href = decodeURIComponent(a.getAttribute('href')).split('#')[0];
    if (/^[a-z]+:|^\//i.test(href) || !/\.md$/i.test(href)) continue;
    const p = resolveLink(href, from, scope);
    if (p) { a.dataset.kb = p; a.classList.add('kbl'); a.removeAttribute('target'); a.href = '#'; }
  }
}
const crumb = (scope, ...rest) => `<div class=rd-crumb>${kbHist.length ? '<a href="#" data-kbback>← Back</a><span class=sep>|</span>' : ''}${[esc(scopeName(scope)), ...rest].join(' <span>›</span> ')}</div>`;
const cell = c => /^https?:\/\/\S+$/.test(c.trim())  // a URL cell is a short link, not a tall column of text
  ? `<td><a href="${esc(c.trim())}" target=_blank title="${esc(c.trim())}">${esc(c.trim().split('/')[2].replace(/^www\./, ''))} ↗</a></td>` : `<td>${esc(c)}</td>`;
function docReader(d) {
  const v = docView && docView.path === d.path ? docView.data : null, url = '/kb/file?path=' + encodeURIComponent(d.path), page = d.ext === '.md';
  const acts = [AGENT ? `<button class="btn primary" data-ract=agent><i class="i i-agent"></i>Ask ${esc(AGENT.label)}</button>` : '',
    v && v.editable ? '<button class=btn data-ract=edit><i class="i i-edit"></i>Edit</button>' : '',
    `<a class=btn href="${url}" target=_blank>${page ? 'Raw' : 'Open file'} ↗</a>`,
    '<span class=grow></span><button class="btn ghost" data-ract=remove title="move to the Trash"><i class="i i-x"></i>Remove</button>'];
  const t = v && v.table;
  const body = ed && ed.path === d.path
    ? `<textarea class=ed></textarea><div class=act><button class=primary data-ed=save>Save</button><button data-ed=cancel>Cancel</button><span class=meta>Ctrl+S saves · Esc cancels · link pages with [[page-name]]</span></div>`
    : !v ? '<p class=meta>loading…</p>' : v.error ? `<p class=err>${esc(v.error)}</p>`
    : v.html ? `<div class=rd-b>${wikiHtml(v.html, d.path, d.scope)}</div>`
    : t ? `<div class=rd-table><table><thead><tr>${t[0].map(c => `<th>${esc(c)}</th>`).join('')}</tr></thead><tbody>`
        + t.slice(1).map(r => `<tr>${r.map(cell).join('')}</tr>`).join('') + `</tbody></table></div>`
        + (v.more ? `<p class=meta>First ${t.length - 1} rows of ${v.more}. Open the file for all.</p>` : '')
    : v.text != null ? `<pre class=rd-pre>${esc(v.text)}</pre>`
    : v.embed === 'pdf' ? `<iframe class=rd-frame src="${url}"></iframe>` : v.embed === 'image' ? `<img class=rd-img src="${url}" alt="">`
    : `<div class=kbempty>No preview for this file type.<br><a href="${url}" target=_blank>Open it</a></div>`;
  const back = page ? docs.filter(x => x.path !== d.path && (x.links || []).some(l => resolveLink(l, x.path, x.scope) === d.path)) : [];
  const dir = d.name.includes('/') ? d.name.slice(0, d.name.lastIndexOf('/')) : '';
  return `<div class=reader data-path="${esc(d.path)}">${crumb(d.scope, page ? 'Pages' : 'Files', ...(dir ? [esc(dir)] : []))}`
    + `<div class=rd-t>${esc(pageTitle(d))}</div><div class=rd-m>${page ? '' : `<span>${fsize(d.size)}</span>`}<span title="${esc(d.edited)}">edited ${relDay(d.edited)}</span>`
    + `${page ? `<span class=rd-file>${esc(d.name)}</span>` : ''}</div>${page ? tagsHtml({tags: d.tags || []}) : ''}`
    + `<div class=rd-a>${acts.join('')}</div>${body}`
    + (back.length ? `<div class=rd-back><b>Linked from</b>${back.map(x => `<a class=kbl data-kb="${esc(x.path)}" href="#">${esc(pageTitle(x))}</a>`).join('')}</div>` : '')
    + `<div class=rd-p>${esc(d.path)}</div></div>`;
}
function kbLists() {  // pages and files of the picked space that match the search
  const inSpace = x => W.nscope === '*' || x.scope === W.nscope, words = W.nq.toLowerCase().split(/\s+/).filter(Boolean);
  const hit = d => words.every(w => d.path.toLowerCase().includes(w) || (d.text || '').includes(w) || (d.title || '').toLowerCase().includes(w) || (d.tags || []).some(t => t.includes(w)));
  const mine = docs.filter(d => inSpace(d) && hit(d));
  return {pages: mine.filter(d => d.ext === '.md').sort((a, b) => pageTitle(a).localeCompare(pageTitle(b))),
          files: mine.filter(d => d.ext !== '.md').sort((a, b) => a.name.localeCompare(b.name))};
}
function renderKB() {
  if (!$('#nlist')) return;
  if (!['pages', 'files'].includes(W.ntab)) W.ntab = 'pages';
  const {pages, files} = kbLists(), all = W.nscope === '*';
  const count = s => docs.filter(d => s === '*' || d.scope === s).length;  // spaces: all, the workspace, each repo
  $('#nspaces').innerHTML = ['*', ...scopes].map(s => `<div class="sp${s === W.nscope ? ' on' : ''}" data-space="${esc(s)}">`
    + `<span class="sic${s === '*' ? ' all' : s ? '' : ' ws'}">${s === '*' ? '∗' : esc(scopeName(s)[0].toUpperCase())}</span>`
    + `<span class=spn>${s === '*' ? 'All spaces' : esc(scopeName(s))}</span><span class=n>${count(s) || ''}</span></div>`).join('');
  $('#ntabs').querySelectorAll('button').forEach(b => {
    b.classList.toggle('on', b.dataset.v === W.ntab);
    b.querySelector('.kn').textContent = (b.dataset.v === 'pages' ? pages : files).length;
  });
  const list = W.ntab === 'pages' ? pages : files;
  if (!docs.some(x => x.path === W.sel)) W.sel = list[0]?.path || '';
  const chip = x => all ? `<span class=kscope>${esc(scopeName(x.scope))}</span>` : '';
  const page = d => `<div class="kr${d.path === W.sel ? ' on' : ''}" data-path="${esc(d.path)}"><div class=krx>`
    + `<div class=kr1><span class=krt>${esc(pageTitle(d))}</span><span class=krw>${relDay(d.edited)}</span></div>`
    + `<div class="kr2 krs">${esc(d.summary || '')}</div>`
    + ((d.tags || []).length || all ? `<div class=kr2>${chip(d)}${(d.tags || []).slice(0, 3).map(t => '#' + esc(t)).join(' ')}</div>` : '') + '</div></div>';
  const file = d => {
    const dir = d.name.includes('/') ? d.name.slice(0, d.name.lastIndexOf('/') + 1) : '';
    return `<div class="kr${d.path === W.sel ? ' on' : ''}" data-path="${esc(d.path)}"><span class="fbadge ${FTYPE[d.ext] || ''}">${esc(d.ext.slice(1, 5) || 'file')}</span>`
      + `<div class=krx><div class=kr1><span class=krt title="${esc(d.name)}">${esc(d.name.slice(dir.length))}</span></div>`
      + `<div class=kr2>${chip(d)}${dir ? esc(dir) + ' · ' : ''}${fsize(d.size)} · ${relDay(d.edited)}</div></div></div>`;
  };
  $('#nlist').innerHTML = list.map(W.ntab === 'pages' ? page : file).join('')
    || `<div class=kbempty>${W.nq ? 'Nothing matches.' : W.ntab === 'pages' ? 'No pages here yet.' : 'No files yet.<br>Drop files here or use Upload.'}</div>`;
  $('#kbadd').innerHTML = W.ntab === 'pages' ? '<i class="i i-plus"></i>New page' : '<i class="i i-up"></i>Upload files';
  $('#kbadd').title = `into ${all ? 'the workspace' : scopeName(W.nscope)}`;
  if ($('#nq') !== document.activeElement) $('#nq').value = W.nq;
  const d = docs.find(x => x.path === W.sel);
  $('#nread').innerHTML = d ? docReader(d) : '<div class="kbempty big">Pick a page or a file on the left.</div>';
  if (d) wikiAnchors($('#nread'), d.path, d.scope);
  if (d && (!docView || docView.path !== d.path)) {
    const path = d.path; docView = {path, data: null};
    fetch('/kb/doc?path=' + encodeURIComponent(path)).then(r => r.json()).then(data => { docCache.set(path, data); if (docView.path === path) { docView.data = data; renderKB(); } });
  }
  bindEditor();
}
async function upload(files) {
  const scope = W.nscope === '*' ? '' : W.nscope;  // the space picked on the left, else the workspace
  for (const f of files) {
    const b64 = await new Promise(r => { const fr = new FileReader(); fr.onload = () => r(fr.result.split(',')[1] || ''); fr.readAsDataURL(f); });
    await post('/kb/upload', {scope, name: f.name, b64}).then(handle);
  }
  W.ntab = 'files'; saveW(); renderKB();
}
async function kbPick(path, viaLink) {
  if (!path || path === W.sel) return;
  if (ed && !(await cancelEdit())) return;
  if (viaLink && W.sel) kbHist.push(W.sel); else if (!viaLink) kbHist = [];
  const d = docs.find(x => x.path === path);
  if (d) W.ntab = d.ext === '.md' ? 'pages' : 'files';
  W.sel = path; saveW(); renderKB();
  $('#nlist .kr.on')?.scrollIntoView({block: 'nearest'}); $('#nread').scrollTop = 0;
}
function kbMount() {
  $('#nspaces').addEventListener('click', e => { const s = e.target.closest('[data-space]'); if (s) { W.nscope = s.dataset.space; saveW(); renderKB(); } });
  $('#ntabs').addEventListener('click', e => { const b = e.target.closest('[data-v]'); if (b) { W.ntab = b.dataset.v; W.sel = ''; saveW(); renderKB(); } });
  $('#nlist').addEventListener('click', e => kbPick(e.target.closest('.kr')?.dataset.path));
  $('#nread').addEventListener('click', e => {
    const tag = e.target.closest('.tag'); if (tag) { W.nq = tag.dataset.tag; W.ntab = 'pages'; saveW(); renderKB(); }
    if (e.target.closest('[data-kbback]')) { e.preventDefault(); const p = kbHist.pop(); if (p) { W.sel = p; saveW(); renderKB(); } }
  });
  $('#nq').addEventListener('input', e => { W.nq = e.target.value; saveW(); renderKB(); });
  $('#kbadd').onclick = () => W.ntab === 'pages' ? newPage() : $('#kbfile').click();
  $('#kbfile').onchange = e => { upload([...e.target.files]); e.target.value = ''; };
  const kb = $('.kb');
  kb.addEventListener('dragover', e => { if ([...e.dataTransfer.types].includes('Files')) { e.preventDefault(); kb.classList.add('drop'); } });
  kb.addEventListener('dragleave', e => { if (!kb.contains(e.relatedTarget)) kb.classList.remove('drop'); });
  kb.addEventListener('drop', e => { if (!e.dataTransfer.files.length) return; e.preventDefault(); kb.classList.remove('drop'); upload([...e.dataTransfer.files]); });
}
function newPage() {
  const scope = W.nscope === '*' ? '' : W.nscope;
  ask({title: `New page in ${scopeName(scope)}`, body: 'A short topic name; it becomes the file name and [[link]] name.', text: true, placeholder: 'title', ok: 'Create'})
    .then(title => { if (title && title.trim()) post('/kb/new', {scope, title}).then(handle); });
}
// Links to pages, anywhere (pages, tasks): click opens the page in the knowledge base, hover shows a preview.
document.addEventListener('click', e => {
  const a = e.target.closest('a[data-kb]'); if (!a) return;
  e.preventDefault(); $('#kbpop').hidden = true;
  if ($('#kb').hidden) { show('kb'); kbHist = []; }
  kbPick(a.dataset.kb, true);
});
let popTimer;
document.addEventListener('mouseover', e => {
  const a = e.target.closest('a[data-kb]'); if (!a) return;
  clearTimeout(popTimer);
  popTimer = setTimeout(async () => {
    const path = a.dataset.kb, d = docs.find(x => x.path === path); if (!d) return;
    const v = docCache.get(path) || await (await fetch('/kb/doc?path=' + encodeURIComponent(path))).json(); docCache.set(path, v);
    const pop = $('#kbpop'), r = a.getBoundingClientRect();
    pop.innerHTML = `<div class=pt>${esc(pageTitle(d))}</div><div class=pm>${esc(scopeName(d.scope))} · edited ${relDay(d.edited)}</div>`
      + `<div class=pb>${v.html ? wikiHtml(v.html, path, d.scope) : esc(d.summary || '')}</div>`;
    pop.hidden = false;
    pop.style.left = Math.min(r.left, innerWidth - pop.offsetWidth - 12) + 'px';
    pop.style.top = (r.bottom + 6 + pop.offsetHeight > innerHeight ? r.top - pop.offsetHeight - 6 : r.bottom + 6) + 'px';
  }, 350);
});
document.addEventListener('mouseout', e => { if (e.target.closest('a[data-kb]')) { clearTimeout(popTimer); $('#kbpop').hidden = true; } });
document.addEventListener('keydown', e => {  // ↑/↓ walk the list of the knowledge base in view
  if (!['ArrowDown', 'ArrowUp'].includes(e.key) || $('#kb')?.hidden || e.target.closest('input,textarea,select,.term')) return;
  const rows = [...document.querySelectorAll('#nlist .kr')], i = rows.findIndex(r => r.classList.contains('on'));
  const next = rows[Math.max(0, Math.min(rows.length - 1, i + (e.key === 'ArrowDown' ? 1 : -1)))];
  if (next) { e.preventDefault(); kbPick(next.dataset.path); }
});
hooks.show.push(id => { if (id !== 'kb') return; if (!$('.kb').dataset.mounted) { $('.kb').dataset.mounted = 1; kbMount(); } loadItems(); });
// ---- shared: reader buttons, editor, new items ----
document.addEventListener('click', async e => {
  const b = e.target.closest('.reader [data-ract], .reader [data-ed]'); if (!b || b.tagName === 'SELECT') return;
  if (b.dataset.ed) return b.dataset.ed === 'save' ? saveEdit() : cancelEdit();
  const path = b.closest('.reader').dataset.path, it = items.find(i => i.path === path) || docs.find(d => d.path === path); if (!it) return;
  const a = b.dataset.ract;
  if (a === 'agent') post('/agent', it.kind ? {kind: 'task', name: itemName(it)} : {kind: 'doc', name: path}).then(handle);
  else if (a === 'remove') { if (await ask({title: `Remove "${it.name}"?`, body: 'It goes to the Trash.', ok: 'Remove', danger: true})) post('/kb/remove', {path}).then(handle); }
  else if (a === 'edit') startEdit(path);
  else if (a === 'close') closeDetail();
});
document.addEventListener('change', e => {
  const el = e.target;
  if (el.matches('.reader select[data-ract=state]')) {
    const r = el.getBoundingClientRect(); moveTask(el.closest('.reader').dataset.path, el.value, {x: r.left, y: r.bottom + 4});
  } else if (el.matches('.reader input[type=checkbox][data-line]')) {
    el.closest('li').classList.toggle('checked', el.checked);
    post('/item/check', {path: el.closest('.reader').dataset.path, line: +el.dataset.line, checked: el.checked}).then(handle);
  }
});
function newItem(kind, state) {
  const scope = W.tscope === '*' ? '' : W.tscope;  // the repo picked in the panel, else the workspace
  ask({title: `New task (${LABEL[state]}) in ${scopeName(scope)}`, text: true, placeholder: 'title', ok: 'Create'})
    .then(title => { if (title && title.trim()) post('/item/new', {kind, title, scope, state}).then(handle); });
}
async function startEdit(path) {
  if (ed && !(await cancelEdit())) return;
  const res = await post('/item/raw', {path});
  if (res.toast) return toast(res.toast);
  ed = {path, text: res.text, orig: res.text, mtime: res.mtime};
  renderAll();
}
async function cancelEdit() {
  if (ed && ed.text !== ed.orig && !(await ask({title: 'Discard your changes?', ok: 'Discard', danger: true}))) return false;
  ed = null; renderAll(); return true;
}
async function saveEdit() {
  const res = await post('/item/save', {path: ed.path, text: ed.text, mtime: ed.mtime});
  if (res.toast && res.toast.kind === 'err') return toast(res.toast);
  ed = null; handle(res);
}
document.addEventListener('keydown', e => {
  const q = [$('#tq'), $('#nq')].find(q => q && !q.closest('main').hidden);  // the search of the board in view
  if (e.key === '/' && q && !e.target.closest('input,textarea,select')) { e.preventDefault(); q.focus(); }
});
hooks.handlers.push(async res => {
  if (res.items || res.docs) await loadItems();
  if (res.open) {
    if (items.some(i => i.path === res.open)) detail = res.open; else { W.sel = res.open; W.nq = ''; W.ntab = res.open.endsWith('.md') ? 'pages' : 'files'; saveW(); }
    renderAll();
    if (res.edit) startEdit(res.open);
  }
});
hooks.refresh.push(() => loadItems());
es.addEventListener('work', () => loadItems());  // task or doc files changed on disk (the server watches the folders)
hooks.agentChange.push(() => renderAll());  // button labels
hooks.busy.push(() => !!ed);  // the page does not reload itself under the editor
hooks.viz.kanban = {label: 'Task board', render(el) {
  if (el.dataset.mounted) return;
  el.dataset.mounted = 1; el.innerHTML = TASKS_BODY; boardMount(); loadItems();
}};
// ---- side panel in repo agent tabs: that repo's open tasks or knowledge base pages, right of the terminal ----
const SIDE_ORDER = ['doing', 'todo', 'backlog', 'done'];
let side = {repos: {}, open: {}};  // /api/side: repo -> folder; tab id -> 'tasks' or 'notes' (kept in state.json)
const sideRepo = t => t.agent && !t.tag ? Object.keys(side.repos).find(n => t.cwd === side.repos[n] || t.cwd.startsWith(side.repos[n] + '/')) : undefined;
function sideMount(t, id) {
  const repo = sideRepo(t); if (!repo || t.side) return;
  t.side = {repo, id};
  t.el.classList.add('hasside');
  t.el.insertAdjacentHTML('beforeend', '<div class=sidep hidden></div><div class=srail>'
    + SIDE_VIEWS.map(v => `<button data-side=${v} title="${v === 'tasks' ? 'open tasks' : 'knowledge base pages'} of ${esc(repo)}">${v === 'tasks' ? 'Tasks' : 'Notes'}</button>`).join('') + '</div>');
  t.el.querySelector('.srail').addEventListener('click', e => {
    const b = e.target.closest('[data-side]'); if (!b) return;
    const view = side.open[id] === b.dataset.side ? '' : b.dataset.side;
    if (view) side.open[id] = view; else delete side.open[id];
    renderSide(t); t.fit.fit(); post('/side', {id: +id, view});
  });
  t.el.querySelector('.sidep').addEventListener('pointerdown', e => {  // drag the left edge; one width for all tabs
    if (!e.target.closest('.sgrip')) return;
    e.preventDefault();
    const p = e.currentTarget, w0 = p.offsetWidth, x0 = e.clientX;
    p.classList.add('drag'); p.setPointerCapture(e.pointerId);
    const move = ev => sideWidth(w0 + x0 - ev.clientX, t);
    p.addEventListener('pointermove', move);
    p.addEventListener('pointerup', () => { p.removeEventListener('pointermove', move); p.classList.remove('drag'); localStorage.setItem('sideW', side.w); }, {once: true});
  });
  renderSide(t);
}
function sideWidth(w, t) {  // 200 px up to 70% of the tab
  side.w = Math.round(Math.max(200, Math.min(w, t.el.clientWidth * 0.7)));
  document.documentElement.style.setProperty('--sidew', side.w + 'px');
  t.fit.fit();
}
function renderSide(t) {
  const {repo, id} = t.side, view = side.open[id] || '', p = t.el.querySelector('.sidep');
  t.el.querySelectorAll('.srail button').forEach(b => b.classList.toggle('on', b.dataset.side === view));
  p.hidden = !view; if (!view) return;
  if (p.dataset.view !== view) {  // the head once per view, so typing in the search keeps its focus over live updates
    p.dataset.view = view;
    p.innerHTML = `<div class=sgrip title="drag to resize"></div><div class=sh>${esc(repo)} · ${view === 'tasks' ? 'Tasks' : 'Notes'}</div>`
      + (view === 'tasks' ? `<div class=sf><input class=sq type=search placeholder="Search tasks" value="${esc(t.side.q || '')}"><select class=sst title="status">`
        + [['open', 'Open'], ...STATES.map(s => [s, LABEL[s]]), ['all', 'All']].map(([v, l]) => `<option value=${v}${v === (t.side.st || 'open') ? ' selected' : ''}>${l}</option>`).join('')
        + '</select></div>' : '') + '<div class=sl></div>';
    p.querySelector('.sf')?.addEventListener('input', () => { t.side.q = p.querySelector('.sq').value; t.side.st = p.querySelector('.sst').value; renderSide(t); });
  }
  const st = t.side.st || 'open', shown = i => st === 'all' || (st === 'open' ? i.status === 'open' : i.state === st);
  const rows = view === 'tasks'
    ? items.filter(i => i.scope === repo && i.kind === 'task' && shown(i) && matches(i, t.side.q || ''))
        .sort((a, b) => SIDE_ORDER.indexOf(a.state) - SIDE_ORDER.indexOf(b.state) || byEdited(a, b))
        .map(i => `<a href="#" data-task="${esc(i.path)}" title="${esc(i.name)}"><div class=s1><span class="kdot ${i.state}"></span>${kid(i)}${esc(i.title)}</div>`
          + `<div class=s2>${[LABEL[i.state], i.total ? `${i.done}/${i.total} done` : '', relDay(i.edited), ...i.tags.map(t => '#' + t)].filter(Boolean).map(esc).join(' · ')}</div>`
          + (i.step ? `<div class=s2>next: ${esc(i.step)}</div>` : '') + '</a>')
    : docs.filter(d => d.scope === repo && d.ext === '.md').sort((a, b) => pageTitle(a).localeCompare(pageTitle(b)))
        .map(d => `<a href="#" data-kb="${esc(d.path)}" title="${esc(d.name)}"><div class=s1>${esc(pageTitle(d))}</div>`
          + (d.summary ? `<div class=s2>${esc(d.summary)}</div>` : '')
          + `<div class=s2>${[relDay(d.edited), ...(d.tags || []).map(t => '#' + t)].map(esc).join(' · ')}</div></a>`);
  p.querySelector('.sl').innerHTML = rows.join('') || `<p class=meta>${view === 'tasks' ? 'No tasks.' : 'No pages.'}</p>`;
}
function renderSides() { for (const t of Object.values(hooks.tabsets.term || {})) if (t.side) renderSide(t); }
hooks.termAdd.push((t, m) => sideMount(t, String(m.id)));
if (+localStorage.getItem('sideW')) document.documentElement.style.setProperty('--sidew', localStorage.getItem('sideW') + 'px');
fetch('/api/side').then(r => r.json()).then(d => {  // tabs that came before the answer get their panel now
  side = d;
  for (const [id, t] of Object.entries(hooks.tabsets.term || {})) sideMount(t, id);
  loadItems();
});
document.addEventListener('click', async e => {  // a task in a side panel opens in the popup, over the terminal
  const a = e.target.closest('a[data-task]'); if (!a) return;
  e.preventDefault();
  if (ed && ed.path !== a.dataset.task && !(await cancelEdit())) return;
  detail = a.dataset.task;
  renderBoard();
});
