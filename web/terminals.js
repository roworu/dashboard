
const terms = {};
hooks.tabsets.term = terms;
const SPARK = 'M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9zM19 16l.8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8z';
for (const [k, a] of Object.entries(AGENTS)) TAB_ICONS[k] = a.icon || SPARK;
TAB_ICONS.shell = 'M4 17l6-6-6-6M12 19h8';
hooks.newtab.push(() => [
  ...(AGENT ? [{label: AGENT.label + ' session', sub: 'the active agent, in the workspace root', icon: AGENTS[AGENT.name].icon || SPARK,
                color: AGENTS[AGENT.name].color, run: () => post('/agent', {kind: 'free'}).then(handle)}] : []),
  {label: 'Shell', sub: 'in the workspace root', icon: TAB_ICONS.shell, run: () => post('/shell').then(handle)}]);
hooks.show.push(id => {
  const t = terms[id];
  if (t) { t.bell = false; tabInfo(t); t.fit.fit(); t.term.focus(); if (!t.done) post('/term/redraw', {id: +id}); }
});
// Fit once the size settles: each fit resizes the PTY and tmux repaints the whole screen.
let fitTimer;
function refitTerm() { clearTimeout(fitTimer); fitTimer = setTimeout(() => { const t = terms[active]; if (t) t.fit.fit(); }, 80); }
hooks.resize.push(refitTerm);
new ResizeObserver(refitTerm).observe($('#terms'));
// The active agent: every AI button follows it (icon via --agent-i/--agent-c on .i-agent, labels via hooks.agentChange).
const glyph = d => `url("data:image/svg+xml,${encodeURIComponent(`<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'><path d='${d}'/></svg>`)}")`;
function setAgent(name) {
  const a = AGENTS[name]; if (!a) return;
  AGENT = {name, label: a.label};
  const root = document.documentElement.style;
  root.setProperty('--agent-i', glyph(a.icon || SPARK)); root.setProperty('--agent-c', a.color || 'currentColor');
  const l = $('#aglbl'); if (l) l.textContent = a.label;
  const i = $('.hform input[name=extra]'); if (i) i.placeholder = `Ask ${a.label} (workspace root)…`;
  for (const f of hooks.agentChange) f(AGENT);
}
es.addEventListener('agent', e => {  // changed here or on another page
  const n = JSON.parse(e.data).name;
  if (n && n !== AGENT?.name) { setAgent(n); loadPanel(); }
});
if (AGENT) setAgent(AGENT.name);
hooks.health.push(() => Object.entries(terms).filter(([, t]) => !t.done && (t.ask || t.bell))
  .map(([id, t]) => ({lvl: 'warn', text: (t.ask ? 'asks you: ' : 'needs you: ') + t.title, tab: id, urgent: true})));
// Terminal font and theme, kept in localStorage 'termOpts'. 'auto' follows the system light/dark setting.
const TERM_THEMES = {  // dark and light match the page (auto follows its theme): page background, its text, its neutrals
  dark: {background: '#111114', foreground: '#e4e4e7', cursor: '#e4e4e7', cursorAccent: '#111114', selectionBackground: '#3f3f46',
         black: '#27272a', red: '#f87171', green: '#4ade80', yellow: '#facc15', blue: '#60a5fa', magenta: '#c084fc', cyan: '#22d3ee', white: '#d4d4d8',
         brightBlack: '#71717a', brightRed: '#fca5a5', brightGreen: '#86efac', brightYellow: '#fde047', brightBlue: '#93c5fd',
         brightMagenta: '#d8b4fe', brightCyan: '#67e8f9', brightWhite: '#fafafa'},
  light: {background: '#fdfdfc', foreground: '#292524', cursor: '#292524', cursorAccent: '#fdfdfc', selectionBackground: '#e7e5e4',
          black: '#292524', red: '#b91c1c', green: '#15803d', yellow: '#a16207', blue: '#1d4ed8', magenta: '#7e22ce', cyan: '#0e7490', white: '#78716c',
          brightBlack: '#57534e', brightRed: '#dc2626', brightGreen: '#16a34a', brightYellow: '#ca8a04', brightBlue: '#2563eb',
          brightMagenta: '#9333ea', brightCyan: '#0891b2', brightWhite: '#a8a29e'},
};
const SOLAR = {black: '#073642', red: '#dc322f', green: '#859900', yellow: '#b58900', blue: '#268bd2', magenta: '#d33682',
               cyan: '#2aa198', white: '#eee8d5', brightBlack: '#002b36', brightRed: '#cb4b16', brightGreen: '#586e75',
               brightYellow: '#657b83', brightBlue: '#839496', brightMagenta: '#6c71c4', brightCyan: '#93a1a1', brightWhite: '#fdf6e3'};
