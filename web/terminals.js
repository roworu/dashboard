// Terminal tabs (agents and shells): xterm on /events output; keys as in web/terminals.js. Tab key: 'term:<id>'.
PATHS.shell = 'M4 17l6-6-6-6M12 19h8';
const CID = Math.random().toString(36).slice(2);  // this page's id: the page in use sets a terminal's size
const TMUX_MODES = '\x1b[?1049h\x1b[?1h\x1b=\x1b[?2004h\x1b[?1000h\x1b[?1002h\x1b[?1006h';  // see web/terminals.js
const TERM_THEMES = {  // dark and light: the page's background and text; auto follows the page
  dark: {background: '#1f1f22', foreground: '#e3e3e3', cursor: '#e3e3e3', cursorAccent: '#1f1f22', selectionBackground: '#3c3c42'},
  light: {background: '#ffffff', foreground: '#1f1f1f', cursor: '#1f1f1f', cursorAccent: '#ffffff', selectionBackground: '#d3e3fd',
          black: '#292524', red: '#b91c1c', green: '#15803d', yellow: '#a16207', blue: '#1d4ed8', magenta: '#7e22ce', cyan: '#0e7490', white: '#78716c',
          brightBlack: '#57534e', brightRed: '#dc2626', brightGreen: '#16a34a', brightYellow: '#ca8a04', brightBlue: '#2563eb',
          brightMagenta: '#9333ea', brightCyan: '#0891b2', brightWhite: '#a8a29e'},
};
const SOLAR = {black: '#073642', red: '#dc322f', green: '#859900', yellow: '#b58900', blue: '#268bd2', magenta: '#d33682', cyan: '#2aa198', white: '#eee8d5',
               brightBlack: '#002b36', brightRed: '#cb4b16', brightGreen: '#586e75', brightYellow: '#657b83', brightBlue: '#839496',
               brightMagenta: '#6c71c4', brightCyan: '#93a1a1', brightWhite: '#fdf6e3'};
TERM_THEMES['solarized-dark'] = {...SOLAR, background: '#002b36', foreground: '#839496', cursor: '#93a1a1', selectionBackground: '#073642'};
TERM_THEMES['solarized-light'] = {...SOLAR, background: '#fdf6e3', foreground: '#657b83', cursor: '#586e75', selectionBackground: '#eee8d5'};
// Terminal options, kept in SET.term: [key, label, default, choices, or [min, max, step], or 'check']
const TERM_FIELDS = [
  ['theme', 'Theme', 'auto', ['auto', ...Object.keys(TERM_THEMES)]],
  ['font', 'Font', 'JetBrainsMono NF', ['JetBrainsMono NF', 'Hack NF', 'ui-monospace', 'monospace']],
  ['size', 'Text size (px)', 13, [8, 32, 1]], ['fontWeight', 'Font weight', 'normal', ['normal', '300', '500', '600', 'bold']],
  ['lineHeight', 'Line height', 1, [1, 2, 0.05]], ['letterSpacing', 'Letter spacing', 0, [-2, 5, 0.5]],
  ['cursorStyle', 'Cursor', 'block', ['block', 'underline', 'bar']], ['cursorBlink', 'Cursor blinks', true, 'check'],
  ['scrollback', 'Scrollback lines (plain tabs; tmux keeps its own)', 10000, [0, 100000, 1000]],
  ['optMeta', 'Option key as Meta (Mac)', false, 'check'], ['contrast', 'Minimum contrast (1 = off)', 1, [1, 21, 0.5]],
];
const TERM_DEFAULTS = () => Object.fromEntries(TERM_FIELDS.map(([k, , d]) => [k, d]));
SET.term = Object.assign(TERM_DEFAULTS(), SET.term);
const termOpts = () => { const o = SET.term; return {
  theme: TERM_THEMES[o.theme === 'auto' ? (isDark() ? 'dark' : 'light') : o.theme] || TERM_THEMES.dark,
  fontFamily: `"${o.font}", "JetBrainsMono NF", ui-monospace, monospace`, fontSize: +o.size, fontWeight: o.fontWeight, lineHeight: +o.lineHeight,
  letterSpacing: +o.letterSpacing, cursorStyle: o.cursorStyle, cursorBlink: o.cursorBlink, scrollback: +o.scrollback, macOptionIsMeta: o.optMeta,
  minimumContrastRatio: +o.contrast}; };
