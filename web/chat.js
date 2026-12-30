// Chat tabs (agents run without a terminal, dash/ext/chat.py): the agent's text, tool calls and permission questions as a chat,
// from 'chat' events; the composer sends messages, Stop interrupts. Tab key: 'chat:<id>'. Items: dash/transcript.py.
const chats = {};  // chat id -> its tab
// Lucide's paths (Void's icons), for the lines of a reply
const CHAT_IC = {run: 'M4 4h16a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2zM7 9l3 3-3 3M13 15h4',
  read: 'M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8zM14 2v6h6M16 13H8M16 17H8M10 9H8',
  modify: 'M12.5 22H18a2 2 0 0 0 2-2V7l-5-5H6a2 2 0 0 0-2 2v9.5M14 2v4a2 2 0 0 0 2 2h4M13.4 15.6a1 1 0 1 0-3-3l-5 5a2 2 0 0 0-.5.9l-.8 2.9a.5.5 0 0 0 .6.6l2.9-.8a2 2 0 0 0 .9-.5z',
  search: 'M21 21l-4.3-4.3M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16z',
  web: 'M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20zM2 12h20M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z',
  plan: 'M10 6h11M10 12h11M10 18h11M3 6l1 1 2-2M3 12l1 1 2-2M3 18l1 1 2-2',
  agent: 'M12 8V4H8M4 8h16v12H4zM2 14h2M20 14h2M9 13v2M15 13v2',
  ask: 'M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20zM9.1 9a3 3 0 0 1 5.8 1c0 2-3 3-3 3M12 17h.01',
  other: 'M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.8-3.8a6 6 0 0 1-7.9 7.9l-6.9 6.9a2.1 2.1 0 0 1-3-3l6.9-6.9a6 6 0 0 1 7.9-7.9z',
  warn: 'M10.3 3.9L1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0zM12 9v4M12 17h.01',
  think: PATHS.spark, caret: 'M9 6l6 6-6 6', copy: 'M8 8h12v12H8zM4 16V4h12', send: 'M12 19V5M5 12l7-7 7 7'};
const cic = k => ic(CHAT_IC[k] || k);
const CHAT_MODES = {default: 'Ask first', acceptEdits: 'Accept edits', plan: 'Plan only'};
SETTINGS.push({id: 'chat', label: 'Agent tabs', icon: 'spark', order: 20, html: () => '<h3>Agent tabs</h3>' + group(setRow('Own git worktree', 'a new repo tab works in its own worktree and branch (agent/&lt;tab&gt;); the repo row has a button for the other choice',
  `<input type=checkbox data-set=worktree${SET.worktree ? ' checked' : ''}>`))});
SETTERS.worktree = el => { SET.worktree = el.checked; saveSet(); draw(); };
const newAgent = project => post('/agent', {kind: 'root', project}).then(handle);
PROJ_BTNS.push(slug => AGENT ? `<button data-chat-new title="new ${esc(AGENT.label)} chat in this project">${agentIcon()}</button>` : '');
PROJ_MENU.push(slug => AGENT && ['New ' + AGENT.label, () => newAgent(slug)]);
$('#tabs').addEventListener('click', e => { const b = e.target.closest('[data-chat-new]'); if (b) newAgent(b.closest('[data-proj]').dataset.proj); });
on('agent', d => { if (d.name && AGENTS[d.name]) { AGENT = {name: d.name, label: AGENTS[d.name].label}; bar(); if (view === 'settings') draw(); } });  // the agent every AI button uses changed
HANDLERS.push(r => { if (r.chat != null) { say(null); want = 'chat:' + r.chat; if (TABS[want]) show(want); } });  // the new tab shows itself: no "Started" notice