TERM_THEMES['solarized-dark'] = {...SOLAR, background: '#002b36', foreground: '#839496', cursor: '#93a1a1', selectionBackground: '#073642'};
TERM_THEMES['solarized-light'] = {...SOLAR, background: '#fdf6e3', foreground: '#657b83', cursor: '#586e75', selectionBackground: '#eee8d5'};
const TO = Object.assign({font: 'JetBrainsMono NF', size: 13, theme: 'auto'},
                         JSON.parse(localStorage.getItem('termOpts') || '{}'));
const TO_DEFAULT = {theme: 'auto', font: 'JetBrainsMono NF', size: 13, fontWeight: 'normal', lineHeight: 1, letterSpacing: 0,
                    cursorStyle: 'block', cursorWidth: 1, cursorBlink: true, scrollbar: true, scrollback: 10000, optMeta: false, contrast: 1};
for (const [k, v] of Object.entries(TO_DEFAULT)) if (!(k in TO)) TO[k] = v;
function termOpts() {
  const theme = TERM_THEMES[TO.theme === 'auto' ? (pageDark() ? 'dark' : 'light') : TO.theme] || TERM_THEMES.dark;
  document.body.style.setProperty('--tbg', theme.background);
  document.body.classList.toggle('nosb', !TO.scrollbar);
  return {theme, fontFamily: (TO.font || 'JetBrainsMono NF') + ', "JetBrainsMono NF", ui-monospace, monospace', fontSize: TO.size || 13,
          fontWeight: TO.fontWeight, lineHeight: TO.lineHeight || 1, letterSpacing: TO.letterSpacing,
          cursorStyle: TO.cursorStyle, cursorWidth: TO.cursorWidth || 1, cursorBlink: TO.cursorBlink, scrollback: TO.scrollback,
          macOptionIsMeta: TO.optMeta, minimumContrastRatio: TO.contrast || 1};
}
function applyTermOpts() {
  const o = termOpts();
  for (const t of Object.values(terms)) Object.assign(t.term.options, o);
  const t = terms[active]; if (t) t.fit.fit();
}
hooks.theme.push(applyTermOpts);
const opt = vs => vs.map(v => '<option>' + v + '</option>').join('');
const TS_FIELDS = [  // [key, label, input]; data-k is added to the input
  ['theme', 'Theme', '<select>' + opt(Object.keys(TERM_THEMES).concat('auto')) + '</select>'],
  ['font', 'Font', '<select></select>'],  // filled by fontOptions()
  ['size', 'Font size', '<input type=number min=8 max=32>'],
  ['fontWeight', 'Font weight', '<select>' + opt(['normal', 300, 500, 600, 'bold']) + '</select>'],
  ['lineHeight', 'Line height', '<input type=number min=1 max=2 step=0.05>'],
  ['letterSpacing', 'Letter spacing', '<input type=number min=-2 max=5 step=0.5>'],
  ['cursorStyle', 'Cursor', '<select>' + opt(['block', 'underline', 'bar']) + '</select>'],
  ['cursorWidth', 'Bar cursor width (px)', '<input type=number min=1 max=10>'],
  ['cursorBlink', 'Cursor blinks', '<input type=checkbox>'],
  ['scrollbar', 'Show scrollbar', '<input type=checkbox>'],
  ['scrollback', 'Scrollback lines', '<input type=number min=0 max=100000 step=1000>'],
  ['optMeta', 'Option key as Meta', '<input type=checkbox>'],
  ['contrast', 'Minimum contrast (1 = off)', '<input type=number min=1 max=21 step=0.5>'],
];
hooks.settings.push({title: 'Terminal', about: 'Every terminal tab.', render: d => {  // every terminal tab; kept in localStorage 'termOpts'
  d.innerHTML = TS_FIELDS.map(([k, l, h]) => '<label>' + l + h.replace(/^<(\w+)/, '<$1 data-k=' + k) + '</label>').join('')
    + ('queryLocalFonts' in window ? '<p><button class=btn data-scan title="the browser asks for permission once">Find all installed fonts</button></p>' : '')
    + '<p class=meta>The font list shows monospace fonts found on the computer that runs the browser. '
    + 'tmux tabs keep their own scroll history (mouse wheel), so the scrollbar and scrollback matter only for plain tabs.</p>'
    + '<p><button class=btn data-reset>Reset to defaults</button></p>';
  d.addEventListener('input', e => {
    const el = e.target, k = el.dataset.k;
    if (!k || (el.type === 'number' && el.value === '')) return;
    TO[k] = el.type === 'checkbox' ? el.checked : el.type === 'number' ? +el.value : el.value;
    localStorage.setItem('termOpts', JSON.stringify(TO)); applyTermOpts();
  });
  d.querySelector('[data-reset]').onclick = () => {
    Object.assign(TO, TO_DEFAULT); localStorage.removeItem('termOpts'); applyTermOpts(); fillTS(d);
  };
  const scan = d.querySelector('[data-scan]');
  if (scan) scan.onclick = async () => {
    try {
      const fams = [...new Set((await queryLocalFonts()).map(f => f.family))].filter(isMono);
      localStorage.setItem('fontsFound', JSON.stringify(fams)); fillTS(d);
      scan.textContent = fams.length + ' monospace fonts found';
    } catch (e) { scan.textContent = 'not allowed: ' + e.message; }
  };
  fillTS(d);
}});
// The browser cannot list fonts without permission, so test known monospace fonts by measuring text:
// installed = draws differently from the fallback; monospace = 'i' and 'W' have the same width.
// Served from tools/vendor/fonts, so every browser has them.
const BAKED = ['JetBrainsMono NF', 'Hack NF'];
const MONO_FONTS = ['SF Mono', 'Menlo', 'Monaco', 'Courier New', 'Andale Mono', 'PT Mono', 'JetBrains Mono', 'JetBrainsMono Nerd Font',
  'Hack', 'Hack Nerd Font', 'Fira Code', 'Fira Mono', 'FiraCode Nerd Font', 'Cascadia Code', 'Cascadia Mono', 'Source Code Pro',
  'IBM Plex Mono', 'Roboto Mono', 'Ubuntu Mono', 'DejaVu Sans Mono', 'Liberation Mono', 'Noto Sans Mono', 'Inconsolata', 'Consolas',
  'Lucida Console', 'Victor Mono', 'Iosevka', 'Iosevka Term', 'Monaspace Neon', 'Monaspace Argon', 'Geist Mono', 'Berkeley Mono',
  'Comic Mono', 'Anonymous Pro', 'Space Mono', 'Droid Sans Mono', 'MesloLGS NF', 'MesloLGS Nerd Font', 'Meslo LG S', 'Input Mono',
  'Operator Mono', 'Intel One Mono', 'Commit Mono', 'Maple Mono', 'Fantasque Sans Mono', 'Hasklig', 'Overpass Mono', 'Red Hat Mono',
  'Martian Mono', '0xProto', 'Lilex', 'Monoid', 'Go Mono', 'Azeret Mono', 'Sarasa Mono SC', 'Terminus'];
