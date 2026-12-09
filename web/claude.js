
// Agent sessions running outside any dashboard: a count at the bottom of the tab bar; click to list them.
// Move = stop it there and resume it here in a new tab.
const outs = {open: false, list: [], key: ''};
const outsEl = document.createElement('div'); outsEl.id = 'outs'; outsEl.hidden = true; document.body.append(outsEl);
function renderOuts() {
  const n = outs.list.length;
  if (!n) outs.open = false;
  outsEl.hidden = !n; outsEl.classList.toggle('open', outs.open); document.body.classList.toggle('has-outs', !!n);
  outsEl.innerHTML = (outs.open ? '<div class=ol>' + outs.list.map(s => `<div class=orow title="${esc(s.cwd)}"><span class="odot ${esc(s.status)}"></span>`
      + `<span class=ot><span class=tl>${esc(s.name)}</span><span class=os>${esc(AGENTS[s.agent]?.label || s.agent)} · ${esc(s.cwd)}${s.status === '?' ? '' : ' · ' + esc(s.status)} · started ${esc(s.started)}</span></span>`
      + `<button class=mv data-sid="${esc(s.sid)}" data-agent="${esc(s.agent)}" data-busy="${s.status === 'busy' ? 1 : 0}" title="stop it there and resume it in a tab here">Move</button></div>`).join('') + '</div>' : '')
    + `<button class=otog title="agent sessions not in a dashboard tab">${n} outside session${n === 1 ? '' : 's'}<i class="i i-chev"></i></button>`;
}
async function loadOuts() {
  try { outs.list = await (await fetch('/claude/outside')).json(); } catch (e) { return; }
  const key = JSON.stringify(outs.list.map(s => [s.sid, s.name, s.status, s.started]));
  if (key !== outs.key) { outs.key = key; renderOuts(); }  // no repaint while nothing changed (keeps a pending Move)
}
loadOuts(); setInterval(loadOuts, 5000);
outsEl.addEventListener('click', e => {
  e.stopPropagation();  // the document click handler would close the confirm popover at once
  if (e.target.closest('.otog')) { outs.open = !outs.open; renderOuts(); return; }
  const b = e.target.closest('.mv'); if (!b) return;
  const go = async () => {
    b.disabled = true; b.textContent = 'moving…';
    const r = await post('/claude/stop', {sid: b.dataset.sid});
    if (r.ok) await handle(await post('/agent', {kind: 'claude-session', name: b.dataset.sid, agent: b.dataset.agent}));
    else handle(r);
    outs.key = ''; loadOuts();
  };
  if (b.dataset.busy === '1') confirmClose(b, b.closest('.orow'), go); else go();
});
