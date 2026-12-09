
// PR tabs: title, links and a folded description above the terminal.
async function prBar(el, name) {
  const bar = document.createElement('details'); bar.className = 'prbar'; el.prepend(bar);
  bar.innerHTML = `<summary><div class=pr-top><span class=pr-title>${esc(name)}</span><span class=meta>loading…</span></div></summary>`;
  const d = await (await fetch('/prinfo?pr=' + encodeURIComponent(name))).json();
  if (d.error || !d.url) { bar.querySelector('.meta').textContent = d.error || 'no PR info'; return; }
  const st = d.state.toLowerCase(), c = d.checks, [repo, num] = name.split('#');
  const review = {APPROVED: ['ok', '✓ approved'], CHANGES_REQUESTED: ['bad', '✗ changes requested'], REVIEW_REQUIRED: ['warn', '○ needs review']}[d.review];
  const checks = c.fail ? ['bad', `✗ ${c.fail} failed`] : c.pending ? ['warn', `● ${c.pending} running`] : c.pass ? ['ok', `✓ ${c.pass} passed`] : null;
  const sep = '<span class=sep>·</span>';
  bar.classList.add(st);
  bar.innerHTML = `<summary>
    <div class=pr-top><span class=pr-state>${esc(d.state[0] + st.slice(1))}</span><span class=pr-title>${d.title}</span>
      <span class=pr-links><a class="btn primary" href="${esc(d.url)}" target=_blank>${GH_SVG}GitHub ↗</a>
      <a class=btn href="${esc(d.url)}/files" target=_blank>Files</a><a class=btn href="${esc(d.url)}/checks" target=_blank>Checks</a></span></div>
    <div class=pr-meta><a class=ghl href="${esc(d.url)}" target=_blank>${GH_SVG}${esc(repo)} #${esc(num)}</a>${sep}
      <span><img class=av src="https://github.com/${esc(d.author)}.png?size=32" alt="">${esc(d.author)}</span>${sep}
      <span><code>${esc(d.head)}</code> → <code>${esc(d.base)}</code></span>${sep}
      ${review ? `<span class="badge ${review[0]}">${review[1]}</span>` : ''}
      ${checks ? `<a class="badge ${checks[0]}" href="${esc(d.url)}/checks" target=_blank title="${c.pass} passed · ${c.fail} failed · ${c.pending} pending">${checks[1]}</a>` : ''}
      <span class=badge><b class=add>+${d.add}</b> <b class=del>−${d.del}</b> · ${d.files} files</span>${sep}
      <span>updated ${when(d.updated)}</span><span class=pr-more><i class="i i-chev"></i>Description</span></div></summary>
    <div class=body>${d.html || '<span class=meta>No description.</span>'}</div>`;
  bar.addEventListener('toggle', () => { const t = Object.values(terms).find(t => t.el === el); if (t && !el.hidden) t.fit.fit(); });
  const t = Object.values(terms).find(t => t.el === el); if (t && !el.hidden) t.fit.fit();
}
// PR panel: "Involving me" rows whose commits, comments, checks, review or conflict changed since you last looked stand out (amber),
// with what changed; the panel header counts them and the health light lists them. What you saw is kept in
// localStorage 'prSeen' ({"owner/repo#n": state}); a click on the row's ✓, a link or a button in it marks it seen.
// Your own commits and comments never count. The first load only records what is there.
let prChanged = [];
const prLoad = () => JSON.parse(localStorage.getItem('prSeen') || 'null');
function prWhat(a, b, me) {  // what differs between seen state a and current state b, in words
  if (!a) return ['new PR'];
  const w = [];
  if (a.c !== b.c && b.ca !== me) w.push('new commits');
  if (a.m !== b.m && b.mw !== me) w.push('comment by ' + b.mw);
  if (a.k !== b.k && b.k) w.push('checks ' + b.k.toLowerCase());
  if (a.r !== b.r) w.push(b.r ? b.r.toLowerCase().replace('_', ' ') : 'review reset');
  if (a.x !== b.x) w.push(b.x ? 'merge conflict' : 'conflict resolved');
  return w;
}
function prMark(P) {
  let seen = prLoad(); const first = !seen; seen = seen || {};
  const live = {}; prChanged = prChanged.filter(c => c.P !== P);
  // only "Involving me"; "Awaiting my review" never asks for attention
  P.body.querySelectorAll('[data-g=pr-mine] tr[data-pr]').forEach(tr => {
    const k = tr.dataset.pr, st = JSON.parse(tr.dataset.st), me = tr.closest('table').dataset.me;
    live[k] = 1;
    if (first) seen[k] = st;
    const w = prWhat(seen[k], st, me);
    if (!w.length) seen[k] = st;  // only your own changes (or nothing): take them as seen
    tr.classList.toggle('chg', !!w.length); tr.querySelector('.prchg')?.remove();
    if (!w.length) return;
    if (!prChanged.some(c => c.k === k)) prChanged.push({k, P, w});
    tr.cells[0].insertAdjacentHTML('beforeend', `<div class=prchg><i class="i i-spark"></i>${esc(w.join(' · '))}`
      + `<button class=btn data-prseen="${esc(k)}" title="mark as seen">✓ Seen</button></div>`);
  });
  P.body.querySelectorAll('[data-hid]').forEach(x => live[x.dataset.hid] = 1);  // hidden PRs keep what you saw
  if (!P.body.querySelector('.err')) for (const k of Object.keys(seen)) if (!live[k]) delete seen[k];  // closed PRs
  localStorage.setItem('prSeen', JSON.stringify(seen));
  const n = prChanged.filter(c => c.P === P).length;
  P.el.querySelector('.sact').innerHTML = n ? `<span class="badge warn">${n} changed</span><button class=btn data-prseen="*">Mark all seen</button>` : '';
  updateHealth();
}
function prSeenNow(k, P) {  // take the current state of one PR (or all with '*') as seen
  const seen = prLoad() || {};
  P.body.querySelectorAll('tr[data-pr]').forEach(tr => { if (k === '*' || tr.dataset.pr === k) seen[tr.dataset.pr] = JSON.parse(tr.dataset.st); });
  localStorage.setItem('prSeen', JSON.stringify(seen));
  for (const Q of Object.values(PANELS)) if (Q.p.src === 'github.prs' && Q.data) prMark(Q);
}
// Search box on top of the panel (kept across refreshes): find any PR and start an agent on it.
function prSearchBox(P) {
  if (P.prSearch) return P.prSearch;
  const box = P.prSearch = document.createElement('div'); box.className = 'prsearch';
  box.innerHTML = '<input type=search placeholder="Find any PR: repo#12, URL or words"><div class=prres></div>';
  const inp = box.querySelector('input'), res = box.querySelector('.prres'); let timer, n = 0;
  inp.addEventListener('input', () => {
    clearTimeout(timer); const q = inp.value.trim(), k = ++n;
    if (q.length < 2) { res.innerHTML = ''; return; }
    res.innerHTML = '<p class=meta>searching…</p>';
    timer = setTimeout(async () => {
      const d = await (await fetch('/prsearch?q=' + encodeURIComponent(q))).json();
      if (k !== n) return;  // only the newest search
      res.innerHTML = d.error !== undefined ? `<p class=err>${esc(d.error)}</p>` : !d.prs.length ? '<p class=meta>No PR found.</p>'
        : `<table class=prs>${d.prs.map(p => prRow(p, d)).join('')}</table>`;
    }, 400);
  });
  inp.addEventListener('keydown', e => { if (e.key === 'Escape') { inp.value = ''; res.innerHTML = ''; } });
  return box;
}
// PR panel data (github.prs_data): {user, want, groups: [{key, label, prs, hidden: [{name, title}]} or {key, error}], agent, code},
// or {gh_error}. A PR (pr_item): name, title, url, st, repo, number, who, head, base, updated, review, checks, conflict,
// add, del, files, comments, last {url, who, when, text}, seen (what prMark compares).
const prChip = (cls, text, title) => `<span class="badge ${cls}" title="${attr(title)}">${text}</span>`;
function prRow(p, d, hide = false) {  // one PR: state, title, where and who, status badges, newest comment, buttons (and Hide)
  const status = [
    {APPROVED: prChip('ok', '✓ approved', 'review'), CHANGES_REQUESTED: prChip('bad', '✗ changes requested', 'review'),
     REVIEW_REQUIRED: prChip('warn', '○ needs review', 'review')}[p.review] || '',
    p.checks === 'SUCCESS' ? prChip('ok', '✓ checks', 'CI passed') : ['FAILURE', 'ERROR'].includes(p.checks) ? prChip('bad', '✗ checks', 'CI failed')
      : p.checks ? prChip('warn', '● checks', 'CI running') : '',
    p.conflict ? prChip('bad', '⚠ conflict', 'merge conflict') : '',
    prChip('dim', `<b class=add>+${p.add}</b> <b class=del>−${p.del}</b> · ${p.files} files`, 'diff size'),
    p.comments ? prChip('dim', `<i class='i i-msg'></i>${p.comments}`, 'comments') : '',
  ].join('');
  const c = p.last, cmt = c ? `<div class=cmt><a href="${attr(c.url)}" target=_blank><b>${esc(c.who)}</b> · ${esc(c.when)}</a> ${esc(c.text)}</div>` : '';
  const btn = (d.agent ? actForm('/agent', "<i class='i i-agent'></i>", {kind: 'pr', name: p.name}) : '')
    + (d.code ? actForm('/code', "<i class='i i-code'></i>", {kind: 'pr', name: p.name}) : '')
    + (hide ? `<form action=/prhide class=act><input type=hidden name=pr value="${attr(p.name)}"><input type=hidden name=hide value=1>`
      + `<button title="hide from this list"><i class='i i-x'></i></button></form>` : '');
  return `<tr data-pr="${attr(p.name)}" data-st="${attr(JSON.stringify(p.seen))}"><td class=prc>`
    + `<div class=prh><span class="pst ${p.st}" title="${p.st}"></span><span class=prt>${inline(p.title)}</span></div>`
    + `<div class=meta><a class=ghl href="${attr(p.url)}" target=_blank title="open on GitHub">${GH_SVG}${esc(p.repo)} #${p.number}<span class=ext>↗</span></a>`
    + ` · <img class=av src="https://github.com/${attr(p.who)}.png?size=32" alt="">${esc(p.who)}`
    + ` · <code>${esc(p.head)}</code> → <code>${esc(p.base)}</code> · ${esc(p.updated)}`
    + (p.st !== 'open' ? ` · <span class="pst-l ${p.st}">${p.st}</span>` : '') + '</div>'
    + `<div class=prb>${status}</div>${cmt}</td><td class=acts>${btn}</td></tr>`;
}
function prGroup(g, d) {  // "Involving me" or "Awaiting my review"; PRs hidden from the first are folded, each with Show
  if (g.error !== undefined) return `<p class=err>${esc(g.error)}</p>`;
  const hid = g.hidden.map(h => `<div class=prhr data-hid="${attr(h.name)}"><b>${esc(h.name)}</b><span class=meta>${inline(h.title)}</span>`
    + actForm('/prhide', 'Show', {pr: h.name}) + '</div>').join('');
  return `<details class=grp data-g=pr-${g.key} open><summary><h4>${g.label} (${g.prs.length})</h4></summary>`
    + `<table class=prs data-me="${attr(d.user)}">${g.prs.map(p => prRow(p, d, g.key === 'mine')).join('') || '<tr><td class=meta>none</td></tr>'}</table>`
    + (g.hidden.length ? `<details class=prhid><summary class=btn>Show hidden (${g.hidden.length})</summary>${hid}</details>` : '') + '</details>';
}
hooks.viz.prs = {label: 'Pull requests', render(el, d, P) {
  const html = d.gh_error !== undefined ? `<p class=err>gh: ${esc(d.gh_error)}</p>`
    : (d.want ? `<p class=err>gh is logged in as <b>${esc(d.user)}</b>, not ${esc(d.want)}: org PRs will be missing. `
      + `Run <code>gh auth login</code> or <code>gh auth switch -u ${esc(d.want)}</code>.</p>` : '') + d.groups.map(g => prGroup(g, d)).join('');
  VIZ.html.render(el, {html}, P); el.prepend(prSearchBox(P)); prMark(P);
}};
hooks.health.push(() => prChanged.map(c => ({lvl: 'warn', text: `PR ${c.k}: ${c.w.join(', ')}`, tab: c.P.b.id})));
document.addEventListener('click', e => {
  const P = Object.values(PANELS).find(Q => Q.el.contains(e.target)); if (!P || P.p.src !== 'github.prs') return;
  const b = e.target.closest('[data-prseen]'), tr = e.target.closest('tr[data-pr]');
  if (b) prSeenNow(b.dataset.prseen, P);
  else if (tr && e.target.closest('a, button')) prSeenNow(tr.dataset.pr, P);
});
hooks.termAdd.push((t, m) => {  // agent tabs started from a PR's ▶ (title set by pr_target)
  const pr = /^pr-(.+)-(\d+)$/.exec(m.title);
  if (pr) { t.badge = 'PR'; t.title = pr[1] + ' #' + pr[2]; prBar(t.el, pr[1] + '#' + pr[2]); }
});
