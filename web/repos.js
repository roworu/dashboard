
// Repos panel: {repos: [row], agent, code, fetch: {on, every, ago}} (dash/ext/repos.py repos_data). A row has the state
// level, branch, changes, state against the remote and the last commit; name, changes, remote and commit open popups.
const FILES_SHOWN = 30;  // files listed per group in a popup
const rpop = (key, summary, body, cls = '') =>  // a click-to-open box under its summary; key keeps it open over redraws
  `<details class="${('rpop ' + cls).trim()}" data-k="${attr(key)}"><summary>${summary}</summary><div class=rpb>${body}</div></details>`;
const rsec = (title, lines) => `<h5>${esc(title)} (${lines.length})</h5><pre>`
  + esc(lines.slice(0, FILES_SHOWN).join('\n') + (lines.length > FILES_SHOWN ? `\n… and ${lines.length - FILES_SHOWN} more` : '')) + '</pre>';
const rbadge = (lvl, text) => `<span class="badge ${lvl}">${text}</span>`;
function repoRow(r, d) {
  const n = r.name, c = r.commit, b = r.branch;
  const name = rpop(n + ':branch', `<b class=rn>${esc(n)}</b>`, `<h5>Branch</h5><pre>${esc(r.head)}\nHEAD ${esc(r.oid)}\nupstream ${esc(r.upstream || 'none')}</pre>`
    + `<h5>Folder</h5><pre>${esc(r.path)}</pre>`, 'rname');
  const opt = x => `<option${x === b.cur ? ' selected' : ''}>${esc(x)}</option>`;
  const sel = `<select class=branch data-repo="${attr(n)}" title="switch branch">${b.cur ? '' : '<option selected disabled>(detached)</option>'}`
    + `<optgroup label=local>${b.local.map(opt).join('')}</optgroup>`
    + (b.remote.length ? `<optgroup label="remote only">${b.remote.map(opt).join('')}</optgroup>` : '') + '</select>';
  const chg = [];
  if (r.conflicts.length) chg.push(rbadge('bad', `⚠ ${r.conflicts.length} conflict${r.conflicts.length > 1 ? 's' : ''}`));
  if (r.staged.length) chg.push(rbadge('warn', `+ ${r.staged.length} staged`));
  if (r.unstaged.length) chg.push(rbadge('warn', `● ${r.unstaged.length} modified`));
  if (r.untracked.length) chg.push(rbadge('warn', `? ${r.untracked.length} untracked`));
  if (r.stash) chg.push(rbadge('dim', `≡ ${r.stash} stashed`));
  const files = [['Conflicts', 'conflicts'], ['Staged', 'staged'], ['Modified', 'unstaged'], ['Untracked', 'untracked']]
    .filter(([, k]) => r[k].length).map(([t, k]) => rsec(t, r[k])).join('') + (r.stash ? rsec('Stashes', r.stashes) : '');
  const changes = chg.length ? rpop(n + ':changes', chg.join(''), files) : '';
  const rem = []; let rb = `<h5>Upstream</h5><pre>${esc(r.upstream || 'none: this branch tracks nothing')}</pre>`;
  if (r.behind) { rem.push(rbadge('bad', `↓ ${r.behind} behind`)); rb += rsec('Incoming', r.incoming); }
  if (r.ahead) { rem.push(rbadge('warn', `↑ ${r.ahead} ahead`)); rb += rsec('Outgoing', r.outgoing); }
  if (!r.tracking) rem.push(rbadge('dim', r.upstream ? 'upstream gone' : 'no upstream'));
  if (r.fetch && !r.fetch.ok) { rem.push(rbadge('bad', 'fetch failed')); rb += `<h5>Fetch error</h5><pre>${esc(r.fetch.error)}</pre>`; }
  if (!rem.length) rem.push(rbadge('ok', '✓ up to date'));
  rb += `<p class=meta>last fetch: ${r.fetch ? esc(r.fetch.ago) : 'not yet'}</p>`;
  const commit = rpop(n + ':commit', `<code>${esc(c.h)}</code> ${esc(c.subj)} <span class=rw>· ${esc(c.who)} · ${esc(c.when)}</span>`,
    `<pre>commit ${esc(c.full)}\nAuthor: ${esc(c.who)} &lt;${esc(c.mail)}&gt;\nDate:   ${esc(c.date)} (${esc(c.when)})\n\n${esc(c.subj)}`
    + (c.body ? '\n\n' + esc(c.body) : '') + '</pre>', 'meta rc');
  const acts = (r.behind ? actForm('/pull', "<i class='i i-down'></i>Pull", {repo: n}, true) : '')
    + (d.agent ? actForm('/agent', "<i class='i i-agent'></i>", {kind: 'repo', name: n}) : '')
    + (d.code ? actForm('/code', "<i class='i i-code'></i>", {kind: 'repo', name: n}) : '');
  return `<tr class=r-${r.lvl}><td><div class=rh><span class="rdot ${r.lvl}"></span>${name}${sel}`
    + `<span class=rb>${changes}${rpop(n + ':remote', rem.join(''), rb)}</span></div>${commit}</td><td class=acts>${acts}</td></tr>`;
}
hooks.viz.repos = {label: 'Repos', render(el, d, P) {
  const open = [...el.querySelectorAll('details.rpop[open]')].map(x => x.dataset.k);
  el.innerHTML = `<table class=repos>${d.repos.map(r => repoRow(r, d)).join('')}</table>`;
  for (const k of open) el.querySelector(`details.rpop[data-k="${CSS.escape(k)}"]`)?.setAttribute('open', '');
  const f = d.fetch;  // header: when the remotes were last checked (the background fetch), or that a check runs now
  P.el.querySelector('.sact').innerHTML = f.on ? '<span class="meta rstat"><span class=spin></span>checking remotes…</span>'
    : f.ago ? `<span class="meta rstat" title="git fetch runs every ${f.every} min">↻ remotes checked ${esc(f.ago)}</span>`
    : '<span class="meta rstat">remotes not checked yet</span>';
}};
{  // repo popups: one open at a time, closed by a click outside or Escape
  const shut = keep => document.querySelectorAll('details.rpop[open]').forEach(x => { if (x !== keep) x.open = false; });
  document.addEventListener('toggle', e => { if (e.target.matches?.('details.rpop') && e.target.open) shut(e.target); }, true);
  document.addEventListener('click', e => { if (!e.target.closest('details.rpop')) shut(); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') shut(); });
}
document.addEventListener('change', e => {
  const el = e.target;
  if (el.matches('select.branch')) {
    el.disabled = true;
    post('/checkout', {repo: el.dataset.repo, branch: el.value}).then(handle);
  }
});
