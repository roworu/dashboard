// Agent sessions outside any dashboard tab (/claude/outside, every [timing] outside_every): a count in the bar; its menu moves one here.
let outs = [];
async function loadOuts() {
  try { const l = await getJSON('/claude/outside'); if (JSON.stringify(l) !== JSON.stringify(outs)) { outs = l; bar(); } } catch {}
}
loadOuts(); setInterval(loadOuts, (TIMING.outside_every ?? 5) * 1000);
BAR.push(() => outs.length ? `<button data-outs title="agent sessions not in a dashboard tab">${outs.length} outside</button>` : '');
$('#tabs').addEventListener('click', e => {
  const b = e.target.closest('[data-outs]'); if (!b) return;
  e.stopPropagation();  // the page click closes menus
  const r = b.getBoundingClientRect();
  menu.innerHTML = outs.map(s => `<div class=orow title="${esc(s.cwd)}"><span><b>${esc(s.name)}</b><small class=dim>${esc(AGENTS[s.agent]?.label || s.agent)}`
    + ` · ${esc(s.cwd)}${s.status === '?' ? '' : ' · ' + esc(s.status)} · started ${esc(s.started)}</small></span>`
    + `<button data-claude-move="${esc(s.sid)}" data-claude-agent="${esc(s.agent)}" data-claude-busy="${s.status === 'busy' ? 1 : ''}" title="stop it there and resume it in a tab here">Move</button></div>`).join('');
  Object.assign(menu.style, {left: Math.min(r.left, innerWidth - 420) + 'px', top: r.bottom + 4 + 'px'}); menu.hidden = false;
});
menu.addEventListener('click', async e => {
  const b = e.target.closest('[data-claude-move]'); if (!b) return;
  if (b.dataset.claudeBusy && !confirm('It is working. Stop it there?')) return;
  const r = await post('/claude/stop', {sid: b.dataset.claudeMove});
  if (r.ok) handle(await post('/agent', {kind: 'claude-session', name: b.dataset.claudeMove, agent: b.dataset.claudeAgent})); else handle(r);
  loadOuts();
});
// Search: Claude Code chats (~/.claude/projects) with the words; a pick shows its tab, or resumes it in a new one.
SEARCH.push({id: 'chats', label: 'Chats', find: async w => ((await getJSON('/claude/chats?q=' + encodeURIComponent(w.join(' ')))).hits || [])
  .map(h => ({icon: 'msg', label: h.first || h.name || h.sid.slice(0, 8), sub: [h.cwd.split('/').pop(), h.when, h.line].filter(Boolean).join(' · '),
    go: async () => handle(await post('/claude/chat', {sid: h.sid}))}))});
