// Repos view: {repos: [row], agent, code, fetch} (repos.repos_data), by project: state dot, remote link, branch, changes, last commit.
PATHS.repos = 'M6 3v12M18 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM6 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM18 9a9 9 0 0 1-9 9';
PATHS.remote = 'M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7';
const REMOTE_IC = ic('remote');  // fallback when the remote host has no favicon
PATHS.down = 'M12 4v15M18 13l-6 6-6-6';
function repoRow(r, d) {
  const b = [];
  if (r.conflicts.length) b.push(badge('bad', `⚠ ${r.conflicts.length} conflict${r.conflicts.length > 1 ? 's' : ''}`, r.conflicts.join('\n')));
  if (r.staged.length) b.push(badge('warn', `+ ${r.staged.length} staged`, r.staged.join('\n')));
  if (r.unstaged.length) b.push(badge('warn', `● ${r.unstaged.length} modified`, r.unstaged.join('\n')));
  if (r.untracked.length) b.push(badge('warn', `? ${r.untracked.length} untracked`, r.untracked.join('\n')));
  if (r.stash) b.push(badge('dim', `≡ ${r.stash} stashed`, r.stashes.join('\n')));
  if (r.behind) b.push(badge('bad', `↓ ${r.behind} behind`, r.incoming.join('\n')));
  if (r.ahead) b.push(badge('warn', `↑ ${r.ahead} ahead`, r.outgoing.join('\n')));
  if (!r.tracking) b.push(badge('dim', r.upstream ? 'upstream gone' : 'no upstream'));
  if (r.fetch && !r.fetch.ok) b.push(badge('bad', 'fetch failed', r.fetch.error));
  if (!b.length) b.push(badge('ok', '✓ clean, up to date'));
  const c = r.commit, name = r.url ? `<a href="${esc(r.url)}" target=_blank title="${esc(r.url)}">${esc(r.folder)}${new URL(r.url).host === 'github.com' ? GH : `<img class=ic src="${esc(new URL(r.url).origin)}/favicon.ico" alt="" onerror="this.outerHTML=REMOTE_IC">`}</a>` : esc(r.folder);
  return `<div class="row ${r.lvl}" data-repo-row="${esc(r.name)}"><span class="dot ${r.lvl}"></span><div class=main>`
    + `<div class=top><b class=name>${name}</b><span class=chip title="${esc(r.head)}">${ic('repos')}${esc(r.branch || '(detached)')}</span>${b.join('')}</div>`
    + `<div class="sub dim" title="${esc(c.full)}">${c.when ? `<code>${esc(c.h)}</code> ${esc(c.subj)} · ${esc(c.who)} · ${esc(c.when)}` : 'no commits'}</div></div>`
    + `<div class=acts>${r.behind ? btn('/pull', {repo: r.name}, ic('down') + 'pull', 'git pull --ff-only') : ''}${agentBtn(d, 'repo', r.name)}${codeBtn(d, 'repo', r.name)}</div></div>`;
}
VIEWS.push({id: 'repos', label: 'Repos', icon: 'repos', order: 10, src: 'repos.repos', draw: d =>
  head(ic('repos') + 'Repos', d.fetch.on ? 'checking remotes…' : d.fetch.ago ? `remotes checked ${esc(d.fetch.ago)}` : '')
  + ([...new Set(d.repos.map(r => r.project))].map(p => { const rs = d.repos.filter(r => r.project === p), f = p && RFOLD.has(p);
    return (p ? `<h3 class="gh${f ? ' fold' : ''}" data-rfold="${esc(p)}">${ic('chev')}${esc(p)}${f ? `<span class=count>${rs.length}</span>` : ''}</h3>` : '')
      + (f ? '' : rs.map(r => repoRow(r, d)).join('')); }).join('')
    || '<p class=dim>no repos</p>'),
  after(el) {  // a repo picked in the search: scroll to it and mark it for a moment
    const r = repoFocus && el.querySelector(`[data-repo-row="${CSS.escape(repoFocus)}"]`); repoFocus = '';
    if (r) { r.scrollIntoView({block: 'center'}); r.classList.add('flash'); setTimeout(() => r.classList.remove('flash'), 1500); }
  }});
let repoFocus = '';
SEARCH.push({id: 'repos', label: 'Repos', find: async w => (await getJSON('/data?src=repos.repos')).repos?.filter(r => hit(`${r.name} ${r.project} ${r.branch || ''}`, w))
  .map(r => ({icon: 'repos', label: r.folder, sub: [r.project, r.branch].filter(Boolean).join(' · '),
    go: () => { RFOLD.delete(r.project); localStorage.setItem('liteRepoFold', JSON.stringify([...RFOLD])); repoFocus = r.name; show('repos'); }})) || []});
const RFOLD = new Set(JSON.parse(localStorage.getItem('liteRepoFold') || '[]'));  // folded project groups in Repos
$('#view').addEventListener('click', e => {
  const h = e.target.closest('[data-rfold]'); if (!h) return;
  const p = h.dataset.rfold; RFOLD.has(p) ? RFOLD.delete(p) : RFOLD.add(p);
  localStorage.setItem('liteRepoFold', JSON.stringify([...RFOLD])); draw();
});