function applyTermOpts() { for (const t of Object.values(terms)) Object.assign(t.term.options, termOpts()); activeTerm()?.fit.fit(); }
THEME.push(applyTermOpts);
SETTINGS.push({id: 'term', label: 'Terminal', icon: 'shell', order: 30, html: () => '<h3>Terminal</h3><div class=group>' + TERM_FIELDS.map(([k, l, , inp]) => {
  const v = SET.term[k];
  return setRow(l, '', inp === 'check' ? `<input type=checkbox data-set=term data-term-key=${k}${v ? ' checked' : ''}>`
    : typeof inp[0] === 'number' ? `<input type=number data-set=term data-term-key=${k} min=${inp[0]} max=${inp[1]} step=${inp[2]} value="${esc(v)}">`
    : `<select data-set=term data-term-key=${k}>${(inp.includes(v) ? inp : [v, ...inp]).map(x => opt(String(x), String(x), String(v))).join('')}</select>`);
}).join('') + '</div><div class=cact><button data-termreset>Reset to defaults</button></div>'});
SETTERS.term = el => {
  const k = el.dataset.termKey;
  SET.term[k] = el.type === 'checkbox' ? el.checked : el.type === 'number' ? (el.value === '' ? SET.term[k] : +el.value) : el.value;
  saveSet(); applyTermOpts();
};
$('#view').addEventListener('click', e => { if (e.target.closest('[data-termreset]')) { SET.term = TERM_DEFAULTS(); saveSet(); applyTermOpts(); draw(); } });
if (Object.keys(AGENTS).length && !EXT.includes('ai')) SETTINGS.push({id: 'ai', label: 'AI agent', icon: 'spark', order: 0, html: () => '<h3>AI agent</h3>' + group(setRow('Agent', 'for every AI button and new agent tabs, on all pages',
  '<select data-set=agent>' + Object.entries(AGENTS).map(([k, a]) => opt(k, a.label, AGENT?.name)).join('') + '</select>'))});
SETTERS.agent = el => post('/agent/use', {agent: el.value}).then(handle);

const newAgent = project => post('/agent', {kind: 'free', project}).then(handle), newShell = project => post('/shell', {project}).then(handle);
PROJ_BTNS.push(slug => (AGENT ? `<button data-term-new=agent title="new ${esc(AGENT.label)} tab in this project">${agentIcon()}</button>` : '')
  + `<button data-term-new=shell title="new shell tab in this project">${ic('shell')}</button>`);
PROJ_MENU.push(slug => AGENT && ['New ' + AGENT.label, () => newAgent(slug)], slug => ['New shell', () => newShell(slug)]);
$('#tabs').addEventListener('click', e => {
  const b = e.target.closest('[data-term-new]'); if (!b) return;
  const slug = b.closest('[data-proj]').dataset.proj;
  if (b.dataset.termNew === 'agent') newAgent(slug); else newShell(slug);
});