const fontCtx = document.createElement('canvas').getContext('2d');
function textWidth(font, text) { fontCtx.font = '32px ' + font; return fontCtx.measureText(text).width; }
function isMono(name) { const f = `"${name}", serif`; return textWidth(f, 'iiiiiiiiii') === textWidth(f, 'WWWWWWWWWW'); }
function installed(name) {
  const t = 'mmmmmmmmmmlli10OQW@';
  return ['serif', 'sans-serif'].some(b => textWidth(`"${name}", ${b}`, t) !== textWidth(b, t));
}
let fontsSeen = null;
function fontOptions() {
  fontsSeen = fontsSeen || MONO_FONTS.filter(f => installed(f) && isMono(f));
  const found = [...new Set([...BAKED, ...fontsSeen, ...JSON.parse(localStorage.getItem('fontsFound') || '[]')])].sort((a, b) => a.localeCompare(b));
  found.unshift('ui-monospace');  // the system font (SF Mono on a Mac); browsers hide it by name
  const all = found.includes(TO.font) ? found : [TO.font, ...found];
  return all.map(f => `<option value="${esc(f)}">${f === 'ui-monospace' ? 'System monospace'
    : esc(f) + (found.includes(f) ? '' : ' (not found)')}</option>`).join('');
}
// xterm measures the cell size once; measure again when a web font arrives (a real fontFamily change forces it).
document.fonts.addEventListener('loadingdone', () => {
  for (const t of Object.values(terms)) t.term.options.fontFamily = 'monospace';
  applyTermOpts();
});
for (const f of BAKED) for (const w of [400, 700]) document.fonts.load(`${w} 13px "${f}"`);
function fillTS(d) {
  d.querySelector('[data-k=font]').innerHTML = fontOptions();
  for (const el of d.querySelectorAll('[data-k]')) el[el.type === 'checkbox' ? 'checked' : 'value'] = TO[el.dataset.k];
}
function tabLabel(t) {  // the user's name, else the command in front (shell tabs), else the tab's title
  const ag = AGENTS[t.agent];
  return t.name || (!t.tag && (!ag || (t.cmd && !ag.commands.includes(t.cmd))) && t.cmd) || t.title;
}
hooks.tabmenu.push(id => terms[id] ? [['rename', 'Rename…', () => {
  ask({title: 'Rename tab', body: 'Empty = automatic', text: true, value: tabLabel(terms[id]), ok: 'Save'})
    .then(n => { if (n !== null) post('/term/rename', {id: +id, name: n}).then(handle); });
}]] : []);
// Tab status comes from the server ('status' event, read from the tmux screen); the topic from the window title.
function tabInfo(t) {
  // A tab is a shell tab unless its agent's process is in front: label = command, line 2 = folder, no status.
  const ag = AGENTS[t.agent], shell = !ag || (!!t.cmd && !ag.commands.includes(t.cmd)), st = t.done ? 'exited' : t.ask ? 'asks you' : t.bell ? 'needs you' : t.busy ? 'working'
    : t.shells || t.subagents ? 'waiting on ' + [[t.subagents, 'agent'], [t.shells, 'shell']].filter(([n]) => n).map(([n, w]) => `${n} ${w}${n > 1 ? 's' : ''}`).join(', ') : 'idle';
  t.tab.classList.toggle('shell', shell);
  const kind = t.tag ? t.tag.split(':')[0] : shell ? 'shell' : t.agent;  // the agent's own icon and color; t.badge (set by extensions, e.g. PR) marks the tab
  if (t.tab.dataset.kind !== kind) {
    t.tab.dataset.kind = kind; t.tab.querySelector('.ticon path').setAttribute('d', TAB_ICONS[kind] || SPARK);
    t.tab.querySelector('.ticon').style.color = shell ? '' : ag.color || '';
  }
  t.tab.querySelector('.tbadge').textContent = t.badge || '';
  t.tab.classList.toggle('busy', !t.done && !shell && !t.ask && (t.busy || t.shells > 0 || t.subagents > 0));
  t.tab.classList.toggle('bell', !t.done && (t.bell || t.ask));
  t.tab.querySelector('.tl').textContent = tabLabel(t);
  t.tab.querySelector('.sub').textContent = t.done ? 'exited' : t.tag ? t.tag.replace(':', ' · ') : shell ? t.path : st;
  t.tab.title = (ag ? ag.label + ' · ' : '') + t.cwd + (t.topic ? '\n' + t.topic : '');
  updateHealth(); favicon();
}
// Browser tab icon: the dashboard's grid, with a small badge for the page's state:
// blue dot = a tab needs you, orange ring = a tab works, none = all idle.
const favLink = Object.assign(document.createElement('link'), {rel: 'icon'}); document.head.append(favLink);
function favicon() {
  const badge = document.querySelector('#tabs .tab.bell') ? '<circle cx="20" cy="20" r="9" fill="#3b82f6"/>'
    : document.querySelector('#tabs .tab.busy') ? '<path d="M20 12.5a7.5 7.5 0 1 1-7.5 7.5" fill="none" stroke="#f59e0b" stroke-width="4" stroke-linecap="round"/>'
    : '';
  const href = 'data:image/svg+xml,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" rx="7" fill="#27272a"/>'
    + '<path transform="translate(1.6 1.6) scale(1.2)" d="M3 3h7v9H3zM14 3h7v5h-7zM14 12h7v9h-7zM3 16h7v5H3z" fill="none" stroke="#e4e4e7" stroke-width="1.8" stroke-linejoin="round"/>'
    + (badge && '<circle cx="20" cy="20" r="12" fill="#18181b"/>' + badge) + '</svg>');
  if (favLink.href !== href) favLink.href = href;
}
favicon();
// This page's id: the page in use owns a terminal (its size wins, only its automatic replies are sent).
const CID = Math.random().toString(36).slice(2);
function claim(t, id) {
  t.fit.fit();  // posts a resize if the size changed; post anyway so ownership moves even at the same size
  post('/term/resize', {id: +id, cols: t.term.cols, rows: t.term.rows, cid: CID});
}
// Modes tmux sets on the outer terminal only when a client attaches (alt screen, cursor keys, keypad,
// bracketed paste, mouse); refresh-client does not resend them. A new or reset xterm needs them again,
// else a paste arrives without its markers and each newline is an Enter.
const TMUX_MODES = '\x1b[?1049h\x1b[?1h\x1b=\x1b[?2004h\x1b[?1000h\x1b[?1002h\x1b[?1006h';
function addTerm(m) {
  if (terms[m.id]) {  // reconnect: no replay, the server repaints on redraw
    const o = terms[m.id];
    o.term.reset(); if (m.tmux) o.term.write(TMUX_MODES); o.done = false; o.tab.classList.remove('done'); tabInfo(o);
    if (active === String(m.id)) show(active);
    return;
  }
  const el = document.createElement('div');
  el.className = 'term'; el.hidden = true; $('#terms').append(el);
  const tx = document.createElement('div'); tx.className = 'tx'; el.append(tx);
  const term = new Terminal({scrollback: 10000, cursorBlink: true, macOptionClickForcesSelection: true, allowProposedApi: true, ...termOpts()});
  const fit = new FitAddon.FitAddon();
  term.loadAddon(fit); term.open(tx); if (m.tmux) term.write(TMUX_MODES);
  // OSC 52: tmux copies reach the system clipboard. tmux sends an empty selection field, which the default provider drops.
  term.loadAddon(new ClipboardAddon.ClipboardAddon(undefined, {readText: () => '', writeText: (_, s) => navigator.clipboard.writeText(s)}));
  term.loadAddon(new Unicode11Addon.Unicode11Addon()); term.unicode.activeVersion = '11';  // emoji widths as tmux counts them
  try {  // GPU renderer; browsers cap WebGL contexts, so a tab that loses its context falls back to the DOM renderer
    const gl = new WebglAddon.WebglAddon(); gl.onContextLoss(() => gl.dispose()); term.loadAddon(gl);
  } catch {}
  let selTimer;  // copy once the selection settles, not on every mouse move of a drag
  term.onSelectionChange(() => { clearTimeout(selTimer); selTimer = setTimeout(() => { if (term.hasSelection()) navigator.clipboard.writeText(term.getSelection()).catch(() => {}); }, 150); });
  const t = {term, fit, el, title: m.title, done: false,
             cwd: m.cwd, topic: '', busy: false, bell: false, agent: m.agent || '', tag: m.tag || '', name: '', pend: '', sending: false};
  term.onTitleChange(s => { t.topic = s.replace(/^[\u2800-\u28ff✳✢✶✻✽·*]\s*/, ''); tabInfo(t); });
  term.onBell(() => { if (active !== String(m.id) && !t.busy && !t.shells && !t.subagents) { t.bell = true; tabInfo(t); } });  // while it works, the status change reports the finish
  // One POST at a time, in order; what comes in meanwhile goes out together in the next one. A mouse drag sends a report
  // per move: one POST each queued up behind the browser's connection limit and froze the tab until they drained.
  const flush = () => { const d = t.pend; t.pend = ''; t.sending = true;
    post('/term/input', {id: m.id, data: d, cid: CID}).finally(() => { t.sending = false; if (t.pend) flush(); }); };
  const send = d => { t.pend += d; if (!t.sending) flush(); };
  term.onData(send);
  term.attachCustomKeyEventHandler(e => {  // Shift+Enter = Meta+Enter (ESC CR): a new line in Claude Code (and most agent TUIs)
    if (e.ctrlKey && e.shiftKey && !e.metaKey && (e.code === 'KeyV' || e.code === 'KeyC')) {  // as on Linux
      // V: skip xterm, the browser's own paste event reaches xterm. C: copy the selection, not the devtools shortcut.
      if (e.code === 'KeyC') { e.preventDefault(); if (e.type === 'keydown' && term.hasSelection()) navigator.clipboard.writeText(term.getSelection()).catch(() => {}); }
      return false;
    }
    if (!IS_MAC && e.altKey && !e.ctrlKey && !e.metaKey && /^Digit[1-9]$/.test(e.code)) return false;  // Alt+N: the browser's tab N
    if (e.key !== 'Enter' || !e.shiftKey) return true;
    if (e.type === 'keydown') send('\x1b\r');
    return false;
  });
  // One PTY, many pages: the page in use sets the size (fit on focus, show, window resize); the others draw at it.
  term.onResize(s => { if (!t.remote) post('/term/resize', {id: m.id, cols: s.cols, rows: s.rows, cid: CID}); });
  term.textarea.addEventListener('focus', () => claim(t, m.id));
  const tab = document.createElement('button');
  tab.className = 'tab'; tab.dataset.id = m.id; tab.dataset.type = m.tag ? m.tag.split(':')[0] : m.agent ? 'agent' : 'shell';  // its tab bar section
  tab.innerHTML = '<span class=tic><svg class=ticon viewBox="0 0 24 24"><path/></svg><span class=spin></span><span class=dot></span></span>'
                  + '<span class=tt><span class=tl1><span class=tbadge></span><span class=tl>' + esc(m.title) + '</span></span><span class=sub></span></span>'
                  + '<span class=x title="stop and close"><i class="i i-x"></i></span>';
  tab.draggable = true;
  t.tab = tab; terms[m.id] = t;
  t.close = (anchor, tab) => t.done ? post('/term/close', {id: +m.id}) : confirmClose(anchor, tab, () => post('/term/close', {id: +m.id}));
  for (const f of hooks.termAdd) f(t, m);
  tabInfo(t); renderTabs();
  if (String(want) === String(m.id)) { want = null; show(m.id); }
}
es.addEventListener('term', e => addTerm(JSON.parse(e.data)));
es.addEventListener('size', e => {  // another page resized this terminal
  const m = JSON.parse(e.data), t = terms[m.id];
  if (!t || (t.term.cols === m.cols && t.term.rows === m.rows)) return;
  t.remote = true; t.term.resize(m.cols, m.rows); t.remote = false;
});
addEventListener('focus', () => { const t = terms[active]; if (t) claim(t, active); });
es.addEventListener('status', e => {
  const m = JSON.parse(e.data), t = terms[m.id];
  if (!t) return;
  const away = active !== String(m.id) || document.hidden, done = m.st === 'idle' && !m.shells && !m.subagents;  // idle with shells or subagents running still waits
  if (t.busy && done && active !== String(m.id)) t.bell = true;  // finished while you looked elsewhere
  if (away && m.st === 'ask' && !t.ask) notify(m.id, 'asks you');
  else if (away && t.busy && done) notify(m.id, 'finished');
  if (m.st === 'busy' || m.st === 'ask') t.bell = false;  // back at work, or the ask state shows it
  t.busy = m.st === 'busy'; t.ask = m.st === 'ask'; t.shells = m.shells || 0; t.subagents = m.subagents || 0; t.cmd = m.cmd; t.path = m.path; t.name = m.name || ''; tabInfo(t);
});
// In-page popup, one per tab; hides 5 s after the page is visible, or on click, close or tab shown. Click opens the tab.
function notify(id, what) {
  const t = terms[id];
  $('#toasts').querySelector(`[data-tab="${id}"]`)?.remove();
  const el = toast({kind: what === 'asks you' ? 'warn' : 'notice', title: `${AGENTS[t.agent]?.label || 'Agent'} ${what}: ${t.title}`, body: t.topic || t.cwd});
  el.dataset.tab = id; el.style.cursor = 'pointer'; el.title = 'Open this tab';
  el.addEventListener('click', e => { if (!e.target.closest('.x')) { el.remove(); show(String(id)); } });
  const hide = () => setTimeout(() => { el.classList.add('fade'); setTimeout(() => el.remove(), 600); }, 5000);
  if (!document.hidden) hide();
  else document.addEventListener('visibilitychange', hide, {once: true});  // count only once you can see it
}
es.addEventListener('out', e => {
  const m = JSON.parse(e.data), t = terms[m.id];
  if (t) t.term.write(Uint8Array.from(atob(m.b64), c => c.charCodeAt(0)));
});
es.addEventListener('exit', e => {
  const m = JSON.parse(e.data), t = terms[m.id];
  if (!t) return;
  t.done = true; t.tab.classList.add('done'); tabInfo(t);
  t.term.write('\r\n\x1b[90m[exited with code ' + m.code + ']\x1b[0m\r\n');
});
es.addEventListener('closed', e => {
  const id = String(JSON.parse(e.data).id), t = terms[id];
  if (!t) return;
  t.term.dispose(); t.el.remove(); t.tab.remove(); delete terms[id]; favicon();
  TS.order = TS.order.filter(i => i !== id); TS.pin = TS.pin.filter(i => i !== id); delete TS.grp[id]; saveTabs();
  if (active === id) show('dash');
});