// ---- markdown: what agents write (headings, lists, tables, code, links); everything is escaped first ----
function chatInline(t) {
  return t.split(/(`[^`\n]+`)/).map((s, i) => i % 2 ? `<code>${esc(s.slice(1, -1))}</code>` : esc(s)
    .replace(/\*\*([^*\n]+)\*\*/g, '<b>$1</b>').replace(/(^|[^*\w])\*([^*\n]+)\*(?![*\w])/g, '$1<i>$2</i>')
    .replace(/\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target=_blank rel=noopener>$1</a>')
    .replace(/(^|[\s(])(https?:\/\/[^\s<)]+[^\s<).,;:!?])/g, '$1<a href="$2" target=_blank rel=noopener>$2</a>')).join('');
}
function chatMd(src) {
  const code = [], lines = String(src).replace(/```[\w+-]*\n?([\s\S]*?)(```|$)/g, (_, c) => `\n\u0000${code.push(`<div class=code-block><pre class=code><code>${esc(c.replace(/\n$/, ''))}</code></pre><button type=button data-chat-copy title=Copy>${cic('copy')}</button></div>`) - 1}\u0000\n`).split('\n');
  const out = []; let i = 0, para = [];
  const flush = () => { if (para.length) out.push(`<p>${para.map(chatInline).join('<br>')}</p>`); para = []; };
  const item = /^\s*([-*+]|\d+\.)\s+/;
  while (i < lines.length) {
    const l = lines[i], m = l.match(/^\u0000(\d+)\u0000$/);
    if (m) { flush(); out.push(code[+m[1]]); i++; }
    else if (!l.trim()) { flush(); i++; }
    else if (/^#{1,6}\s/.test(l)) { flush(); const h = l.match(/^(#+)\s+(.*)/), n = Math.min(h[1].length, 4); out.push(`<h${n}>${chatInline(h[2])}</h${n}>`); i++; }
    else if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(l)) { flush(); out.push('<hr>'); i++; }
    else if (/^>/.test(l)) { flush(); const q = []; while (i < lines.length && /^>/.test(lines[i])) q.push(lines[i++].replace(/^>\s?/, '')); out.push(`<blockquote>${chatMd(q.join('\n'))}</blockquote>`); }
    else if (item.test(l)) {
      flush(); const tag = /^\s*\d+\./.test(l) ? 'ol' : 'ul', li = [];
      while (i < lines.length && item.test(lines[i])) li.push(lines[i++].replace(item, ''));
      out.push(`<${tag}>${li.map(x => `<li>${chatInline(x.replace(/^\[([ xX])\]\s/, (_, c) => c === ' ' ? '☐ ' : '☑ '))}</li>`).join('')}</${tag}>`);
    }
    else if (l.trim().startsWith('|') && /^\s*\|?[\s:|-]+\|[\s:|-]*$/.test(lines[i + 1] || '')) {
      flush(); const cells = r => r.trim().replace(/^\||\|$/g, '').split('|').map(c => chatInline(c.trim())), head = cells(l), rows = [];
      i += 2; while (i < lines.length && lines[i].trim().startsWith('|')) rows.push(cells(lines[i++]));
      out.push(`<table><tr>${head.map(c => `<th>${c}</th>`).join('')}</tr>${rows.map(r => `<tr>${r.map(c => `<td>${c}</td>`).join('')}</tr>`).join('')}</table>`);
    }
    else { para.push(l); i++; }
  }
  flush();
  return out.join('');
}

// ---- items ----
const chatBase = p => String(p || '').split('/').pop();
const chatCut = (s, n) => s.length > n ? s.slice(0, n) + '…' : s;
const chatFirst = s => String(s || '').split('\n')[0].trim();
function chatSummary(it) {
  const i = it.input || {};
  return {Bash: () => i.description || chatFirst(i.command), Read: () => i.file_path, Write: () => i.file_path, Edit: () => i.file_path, MultiEdit: () => i.file_path, NotebookEdit: () => i.notebook_path,
    Grep: () => i.pattern + (i.path ? ' in ' + i.path : ''), Glob: () => i.pattern, WebFetch: () => i.url, WebSearch: () => i.query, Task: () => i.description, Agent: () => i.description,
    TodoWrite: () => (i.todos || []).length + ' items', AskUserQuestion: () => 'question', ExitPlanMode: () => 'plan'}[it.name]?.() ?? chatFirst(Object.values(i).find(v => typeof v === 'string'));
}
// What a call did, in words (Void's lines): its kind, its verb (done, going), what it was done to, and the things it touched (to count them)
function chatSaid(it) {
  const n = it.name, i = it.input || {}, host = u => { try { return new URL(u).host; } catch { return u; } };
  const out = (kind, verb, now, what, things) => ({kind, verb, now, what, things: things || [what]});
  if (['Edit', 'Write', 'MultiEdit', 'NotebookEdit', 'apply_patch'].includes(n) || i.diffs) {
    const f = [...new Set([i.file_path, i.notebook_path, ...(i.files ? String(i.files).split(', ') : []), ...(i.diffs || []).map(d => d.path)].filter(Boolean).map(chatBase))];
    return out('modify', 'Modified', 'Editing', f.join(', ') || n, f.length ? f : [n]);
  }
  if (n === 'Bash' || n === 'shell' || typeof i.command === 'string') return out('run', 'Ran', 'Running', chatFirst(i.command) || i.description || n);
  if (n === 'Read') return out('read', 'Read', 'Reading', chatBase(i.file_path) || 'a file');
  if (n === 'WebFetch' || n === 'web_fetch') return {...out('read', 'Read', 'Reading', host(i.url || '') || 'a page'), web: true};
  if (n === 'Grep' || n === 'Glob') return out('search', 'Searched for', 'Searching for', i.pattern || n);
  if (n === 'WebSearch' || n === 'web_search') return {...out('search', 'Searched the web for', 'Searching the web for', i.query || ''), web: true};
  if (n === 'TodoWrite') return out('plan', 'Updated', 'Updating', 'the plan');
  if (n === 'Task' || n === 'Agent') return out('agent', 'Ran an agent', 'Running an agent', i.description ? '· ' + i.description : '', [i.description || n + it.id]);
  if (n === 'AskUserQuestion') return out('ask', 'Asked', 'Asking', 'a question');
  if (n === 'ExitPlanMode') return out('plan', 'Proposed', 'Proposing', 'a plan');
  return out('other', 'Used', 'Using', n);
}
const CHAT_KINDS = ['modify', 'run', 'read', 'search', 'plan', 'agent', 'ask', 'other'], chatTimes = n => n === 2 ? 'twice' : n + ' times';
function chatClause(kind, calls, lead) {  // one kind's part of a run's line: its call's own words if they all did the same, else how many
  const things = new Set(calls.flatMap(c => c.things)), one = calls[0], n = calls.length;
  const words = things.size === 1 && kind !== 'other' || n === 1 ? `${one.verb} ${one.what}`.trim() + (n > 1 && (kind === 'run' || kind === 'search') ? ' ' + chatTimes(n) : '')
    : {modify: `modified ${things.size} files`, run: `ran ${n} commands`, read: `read ${things.size} ${one.web ? 'pages' : 'files'}`, search: `searched ${chatTimes(n)}`, plan: 'updated the plan',
      agent: `ran ${n} agents`, ask: 'asked questions', other: `used ${n} ${lead ? '' : 'other '}tools`}[kind];
  return (lead ? words.charAt(0).toUpperCase() : words.charAt(0).toLowerCase()) + words.slice(1);
}
function chatRunHead(items) {  // a run's line: the call going now, else what its calls did, most telling first
  const said = items.map(it => ({...chatSaid(it), st: it.status || 'running'})), going = said.filter(x => x.st === 'running');
  const by = {}; for (const x of said) (by[x.kind] ||= []).push(x);
  const kinds = CHAT_KINDS.filter(k => by[k]), g = going[going.length - 1];
  return {kind: g ? g.kind : kinds[0], going: !!g, words: g ? `${g.now} ${g.what}`.trim() : kinds.map((k, i) => chatClause(k, by[k], i === 0)).join(', '),
    bad: said.filter(x => x.st === 'err').length, denied: said.filter(x => x.st === 'denied').length};
}
const chatDiff = (a, b) => '<pre class=diff>' + String(a || '').split('\n').slice(0, 60).map(l => `<span class=del>- ${esc(l)}</span>`).join('\n') + '\n'
  + String(b || '').split('\n').slice(0, 60).map(l => `<span class=add>+ ${esc(l)}</span>`).join('\n') + '</pre>';
function chatToolBody(it) {  // what it was asked to do: a command, an edit
  const i = it.input || {};
  if (it.name === 'Bash' && i.command) return `<pre class=cmd>$ ${esc(i.command)}</pre>`;
  if (it.name === 'Edit') return chatDiff(i.old_string, i.new_string);
  if (it.name === 'MultiEdit') return (i.edits || []).map(e => chatDiff(e.old_string, e.new_string)).join('');
  if (it.name === 'Write') return `<pre>${esc(String(i.content || '').slice(0, 6000))}</pre>`;
  if (it.name === 'ExitPlanMode' && i.plan) return `<div class=doc>${chatMd(i.plan)}</div>`;
  if (it.name === 'Task' || it.name === 'Agent') return `<pre>${esc(i.prompt || '')}</pre>`;
  if (typeof i.command === 'string') return `<pre class=cmd>$ ${esc(i.command)}</pre>`;
  if (['Read', 'Grep', 'Glob', 'WebFetch', 'WebSearch', 'AskUserQuestion', 'TodoWrite'].includes(it.name)) return '';
  return Object.keys(i).length ? `<pre>${esc(JSON.stringify(i, null, 2).slice(0, 4000))}</pre>` : '';
}
const chatCaret = open => `<span class="caret${open ? ' open' : ''}">${cic('caret')}</span>`;
function chatRow(t, it) {  // one call of a run, opened: what it was asked, what it gave
  const s = chatSaid(it), st = it.status || 'running', open = t.open.has('row:' + it.id), body = chatToolBody(it) + (it.result ? `<pre class=out>${esc(it.result.slice(0, 6000))}</pre>` : '');
  const icon = {running: '<i class=spin></i>', ok: '✓', err: '✗', denied: '⊘', stopped: '■'}[st] || '';
  return `<div class="ci tool ${esc(st)}"><button type=button class="th${open ? ' open' : ''}" data-chat-row="${it.id}"><span class="ts ${esc(st)}">${icon}</span><span class=twords><span class=tverb>${esc(s.verb)}</span> <span class=tsum>${esc(chatCut(s.what, 200))}</span></span>`
    + (it.server ? `<span class=chip title="the MCP server of this tool">${esc(it.server)}</span>` : '') + (it.sub ? `<span class=dim>${it.sub} steps${it.sub_last ? ' · ' + esc(it.sub_last) : ''}</span>` : '')
    + (body ? chatCaret(open) : '') + `</button>${open && body ? `<div class=tbox>${body}</div>` : ''}</div>`;
}
function chatRun(t, items) {  // consecutive calls: one quiet line, the calls under it when it is opened; what waits for an answer is shown under it
  const h = chatRunHead(items), open = t.open.has('run:' + items[0].id);
  return `<div class="crun${h.going ? ' going' : ''}"><button type=button class="rhead${open ? ' open' : ''}" data-chat-run="${items[0].id}">${h.going ? '<i class=spin></i>' : cic(h.kind)}<span class=rwords>${esc(h.words)}</span>`
    + (h.bad ? `<span class=dim>· ${h.bad} failed</span>` : '') + (h.denied ? `<span class=dim>· ${h.denied} not allowed</span>` : '') + chatCaret(open) + '</button>'
    + (open ? `<div class=rbody>${items.map(it => chatRow(t, it)).join('')}</div>` : '') + '</div>';
}
function chatAsk(it) {  // what waits on the user: an orange dot and what for, over a box with the call and the answers (anchored over the input box)
  const p = it.perm, req = `data-chat-req="${esc(p.req)}"`;
  if (it.name === 'AskUserQuestion') return `<div class="perm ask" ${req}><div class=phead><i class=adot></i><span>Question</span></div><div class=pbox>` + (it.input.questions || []).map((q, n) => `<div class=q data-chat-q="${n}" data-chat-text="${esc(q.question)}" data-chat-multi="${q.multiSelect ? 1 : ''}">`
    + `<div class=qt>${esc(q.header ? q.header + ': ' : '')}${esc(q.question)}</div><div class=opts>` + (q.options || []).map(o => `<button type=button data-chat-pick="${esc(o.label)}" title="${esc(o.description || '')}">${esc(o.label)}${o.description ? `<span class=dim>${esc(o.description)}</span>` : ''}</button>`).join('') + '</div></div>').join('')
    + '<div class=pact><button type=button data-chat-deny>Skip</button><button type=button class=primary data-chat-answers>Answer</button></div></div></div>';
  return `<div class=perm ${req}><div class=phead><i class=adot></i><span>Allow <b>${esc(p.name)}</b>?</span></div><div class=pbox>${chatToolBody(it) || `<div class=psum>${esc(chatCut(chatSummary(it) || '', 300))}</div>`}`
    + `<div class=pact><button type=button data-chat-deny>Deny</button>` + (p.sug?.length ? '<button type=button data-chat-always title="allow it, and what the agent suggests so it does not ask again">Always allow</button>' : '')
    + '<button type=button class=primary data-chat-allow>Allow</button></div></div></div>';
}
const CHAT_STEP = {completed: '<svg viewBox="0 0 24 24"><circle cx=12 cy=12 r=10 fill=currentColor stroke=none /><path d="M8 12.5l3 3 5-6" stroke="var(--surface)" stroke-width=2.5 /></svg>',
  in_progress: '<svg viewBox="0 0 24 24"><circle cx=12 cy=12 r=9 /><path d="M8 12h.01M12 12h.01M16 12h.01" stroke-width=3 /></svg>', pending: '<svg viewBox="0 0 24 24"><circle cx=12 cy=12 r=9 stroke-dasharray="3 3.2" /></svg>'};
const chatPlan = it => '<div class="ci plan">' + (it.input?.todos || []).map(x => `<div class="step ${esc(x.status)}">${CHAT_STEP[x.status] || CHAT_STEP.pending}<span>${esc(x.status === 'in_progress' && x.activeForm || x.content)}</span></div>`).join('') + '</div>';
function chatItem(t, it) {
  if (it.k === 'user') return `<div class="ci user"><div class=bub>${esc(it.text)}</div></div>`;
  if (it.k === 'text') return `<div class="ci text doc">${chatMd(it.text)}${it.live ? '<span class=cur></span>' : ''}</div>`;
  if (it.k === 'thinking') { const open = t.open.has('think:' + it.id); return it.text ? `<div class="ci think"><button type=button class="rhead${open ? ' open' : ''}" data-chat-think="${it.id}">${cic('think')}<span class=rwords>${it.live ? 'Thinking…' : 'Thinking'}</span>${chatCaret(open)}</button>${open ? `<div class=tbox><div class=tthink>${esc(it.text)}</div></div>` : ''}</div>` : ''; }
  if (it.k === 'note') return `<div class="ci note ${esc(it.level)}">${it.level === 'err' || it.level === 'warn' ? cic('warn') : ''}<span>${esc(it.text)}</span></div>`;
  return '';
}
// ---- the New line: what the agent said while you were away is under a line of its own (Void's, in Claude's orange) ----
const chatN = id => +String(id).replace(/\D/g, '') || 0;
const SEEN = JSON.parse(localStorage.getItem('liteSeen') || '{}');  // chat id -> the number of the last item seen: kept, so a reload does not lose what came meanwhile
const chatLast = t => Math.max(0, ...Object.values(t.items).map(it => chatN(it.id)));
function chatSee(t) {  // in view: all of it is seen
  const n = chatLast(t);
  if (n && n !== t.seen) { t.seen = n; SEEN[t.id] = n; localStorage.setItem('liteSeen', JSON.stringify(SEEN)); }
}
function chatArrive(t) {  // the chat comes into view (shown, or the page is back): the first of what came since it was left gets the line
  if (t.seen === undefined) t.seen = SEEN[t.id] ?? chatLast(t);  // a chat not seen before here: all of it counts as seen
  const first = Object.values(t.items).find(it => chatN(it.id) > t.seen && it.k !== 'user' && (it.k !== 'thinking' || it.text));
  if (!!first !== !!t.newFrom || first && chatN(first.id) !== t.newFrom) { t.newFrom = first ? chatN(first.id) : 0; t.ov++; chatRender(t); }
  chatSee(t);
}
document.addEventListener('visibilitychange', () => { const t = chats[view.startsWith('chat:') ? view.slice(5) : '']; if (t && !document.hidden) chatArrive(t); });
// The tab's items as nodes, in order, each drawn again only when it changed (or what is opened did): runs of calls are one node
function chatRender(t) {
  const box = t.el.querySelector('.cin'), order = Object.values(t.items).filter(it => it.k !== 'thinking' || it.text), plan = order.filter(it => it.k === 'tool' && it.name === 'TodoWrite').pop(), segs = [];
  for (const it of order) {
    const last = segs[segs.length - 1];
    if (it.k === 'tool' && it !== plan) { if (last?.run) last.run.push(it); else segs.push({key: 'run:' + it.id, run: [it]}); } else segs.push({key: String(it.id), it});
  }
  if (t.newFrom) {  // the line goes above the first part with something that came while away
    const at = segs.findIndex(x => (x.run ? x.run : [x.it]).some(it => chatN(it.id) >= t.newFrom));
    if (at > 0) segs.splice(at, 0, {key: 'new', line: true});
  }
  const keep = new Set(segs.map(x => x.key));
  for (const k of Object.keys(t.nodes)) if (!keep.has(k)) { t.nodes[k].remove(); delete t.nodes[k]; }
  segs.forEach((x, i) => {
    const sig = x.line ? 'new' : (x.run ? x.run.map(r => r._v).join() : x.it._v + (x.it === plan ? 'p' : '')) + ':' + t.ov;
    let n = t.nodes[x.key];
    if (!n) { n = t.nodes[x.key] = document.createElement('div'); n.className = 'cn'; }
    if (n._sig !== sig) { n._sig = sig; n.innerHTML = x.line ? '<div class=newline><span>New</span></div>' : x.run ? chatRun(t, x.run) : x.it === plan ? chatPlan(x.it) : chatItem(t, x.it); }
    if (box.children[i] !== n) box.insertBefore(n, box.children[i] || null);
  });
  const ask = order.filter(it => it.k === 'tool' && it.perm?.state === 'pending').map(chatAsk).join(''), slot = t.el.querySelector('.cask');  // what waits on you: centered over the box, not in the reply
  if (slot._html !== ask) { slot.innerHTML = slot._html = ask; slot.hidden = !ask; }
}

// ---- the tab ----
const MODELS = {};  // agent -> {list: the models its account offers, at, wait}: asked of the server (it keeps them a while), once per agent
function chatModels(t, again) {  // again: ask the server once more (it has them: an ACP agent says the efforts of a model as a chat runs on it)
  const c = MODELS[t.agent];
  if (c && !again && (c.wait || Date.now() - c.at < (c.list.length ? 600e3 : 60e3))) return;
  MODELS[t.agent] = {list: c?.list || [], at: Date.now(), wait: true};
  post('/chat/models', {id: t.id}).then(r => {
    MODELS[t.agent] = {list: r.models || [], at: Date.now(), error: r.error || ''};
    for (const x of Object.values(chats)) if (x.agent === t.agent) chatFoot(x);
  });
}
function chatPick(t) {  // the model and how hard it thinks: what the agent lists, the picked one (else the agent's own) selected
  const m = t.m, cat = MODELS[t.agent]?.list || [], pick = m.pick || {};
  if (!cat.length) return m.model ? `<span class=chip title="${esc(MODELS[t.agent]?.error || 'the model')}">${esc(m.model)}</span>` : '';
  const cur = pick.model || cat.find(x => x.default)?.id || '', at = cat.find(x => x.id === cur);
  const list = at ? cat : [...cat, {id: cur, label: cur || m.model || 'model'}], efforts = at?.efforts || [];
  const eff = pick.effort || at?.effort || '';
  return `<select data-chat-model title="${esc(`the model${m.model ? ' (running ' + m.model + ')' : ''}${at?.note ? ': ' + at.note : ''}`)}">${list.map(x => opt(x.id, x.label, cur)).join('')}</select>`
    + (efforts.length ? `<select data-chat-effort title="how hard it thinks">${(at.effort ? [] : [['', 'default effort']]).concat(efforts.map(x => [x, x])).map(([v, l]) => opt(v, l, eff)).join('')}</select>` : '');
}
const CLAWD = '<svg viewBox="0 0 16 12" width=26 height=20 aria-hidden=true><g class=cw-b><rect x=2 y=1 width=12 height=7 fill=#d97757 /><rect x=0 y=4 width=2 height=2 fill=#d97757 /><rect x=14 y=4 width=2 height=2 fill=#d97757 /><rect class=cw-e x=4 y=3 width=1.5 height=2 fill=#2b1d17 /><rect class=cw-e x=10.5 y=3 width=1.5 height=2 fill=#2b1d17 /></g><g fill=#d97757><rect class=cw-l x=3 y=8 width=1.5 height=3 /><rect class=cw-r x=5.5 y=8 width=1.5 height=3 /><rect class=cw-l x=9 y=8 width=1.5 height=3 /><rect class=cw-r x=11.5 y=8 width=1.5 height=3 /></g></svg>';  // the Claude mascot, shown by the status while a Claude chat is open
function chatBg(t) {  // a chip while the agent has tasks running in the background: click it for the list
  const bg = t.m.bg || [];
  if (!bg.length) { t.bgOpen = false; return ''; }
  return `<button type=button class="cbgb${t.bgOpen ? ' on' : ''}" data-chat-bg title="tasks the agent runs in the background"><i class=spin></i>${bg.length} running</button>`
    + (t.bgOpen ? `<div class=cbg>${bg.map(x => `<div class=cbgr><span class=cbgt>${esc(x.text || x.id)}</span><span class=dim>${esc(x.kind.replace(/^local_/, ''))}</span>${x.cmd ? `<code class=cbgc>${esc(x.cmd)}</code>` : ''}</div>`).join('')}</div>` : '');
}
function chatFoot(t) {  // under the box, as Void has them: how it stands, then the model, the effort and what it asks first, as quiet words
  const m = t.m, modes = (m.modes || []).length ? m.modes.concat(m.mode && !m.modes.includes(m.mode) ? [m.mode] : []) : [];  // an agent without modes has no menu
  if (m.st === 'busy') t.mv ??= Math.floor(Math.random() * 6); else t.mv = null;  // one random mascot move for each busy spell
  const html = `<span class="cst ${{ask: 'ask', busy: 'warn'}[m.st] || (m.alive ? 'ok' : 'dim')}${t.agent === 'claude' ? ' mas' : ''}${t.mv != null ? ' v' + t.mv : ''}">${t.agent === 'claude' ? CLAWD : ''}${esc(t.state())}</span>${chatBg(t)}<span class=cpills>` + chatPick(t)
    + (modes.length ? `<select data-chat-mode title="what the agent asks you before it runs a tool">${modes.map(x => opt(x, CHAT_MODES[x] || x.charAt(0).toUpperCase() + x.slice(1), m.mode)).join('')}</select>` : '') + '</span>';
  const foot = t.el.querySelector('.cfoot');
  if (t.html !== html) foot.innerHTML = t.html = html;  // only when it changed: a menu the user has open stays
  t.el.querySelector('[data-chat-stop]').hidden = m.st === 'idle';
  chatButtons(t);
  t.el.querySelector('.cq').innerHTML = (m.queue || []).map((q, n) => `<div class=qm title="waits for the turn to end"><span class=qb>${esc(q.slice(0, 400))}</span><button type=button data-chat-unq="${n}" title="take it back">${ic('x')}</button></div>`).join('');
}
function chatButtons(t) {  // one round button: Send; while it works, Stop (and Send once something is typed: it waits)
  t.el.querySelector('.csend').hidden = t.m.st !== 'idle' && !t.el.querySelector('textarea').value.trim();
}
function addChat(m) {
  const key = 'chat:' + m.id, el = document.createElement('div');
  el.className = 'chat'; el.hidden = true; el.dataset.chatId = m.id; $('#terms').append(el);
  el.innerHTML = `<div class=tcol><div class=cmsgs><p class="dim cempty">Nothing yet. A message goes to ${esc(AGENTS[m.agent]?.label || 'the agent')} in ${esc(m.cwd)}.</p><div class=cin></div></div><div class=cq></div><div class=cask></div>`
    + '<form class=cform><div class=cbox><textarea rows=1 placeholder="Message the agent" spellcheck=true></textarea><span class=cbtns>'
    + `<button type=button class=cstop data-chat-stop title="interrupt the agent; messages that wait go out after it"><i class=sq></i></button><button type=submit class="csend" title="Send (Enter; Shift+Enter: new line)">${cic('send')}</button></span></div><div class=cfoot></div></form></div>`;
  const t = chats[m.id] = TABS[key] = {el, id: m.id, m, st: '', bell: false, items: {}, nodes: {}, open: new Set(), ov: 0, title: m.title, name: m.title, agent: m.agent, cwd: m.cwd, project: m.project, session: m.session, parent: m.parent,
    state() { return this.m.st === 'ask' ? 'asks you' : this.bell ? 'finished' : this.m.st === 'busy' ? 'working' : 'idle'; },
    busy() { return this.m.st === 'busy'; },
    needs() { return this.m.st === 'ask' ? 'asks you' : this.bell ? 'finished' : ''; },
    tip() {
      const when = s => s ? new Date(s * 1000).toLocaleString([], {month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit'}) : '';
      return [['', this.desc], ['Status', `${AGENTS[this.agent]?.label || 'agent'} chat · ${this.state()}`], ['Folder', this.cwd], ['Model', [this.m.model, this.m.pick?.effort].filter(Boolean).join(' · ')], ['Context', this.m.ctx ? `${this.m.ctx.percent}% (${chatTok(this.m.ctx.used)} of ${chatTok(this.m.ctx.size)})` : ''],
        ['Started', when(this.m.born)], ['Last message', when(this.m.active)]].filter(([, v]) => v);
    },
    bar() {
      const st = this.needs() ? 'ask' : this.busy() ? 'busy' : '';
      return `<span class="tdot ${st}">${ic(AGENTS[this.agent]?.icon || 'spark', AGENTS[this.agent]?.color)}</span><span class=tname><span>${esc(this.name)}</span></span>`;
    },
    rename: n => post('/chat/rename', {id: m.id, name: n}).then(handle),
    describe: d => post('/chat/describe', {id: m.id, desc: d}).then(handle),
    close: () => { if (!Object.keys(t.items).length || confirm('Close this chat? Its conversation is not kept.')) post('/chat/close', {id: m.id}).then(handle); },
    show() { t.bell = false; chatArrive(t); chatScroll(t, true); t.el.querySelector('textarea').focus(); chatModels(t); }};
  for (const f of CHAT_ADD) f(t, m);  // what extensions add to a chat tab: the PR bar (github.js), the side panel's data (work.js)
  tabAdded(key);
  return t;
}
let chatV = 0;
const chatScroll = (t, force) => { const s = t.el.querySelector('.cmsgs'); if (force || t.stick) s.scrollTop = s.scrollHeight; };
on('chat', m => {
  const t = chats[m.id] || addChat(m), first = t.m === m, prev = t.m.st, box = t.el.querySelector('.cmsgs');
  t.stick = first || box.scrollHeight - box.scrollTop - box.clientHeight < 80;
  if (m.all && !first) { t.items = {}; t.nodes = {}; t.el.querySelector('.cin').innerHTML = ''; }
  const key = 'chat:' + m.id, away = view !== key || document.hidden, was = prev === 'busy';
  Object.assign(t, {m, st: m.st, name: m.name || t.title, desc: m.desc || '', cwd: m.cwd, session: m.session, parent: m.parent});
  if (m.items.length) box.querySelector('.cempty')?.remove();
  for (const it of m.items) { it._v = ++chatV; t.items[it.id] = it; }  // _v: which version of the item a node shows
  if (t.seen === undefined && m.all) t.seen = SEEN[t.id] ?? undefined;  // what the page last saw of it, from before it was loaded
  chatRender(t);
  if (view === key && !document.hidden) chatSee(t);  // in view: seen as it comes (and the New line stays where it was drawn)
  chatFoot(t); chatScroll(t);
  const csig = m.ctx ? m.ctx.used + '/' + m.ctx.size : '';
  if (csig !== t.csig) { t.csig = csig; if (view === key) { sideBtns(t, sideKey(view)); if (side.open[sideKey(view)] === 'context') sideRender(); } }  // its ring, and its panel
  if (!m.all) {
    const note = what => say({kind: what === 'asks you' ? 'warn' : 'ok', title: `${AGENTS[t.agent]?.label || 'Agent'} ${what}: ${t.name}`}, key);
    if (away && m.st === 'ask' && prev !== 'ask') note('asks you');
    else if (was && m.st === 'idle') { if (view !== key) t.bell = true; if (away) note('finished'); chatModels(t, true); }
  }
  if (m.st === 'busy' || m.st === 'ask') t.bell = false;
  bar();
});
on('chat_closed', m => { delete SEEN[m.id]; localStorage.setItem('liteSeen', JSON.stringify(SEEN)); const t = chats[m.id]; if (!t) return; t.el.remove(); delete chats[m.id]; tabGone('chat:' + m.id); });

// ---- the context of a chat: how full its window is, and what fills it (the side panel's third view, work.js) ----
const chatTok = n => n >= 1e6 ? (n / 1e6).toFixed(1).replace(/\.0$/, '') + 'M' : n >= 1e3 ? (n / 1e3).toFixed(n >= 1e5 ? 0 : 1).replace(/\.0$/, '') + 'k' : String(n);
const chatCtxColor = p => p >= 90 ? 'var(--bad)' : p >= 75 ? 'var(--warn)' : '';
function chatCtxIcon(t) {  // a ring, filled as far as the window is
  const c = t.m.ctx, C = 2 * Math.PI * 8;
  return `<svg class=ic viewBox="0 0 24 24"${c && chatCtxColor(c.percent) ? ` style="color:${chatCtxColor(c.percent)}"` : ''}><circle cx=12 cy=12 r=8 opacity=.35 />${c ? `<circle cx=12 cy=12 r=8 stroke-dasharray="${(C * Math.min(c.percent, 100) / 100).toFixed(1)} ${C.toFixed(1)}" transform="rotate(-90 12 12)" />` : ''}</svg>`;
}
const chatCtxTitle = t => t.m.ctx ? `context: ${t.m.ctx.percent}% used (${chatTok(t.m.ctx.used)} of ${chatTok(t.m.ctx.size)} tokens)` : 'context: how full the agent\'s window is';
const CTX_COLORS = ['#4285f4', '#34a853', '#f9ab00', '#a142f4', '#12b5cb', '#e8710a', '#d93025', '#7a8b99'];
function chatCtxPanel(t) {
  const c = t.ctx, m = t.m.ctx, label = AGENTS[t.agent]?.label || 'The agent';
  if (!m && !c) return `<p class=dim>${esc(label)} has not said yet how full its context is. It does once it has answered.</p>`;
  const x = c || {...m, categories: [], files: []}, used = (x.categories || []).filter(k => k.kind === 'used' || !k.kind);
  const seg = (n, cls, color) => n > 0 ? `<i class="${cls}" style="width:${(100 * n / x.size).toFixed(2)}%${color ? ';background:' + color : ''}"></i>` : '';
  const bar = used.length ? used.map((k, i) => seg(k.tokens, '', CTX_COLORS[i % CTX_COLORS.length])).join('') + seg((x.categories.find(k => k.kind === 'buffer') || {}).tokens, 'buf') : seg(x.used, '', 'var(--accent)');
  const row = (k, i) => `<div class="cxr ${esc(k.kind || 'used')}"><span class=cxd${k.kind === 'used' || !k.kind ? ` style="background:${CTX_COLORS[i % CTX_COLORS.length]}"` : ''}></span><span class=cxn>${esc(k.name)}${k.kind === 'deferred' ? ' <span class=dim>(loaded when used)</span>' : ''}</span><span class=cxt>${chatTok(k.tokens)}</span></div>`;
  let u = -1;
  return `<div class=cxhead><b style="${chatCtxColor(x.percent) ? 'color:' + chatCtxColor(x.percent) : ''}">${x.percent}%</b><span class=dim>${chatTok(x.used)} of ${chatTok(x.size)} tokens</span></div><div class=cxbar>${bar}</div>`
    + (x.categories?.length ? `<div class=cxl>${x.categories.map(k => row(k, k.kind === 'used' || !k.kind ? ++u : 0)).join('')}</div>` : `<p class=dim>${esc(label)} says only how much of its window is used.</p>`)
    + (x.files?.length ? `<h4>What the agent starts with</h4><div class=cxf>${x.files.map(f => { const n = f.path.split('/'), name = n.pop(); return `<details class=cxo data-ctxf="${esc(f.path)}"${t.open.has('ctx:' + f.path) ? ' open' : ''}><summary class=cxr title="${esc(f.path)}"><span class=cxn><b>${esc(name)}</b> <span class=dim>${esc(n.slice(-2).join('/'))}</span></span><span class=chip>${esc(f.type || '')}</span><span class=cxt>${f.tokens != null ? (f.approx ? '~' : '') + chatTok(f.tokens) : ''}</span></summary><pre>${esc(f.text || 'Empty, or it cannot be read.')}</pre></details>`; }).join('')}</div>` : '');
}
document.addEventListener('toggle', e => {  // a context file unfolds or folds: kept, as the panel is drawn again when the window changes
  const d = e.target, t = chats[view.startsWith('chat:') ? view.slice(5) : ''];
  if (t && d.dataset?.ctxf !== undefined) d.open ? t.open.add('ctx:' + d.dataset.ctxf) : t.open.delete('ctx:' + d.dataset.ctxf);
}, true);
function chatCtxLoad(t) {  // the whole picture, asked of the agent (once its window changed): the panel draws it when it comes
  const sig = t.m.ctx ? t.m.ctx.used + '/' + t.m.ctx.size : '';
  if (t.ctxFor === sig && t.ctx !== undefined || t.ctxBusy) return;
  t.ctxBusy = true;
  post('/chat/context', {id: t.id, fresh: true}).then(r => {
    t.ctxBusy = false; t.ctx = r.context || null; t.ctxFor = r.context ? r.context.used + '/' + r.context.size : sig;
    if (view === 'chat:' + t.id && side.open[sideKey(view)] === 'context') sideRender();
  });
}

// ---- what the user does ----
const chatOf = e => { const el = e.target.closest('.chat'); return el && chats[el.dataset.chatId]; };
function chatSend(t) {
  const ta = t.el.querySelector('textarea'), text = ta.value.trim(); if (!text) return;
  ta.value = ''; ta.style.height = ''; t.stick = true; chatButtons(t);
  post('/chat/send', {id: t.id, text}).then(handle);
}
$('#terms').addEventListener('submit', e => { const t = chatOf(e); if (t) { e.preventDefault(); chatSend(t); } });
$('#terms').addEventListener('keydown', e => {
  const t = e.target.matches('.chat textarea') && chatOf(e);
  if (t && e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); chatSend(t); }
});
$('#terms').addEventListener('input', e => { if (e.target.matches('.chat textarea')) { e.target.style.height = 'auto'; e.target.style.height = Math.min(e.target.scrollHeight, 240) + 'px'; chatButtons(chatOf(e)); } });
$('#terms').addEventListener('change', e => {
  const t = chatOf(e), d = e.target.dataset;
  if (!t) return;
  if ('chatMode' in d) post('/chat/mode', {id: t.id, mode: e.target.value}).then(handle);
  else if ('chatModel' in d || 'chatEffort' in d) {  // the model and the effort go together: a new model keeps the effort only if it takes it
    const head = t.el.querySelector('.cfoot'), model = head.querySelector('[data-chat-model]').value, effort = head.querySelector('[data-chat-effort]')?.value || '';
    const kept = (MODELS[t.agent]?.list.find(x => x.id === model)?.efforts || []).includes(effort) ? effort : '';
    post('/chat/model', {id: t.id, model, effort: 'chatModel' in d ? kept : effort}).then(handle);
  }
});
$('#terms').addEventListener('click', e => {
  const t = chatOf(e), b = t && e.target.closest('button'); if (!b) return;
  const d = b.dataset, perm = b.closest('[data-chat-req]'), req = perm?.dataset.chatReq;
  if ('chatStop' in d) post('/chat/stop', {id: t.id});
  else if ('chatBg' in d) { t.bgOpen = !t.bgOpen; chatFoot(t); }
  else if (d.chatRun !== undefined || d.chatRow !== undefined || d.chatThink !== undefined) {  // a line of a reply opens and shuts
    const k = d.chatRun !== undefined ? 'run:' + d.chatRun : d.chatRow !== undefined ? 'row:' + d.chatRow : 'think:' + d.chatThink;
    t.open.has(k) ? t.open.delete(k) : t.open.add(k); t.ov++; chatRender(t);
  } else if ('chatCopy' in d) navigator.clipboard?.writeText(b.parentElement.querySelector('pre').textContent);
  else if (d.chatUnq !== undefined) post('/chat/unqueue', {id: t.id, index: +d.chatUnq});
  else if ('chatAllow' in d || 'chatAlways' in d) post('/chat/answer', {id: t.id, req, allow: true, always: 'chatAlways' in d}).then(handle);
  else if ('chatDeny' in d) post('/chat/answer', {id: t.id, req, allow: false}).then(handle);
  else if (d.chatPick !== undefined) {  // an option of a question: one per question, or several where it allows
    const q = b.closest('[data-chat-q]'); if (!q.dataset.chatMulti) q.querySelectorAll('[data-chat-pick]').forEach(x => x.classList.remove('on'));
    b.classList.toggle('on', !q.dataset.chatMulti || !b.classList.contains('on'));
  } else if ('chatAnswers' in d) {
    const answers = {}; for (const q of perm.querySelectorAll('[data-chat-q]')) answers[q.dataset.chatText] = [...q.querySelectorAll('.on')].map(x => x.dataset.chatPick).join(', ');
    if (Object.values(answers).some(v => !v)) return say({kind: 'warn', title: 'Pick an answer for every question'});
    post('/chat/answer', {id: t.id, req, allow: true, answers}).then(handle);
  }
});
