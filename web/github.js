// PRs view: {user, want, groups: [{key, label, prs, hidden}], agent, code} or {gh_error} (github.prs_data); a search for any PR;
// "Involving me" rows that changed since you last looked stand out (localStorage 'prSeen'). PR agent tabs get a PR bar.
PATHS.prs = 'M18 15a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM6 3a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM13 6h3a2 2 0 0 1 2 2v7M6 9v12';
const PR_ST = {open: ['var(--ok)', 'open'], draft: ['var(--muted)', 'draft'], merged: ['var(--merged)', 'merged'], closed: ['var(--bad)', 'closed']};
const REVIEW = {APPROVED: ['ok', '✓ approved'], CHANGES_REQUESTED: ['bad', '✗ changes requested'], REVIEW_REQUIRED: ['warn', '○ needs review']};
let prChanged = {}, prQ = '', prFound = '';  // name -> what changed; the search and its result
let prMine = localStorage.getItem('litePrMine') === '1';  // the search finds only PRs that involve you
const prAv = who => who && who !== '?' ? `<img class=av src="https://github.com/${esc(who)}.png?size=48" alt="">` : '';
// A PR card: title, facts and the newest comment (in full) on the left, a status panel, then the buttons.
function prRow(p, d, mine = false) {
  const st = PR_ST[p.st] || PR_ST.open, rv = REVIEW[p.review], w = mine && prChanged[p.name], l = p.last;
  const checks = p.checks === 'SUCCESS' ? badge('ok', '✓ pass') : ['FAILURE', 'ERROR'].includes(p.checks) ? badge('bad', '✗ fail')
    : p.checks ? badge('warn', '● running') : '<span class=dim>—</span>';
  const kv = (k, v) => `<div><span>${k}</span>${v}</div>`;
  return `<div class="prc${w ? ' chg' : ''}" data-pr="${esc(p.name)}"><div class=pl>`
    + `<div class=pt><span class=pri title="${st[1]}">${ic('prs', st[0])}</span><a class=name href="${esc(p.url)}" target=_blank>${esc(p.title)}</a></div>`
    + `<div class=meta><span>repo</span><span><a class=repo href="${esc(p.url.replace(/\/pull\/\d+$/, ''))}" target=_blank>${GH}${esc(p.repo)}</a> #${p.number}</span>`
    + `<span>author</span><span>${prAv(p.who)}${esc(p.who)}</span>`
    + `<span>branch</span><span><code>${esc(p.head)}</code> → <code>${esc(p.base)}</code></span><span>updated</span><span>${esc(p.updated)}</span></div>`
    + (l ? `<div class=cmt>${prAv(l.who)}<div><a class=dim href="${esc(l.url)}" target=_blank><b>${esc(l.who)}</b> · ${esc(l.when)}</a>`
      + `<div class=txt>${esc(l.text)}</div></div></div>` : '')
    + (w ? `<div class=prchg>${ic('spark')}${esc(w.join(' · '))} <button data-seen="${esc(p.name)}">✓ seen</button></div>` : '')
    + `</div><div class=ps>${kv('state', badge(p.st === 'open' ? 'ok' : p.st === 'closed' ? 'bad' : 'dim', st[1]))}`
    + kv('review', rv ? badge(...rv) : '<span class=dim>—</span>') + kv('checks', checks)
    + kv('merge', p.conflict ? badge('bad', '⚠ conflict') : badge('ok', 'clean'))
    + kv('size', `<span><b class=add>+${p.add}</b> <b class=del>−${p.del}</b> <span class=dim>· ${p.files} files</span></span>`)
    + kv('comments', `<span>${p.comments}</span>`)
    + `</div><div class=acts>${agentBtn(d, 'pr', p.name, true)}${codeBtn(d, 'pr', p.name, true)}`
    + (mine ? btn('/prhide', {pr: p.name, hide: 1}, ic('x') + 'Hide', 'hide from this list') : '') + '</div></div>';
}
// What differs between the seen state a and the current b, in words; your own commits and comments do not count.
function prWhat(a, b, me) {
  if (!a) return ['new PR'];
  const w = [];
  if (a.c !== b.c && b.ca !== me) w.push('new commits');
  if (a.m !== b.m && b.mw !== me) w.push('comment by ' + b.mw);
  if (a.k !== b.k && b.k) w.push('checks ' + b.k.toLowerCase());
  if (a.r !== b.r) w.push(b.r ? b.r.toLowerCase().replace('_', ' ') : 'review reset');
  if (a.x !== b.x) w.push(b.x ? 'merge conflict' : 'conflict resolved');
  return w;
}
let prLast = null;  // the last data, to mark PRs seen
function prMark(d) {  // "Involving me" only; the first load takes everything as seen
  const raw = localStorage.getItem('prSeen'), seen = JSON.parse(raw || '{}'), mine = d.groups?.find(g => g.key === 'mine');
  prChanged = {};
  if (!mine?.prs) return;
  for (const p of mine.prs) {
    if (!raw) seen[p.name] = p.seen;
    const w = prWhat(seen[p.name], p.seen, d.user);
    if (w.length) prChanged[p.name] = w; else seen[p.name] = p.seen;
  }
  const live = new Set([...mine.prs, ...mine.hidden].map(p => p.name));
  for (const k of Object.keys(seen)) if (!live.has(k)) delete seen[k];  // closed PRs
  localStorage.setItem('prSeen', JSON.stringify(seen));
}
function prSeen(k) {  // a PR (or all with '*') as seen now
  const seen = JSON.parse(localStorage.getItem('prSeen') || '{}');
  for (const p of prLast?.groups?.find(g => g.key === 'mine')?.prs || []) if (k === '*' || p.name === k) seen[p.name] = p.seen;
  localStorage.setItem('prSeen', JSON.stringify(seen)); prMark(prLast); draw(); bar();
}
HEALTH.push(() => Object.entries(prChanged).map(([k, w]) => ({text: `PR ${k}: ${w.join(', ')}`, key: 'prs'})));
// Search: your PRs by name, title, branch and author (each once); the last item searches all of GitHub in the PRs view.
SEARCH.push({id: 'prs', label: 'PRs', find: async w => {
  const ps = new Map(((prLast || await getJSON('/data?src=github.prs')).groups || []).flatMap(g => g.prs || []).map(p => [p.name, p]));
  const q = w.join(' ');
  return [...[...ps.values()].filter(p => hit(`${p.name} ${p.title} ${p.head} ${p.who}`, w)).slice(0, 7)
    .map(p => ({icon: 'prs', label: p.title, sub: `${p.name} · ${p.who} · ${p.head}`, go: () => open(p.url, '_blank')})),
    {icon: 'prs', label: `Search GitHub for “${q}”`, sub: prMine ? 'PRs view · only mine' : 'PRs view', last: true, go: () => { prQ = q; show('prs'); prRun(); }}];
}});
VIEWS.push({id: 'prs', label: 'PRs', icon: 'prs', order: 20, src: 'github.prs', draw(d) {
  prLast = d; prMark(d); bar();
  const n = Object.keys(prChanged).length;
  return head(ic('prs') + 'Pull requests', (d.user ? `as ${esc(d.user)}` : '') + (n ? ` · ${n} changed <button data-seen="*">mark all seen</button>` : ''))
    + `<div class=tools><input type=search data-prq placeholder="Find any PR: repo#12, URL or words" value="${esc(prQ)}"> <label class=dim title="only PRs you opened, review, were asked to review, commented on or are mentioned in"><input type=checkbox data-prmine${prMine ? ' checked' : ''}> only mine</label></div><div class=prres>${prFound}</div>`
    + (d.gh_error !== undefined ? `<p class=err>gh: ${esc(d.gh_error)}</p>`
    : (d.want ? `<p class=err>gh is logged in as ${esc(d.user)}, not ${esc(d.want)}: org PRs will be missing.</p>` : '') + d.groups.map(g => g.error !== undefined
      ? `<p class=err>${esc(g.error)}</p>`
      : `<h3 class="gh${PRFOLD.has(g.key) ? ' fold' : ''}" data-prfold="${esc(g.key)}">${ic('chev')}${esc(g.label)} <span class=count>${g.prs.length}</span></h3>`
        + (PRFOLD.has(g.key) ? '' : (g.prs.map(p => prRow(p, d, g.key === 'mine')).join('') || '<p class=dim>none</p>')
        + (g.hidden.length ? `<details data-k=prhid><summary class=dim>${g.hidden.length} hidden</summary>` + g.hidden.map(h => `<div class=row><div class=main>`
          + `<b>${esc(h.name)}</b> <span class=dim>${esc(h.title)}</span></div><div class=acts>${btn('/prhide', {pr: h.name}, 'show')}</div></div>`).join('') + '</details>' : ''))).join(''));
}});
const PRFOLD = new Set(JSON.parse(localStorage.getItem('litePrFold') || '[]'));  // folded sections in PRs
$('#view').addEventListener('click', e => {
  const h = e.target.closest('[data-prfold]'); if (!h) return;
  const k = h.dataset.prfold; PRFOLD.has(k) ? PRFOLD.delete(k) : PRFOLD.add(k);
  localStorage.setItem('litePrFold', JSON.stringify([...PRFOLD])); draw();
});
let prTimer, prN = 0;
$('#view').addEventListener('input', e => { if (e.target.matches('[data-prq]')) { prQ = e.target.value.trim(); prRun(400); } });
$('#view').addEventListener('change', e => {
  if (e.target.matches('[data-prmine]')) { prMine = e.target.checked; localStorage.setItem('litePrMine', prMine ? '1' : ''); prRun(); }
});
function prRun(wait = 0) {  // search GitHub for prQ (the newest call wins); the view may not be drawn yet
  clearTimeout(prTimer); const k = ++prN, res = $('.prres');
  if (prQ.length < 2) { prFound = ''; if (res) res.innerHTML = ''; return; }
  prFound = '<p class=dim>searching…</p>'; if (res) res.innerHTML = prFound;
  prTimer = setTimeout(async () => {
    const d = await getJSON('/prsearch?q=' + encodeURIComponent(prQ) + (prMine ? '&mine=1' : ''));
    if (k !== prN) return;  // only the newest search
    prFound = d.error !== undefined ? `<p class=err>${esc(d.error)}</p>` : !d.prs.length ? '<p class=dim>No PR found.</p>' : d.prs.map(p => prRow(p, d)).join('');
    if ($('.prres')) $('.prres').innerHTML = prFound;
  }, wait);
}
$('#view').addEventListener('click', e => {
  const s = e.target.closest('[data-seen]'); if (s) { prSeen(s.dataset.seen); return; }
  const row = e.target.closest('.prc.chg[data-pr]');  // a link or button in a changed row: you looked at it
  if (row && e.target.closest('a, button')) prSeen(row.dataset.pr);
});

