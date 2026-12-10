// Repos view: {repos: [row], agent, code, fetch} (repos.repos_data), by project: state dot, remote link, branch, changes, last commit.
PATHS.repos = 'M6 3v12M18 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM6 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM18 9a9 9 0 0 1-9 9';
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
  const c = r.commit, name = r.url ? `<a href="${esc(r.url)}" target=_blank title="${esc(r.url)}">${esc(r.folder)}${GH}</a>` : esc(r.folder);
  return `<div class="row ${r.lvl}"><span class="dot ${r.lvl}"></span><div class=main>`
    + `<div class=top><b class=name>${name}</b><span class=chip title="${esc(r.head)}">${ic('repos')}${esc(r.branch || '(detached)')}</span>${b.join('')}</div>`
    + `<div class="sub dim" title="${esc(c.full)}">${c.when ? `<code>${esc(c.h)}</code> ${esc(c.subj)} · ${esc(c.who)} · ${esc(c.when)}` : 'no commits'}</div></div>`
    + `<div class=acts>${r.behind ? btn('/pull', {repo: r.name}, ic('down') + 'pull', 'git pull --ff-only') : ''}${agentBtn(d, 'repo', r.name)}${codeBtn(d, 'repo', r.name)}</div></div>`;
}
VIEWS.push({id: 'repos', label: 'Repos', icon: 'repos', order: 10, src: 'repos.repos', draw: d =>
  head(ic('repos') + 'Repos', d.fetch.on ? 'checking remotes…' : d.fetch.ago ? `remotes checked ${esc(d.fetch.ago)}` : '')
  + ([...new Set(d.repos.map(r => r.project))].map(p => (p ? `<h3>${esc(p)}</h3>` : '') + d.repos.filter(r => r.project === p).map(r => repoRow(r, d)).join('')).join('')
    || '<p class=dim>no repos</p>')});