function claim(t, id) { t.fit.fit(); post('/term/resize', {id: +id, cols: t.term.cols, rows: t.term.rows, cid: CID}); }
const copy = s => navigator.clipboard?.writeText(s).catch(() => {});
const URL_RE = /https?:\/\/[^\s<>"'`]+/g;
// The URL under the mouse, read from the screen text; tmux breaks a long one over full rows, so those rows are joined.
function urlAt(term, e) {
  const r = term.element.querySelector('.xterm-screen').getBoundingClientRect();
  const col = Math.floor((e.clientX - r.left) / (r.width / term.cols)), row = Math.floor((e.clientY - r.top) / (r.height / term.rows));
  if (col < 0 || row < 0 || col >= term.cols || row >= term.rows) return '';
  const b = term.buffer.active, y = b.viewportY + row, text = n => b.getLine(n)?.translateToString(false) ?? '';
  const full = n => text(n).trimEnd().length >= term.cols;
  let y0 = y, y1 = y, line = '', at = 0;
  while (y0 > 0 && full(y0 - 1)) y0--;
  while (y1 + 1 < b.length && full(y1)) y1++;
  for (let n = y0; n <= y1; n++) { if (n === y) at = line.length + col; line += text(n); }
  for (const m of line.matchAll(URL_RE)) if (at >= m.index && at < m.index + m[0].length) return m[0].replace(/[.,;:!?'")\]}>]+$/, '');
  return '';
}
function addTerm(m) {
  const key = 'term:' + m.id, old = terms[m.id];
  if (old) { old.term.reset(); if (m.tmux) old.term.write(TMUX_MODES); old.done = false; if (view === key) show(key); return; }
  const el = document.createElement('div'); el.className = 'term'; el.hidden = true; $('#terms').append(el);
  const term = new Terminal({scrollback: 10000, cursorBlink: true, macOptionClickForcesSelection: true, allowProposedApi: true, ...termOpts(),
    linkHandler: {activate: (e, uri) => { if (IS_MAC ? e.metaKey : e.ctrlKey) open(uri, '_blank', 'noopener'); }}});  // OSC 8 links: no confirm box
  const fit = new FitAddon.FitAddon();
  const col = Object.assign(document.createElement('div'), {className: 'tcol'}), tx = Object.assign(document.createElement('div'), {className: 'tx'});
  col.append(tx); el.append(col);
  term.loadAddon(fit); term.open(tx); if (m.tmux) term.write(TMUX_MODES);
  // Cmd/Ctrl + click on a URL opens it; caught before xterm and tmux, so it never turns into a click or a selection there.
  let eat = false;
  tx.addEventListener('mousedown', e => {
    const u = !e.button && (IS_MAC ? e.metaKey : e.ctrlKey) && urlAt(term, e); if (!u) return;
    e.preventDefault(); e.stopImmediatePropagation(); eat = true; open(u, '_blank', 'noopener');
  }, true);
  tx.addEventListener('mouseup', e => { if (eat) { eat = false; e.preventDefault(); e.stopImmediatePropagation(); } }, true);
  // OSC 52: tmux copies reach the system clipboard; emoji widths as tmux counts them; GPU renderer when the browser allows it.
  term.loadAddon(new ClipboardAddon.ClipboardAddon(undefined, {readText: () => '', writeText: (_, s) => copy(s)}));
  term.loadAddon(new Unicode11Addon.Unicode11Addon()); term.unicode.activeVersion = '11';
  try { const gl = new WebglAddon.WebglAddon(); gl.onContextLoss(() => gl.dispose()); term.loadAddon(gl); } catch {}
  let selTimer;  // copy once the selection settles
  term.onSelectionChange(() => { clearTimeout(selTimer); selTimer = setTimeout(() => { if (term.hasSelection()) copy(term.getSelection()); }, 150); });
  const t = terms[m.id] = TABS[key] = {term, fit, el, done: false, st: '', bell: false, title: m.title, name: m.title, agent: m.agent || '', cwd: m.cwd, project: m.project, session: m.session, parent: m.parent,
    state() {  // what the tab does now, in words
      return this.done ? 'exited' : this.st === 'ask' ? 'asks you' : this.bell ? 'finished' : this.st === 'busy' ? 'working'
        : this.shells || this.subagents ? 'waiting on ' + [[this.subagents, 'agent'], [this.shells, 'shell']].filter(([n]) => n).map(([n, w]) => `${n} ${w}${n > 1 ? 's' : ''}`).join(', ') : 'idle';
    },
    busy() { return !this.done && (this.st === 'busy' || this.shells > 0 || this.subagents > 0); },
    needs() { return !this.done && (this.st === 'ask' ? 'asks you' : this.bell ? 'finished' : ''); },
    tip() {
      const when = s => s ? new Date(s * 1000).toLocaleString([], {month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit'}) : '';
      return [this.desc, `${AGENTS[this.agent]?.label || 'shell'} · ${this.state()}`, this.path || this.cwd,
        this.born && 'started ' + when(this.born), this.active && 'last message ' + when(this.active)].filter(Boolean).join('\n');
    },
    bar() {
      const st = this.done ? 'done' : this.needs() ? 'ask' : this.busy() ? 'busy' : '';
      return `<span class="tdot ${st}"></span>` + ic(this.agent ? AGENTS[this.agent]?.icon || 'spark' : 'shell', AGENTS[this.agent]?.color)
        + `<span class=tname><span>${esc(this.name)}</span>${this.desc ? `<small class=tdesc>${esc(this.desc)}</small>` : ''}</span>`;
    },
    retitle() {  // the menu item shows only when the server can (canRetitle)
      if (t.titling) return; t.titling = true; bar();
      post('/term/retitle', {id: +m.id}).then(handle).finally(() => { t.titling = false; bar(); });
    },
    rename: n => post('/term/rename', {id: +m.id, name: n}).then(handle),
    describe: d => post('/term/describe', {id: +m.id, desc: d}).then(handle),
    close: () => { if (t.done || confirm('Stop and close this tab?')) post('/term/close', {id: +m.id}).then(handle); },
    show() { t.bell = false; fit.fit(); claim(t, m.id); term.focus(); if (!t.done) post('/term/redraw', {id: +m.id}); }};
  let pend = '', sending = false;  // one input POST at a time, the rest goes out together next
  const flush = () => { const d = pend; pend = ''; sending = true;
    post('/term/input', {id: m.id, data: d, cid: CID}).finally(() => { sending = false; if (pend) flush(); }); };
  const send = d => { pend += d; if (!sending) flush(); };
  term.onData(send);
  term.attachCustomKeyEventHandler(e => {
    if (e.ctrlKey && e.shiftKey && !e.metaKey && (e.code === 'KeyV' || e.code === 'KeyC')) {  // paste: the browser's own; copy: the selection
      if (e.code === 'KeyC') { e.preventDefault(); if (e.type === 'keydown' && term.hasSelection()) copy(term.getSelection()); }
      return false;
    }
    if (!IS_MAC && e.altKey && !e.ctrlKey && !e.metaKey && /^Digit[1-9]$/.test(e.code)) return false;  // Alt+N: the browser's tab N
    if (/^Digit[1-9]$/.test(e.code) && (IS_MAC ? e.altKey && !e.ctrlKey && !e.metaKey : e.ctrlKey && e.altKey)) return false;  // a tab hotkey
    if (e.key !== 'Enter' || !e.shiftKey) return true;
    if (e.type === 'keydown') send('\x1b\r');  // Shift+Enter = Meta+Enter: a new line in Claude Code and most agent TUIs
    return false;
  });
  term.onResize(s => { if (!t.remote) post('/term/resize', {id: m.id, cols: s.cols, rows: s.rows, cid: CID}); });
  term.textarea.addEventListener('focus', () => claim(t, m.id));
  for (const f of TERM_ADD) f(t, m);
  if (!t.hide) tabAdded(key); else delete TABS[key];  // a hidden tab (the AI server's output) is not in the bar
}
// Search: tabs whose text (an agent's chat, a shell's output) has the words; the newest matching line under the name.
SEARCH.push({id: 'terms', label: 'Tab text', find: async w => ((await getJSON('/term/search?q=' + encodeURIComponent(w.join(' ')))).hits || []).filter(h => TABS['term:' + h.id])
  .map(h => ({icon: 'msg', label: TABS['term:' + h.id].name, sub: (h.line || 'in its text') + (h.n > 1 ? ` (+${h.n - 1})` : ''), go: () => show('term:' + h.id)}))});
on('agent', d => { if (d.name && AGENTS[d.name]) { AGENT = {name: d.name, label: AGENTS[d.name].label}; bar(); if (view === 'settings') draw(); } });
on('term', addTerm);
on('out', m => terms[m.id]?.term.write(Uint8Array.from(atob(m.b64), c => c.charCodeAt(0))));
on('status', m => {
  const t = terms[m.id], key = 'term:' + m.id; if (!t) return;
  const away = view !== key || document.hidden, done = m.st === 'idle' && !m.shells && !m.subagents, was = t.busy();
  const note = what => say({kind: what === 'asks you' ? 'warn' : 'ok', title: `${AGENTS[t.agent]?.label || 'Agent'} ${what}: ${t.name}`}, key);
  if (away && m.st === 'ask' && t.st !== 'ask') note('asks you');
  else if (was && done) { if (view !== key) t.bell = true; if (away) note('finished'); }
  if (m.st === 'busy' || m.st === 'ask') t.bell = false;
  Object.assign(t, {st: m.st, shells: m.shells || 0, subagents: m.subagents || 0, path: m.path, name: m.name || t.title, desc: m.desc || '', born: m.born || 0, active: m.active || 0, canRetitle: !!m.retitle}); bar();
});
on('size', m => { const t = terms[m.id]; if (t && (t.term.cols !== m.cols || t.term.rows !== m.rows)) { t.remote = true; t.term.resize(m.cols, m.rows); t.remote = false; } });
on('exit', m => { const t = terms[m.id]; if (t) { t.done = true; t.term.write(`\r\n\x1b[90m[exited with code ${m.code}]\x1b[0m\r\n`); bar(); } });
on('closed', m => {
  const t = terms[m.id]; if (!t) return;
  t.term.dispose(); t.el.remove(); delete terms[m.id]; tabGone('term:' + m.id);
});
addEventListener('resize', () => activeTerm()?.fit.fit());
// Back in the window (or the browser tab): the shown terminal takes the keys again, unless a field outside it has them.
// A click in it focuses it too, so the first click after coming back types, not only selects.
const refocus = () => { const t = activeTerm(), a = document.activeElement;
  if (t && !(a?.matches('input, textarea, select') && !a.classList.contains('xterm-helper-textarea'))) t.term.focus(); };
addEventListener('focus', () => { const t = activeTerm(); if (t) { claim(t, view.slice(5)); refocus(); } });
document.addEventListener('visibilitychange', () => { if (!document.hidden) refocus(); });
$('#terms').addEventListener('mousedown', e => { const t = activeTerm(); if (t && e.target.closest('.tx')) setTimeout(() => t.term.focus()); }, true);
document.fonts.addEventListener('loadingdone', () => {  // xterm measures cells once: measure again when the web font arrives
  for (const t of Object.values(terms)) { t.term.options.fontFamily = 'monospace'; t.term.options.fontFamily = termOpts().fontFamily; }
  activeTerm()?.fit.fit();
});
document.fonts.load('13px "JetBrainsMono NF"');