// PR agent tabs (title pr-<owner/repo>-<n>): the PR's title, state, checks and description above the terminal.
TERM_ADD.push(async (t, m) => {
  const pr = /^pr-(.+)-(\d+)$/.exec(m.title); if (!pr) return;
  const name = pr[1] + '#' + pr[2];
  t.title = t.name = pr[1].split('/').pop() + ' #' + pr[2];
  const pb = Object.assign(document.createElement('details'), {className: 'prbar'});
  t.el.querySelector('.tcol').prepend(pb);
  pb.innerHTML = `<summary>${esc(name)} <span class=dim>loading…</span></summary>`;
  pb.addEventListener('toggle', () => t.fit.fit());
  const d = await getJSON('/prinfo?pr=' + encodeURIComponent(name));
  if (d.error || !d.url) { pb.querySelector('.dim').textContent = d.error || 'no PR info'; return; }
  const c = d.checks, rv = REVIEW[d.review], st = PR_ST[d.state.toLowerCase()] || PR_ST.open;
  const checks = c.fail ? ['bad', `✗ ${c.fail} failed`] : c.pending ? ['warn', `● ${c.pending} running`] : c.pass ? ['ok', `✓ ${c.pass} passed`] : null;
  pb.innerHTML = `<summary>${ic('prs', st[0])}<b>${d.title}</b> ${badge('dim', st[1])}${rv ? badge(...rv) : ''}${checks ? badge(...checks) : ''}`
    + `${badge('dim', `<b class=add>+${d.add}</b> <b class=del>−${d.del}</b> · ${d.files} files`)}`
    + `<span class=dim>${GH}${esc(pr[1])} #${pr[2]} · ${esc(d.author)} · <code>${esc(d.head)}</code> → <code>${esc(d.base)}</code></span>`
    + `<a href="${esc(d.url)}" target=_blank>GitHub ${ic('ext')}</a><a href="${esc(d.url)}/files" target=_blank>Files</a><a href="${esc(d.url)}/checks" target=_blank>Checks</a></summary>`
    + `<div class=doc>${d.html || '<p class=dim>No description.</p>'}</div>`;
  t.fit.fit(); bar();
});
