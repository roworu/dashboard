// VS Code tabs ('code:<id>'): one iframe per editor container; the server sends the whole list ('editors' event).
BAR.push(() => `<button data-code title="VS Code on the workspace root, in a container">${ic('code')}New VS Code</button>`);
$('#tabs').addEventListener('click', e => { if (e.target.closest('[data-code]')) post('/code', {kind: 'root'}).then(handle); });
const eds = {};
function edState(o, e) {  // while it starts: the step and the time so far; then the editor
  o.name = e.title + (e.url ? '' : ' (starting)');
  if (e.url && o.url !== e.url) {
    o.url = e.url; clearInterval(o.timer);
    o.el.innerHTML = `<iframe src="${esc(e.url)}" allow="clipboard-read; clipboard-write"></iframe>`;
  } else if (!e.url) {
    if (!o.el.querySelector('.edwait')) {
      o.el.innerHTML = `<div class=edwait><h3>Starting VS Code: ${esc(e.title)}</h3><p class=step></p><p class=dim><span class=el></span> · ${esc(e.folder)}</p></div>`;
      const tick = () => { o.el.querySelector('.el').textContent = Math.round(Date.now() / 1000 - e.since) + ' s'; };
      tick(); o.timer = setInterval(tick, 1000);
    }
    o.el.querySelector('.step').textContent = e.step + '…';
  }
}
on('editors', list => {
  for (const id of Object.keys(eds)) if (!list.some(e => e.id === id)) { clearInterval(eds[id].timer); eds[id].el.remove(); delete eds[id]; tabGone('code:' + id); }
  for (const e of list) {
    const key = 'code:' + e.id;
    if (!eds[e.id]) {
      const el = Object.assign(document.createElement('div'), {className: 'term code', hidden: view !== key});
      $('#terms').append(el);
      eds[e.id] = TABS[key] = {el, name: e.title, tip: () => 'VS Code · ' + e.folder, bar() { return ic('code', '#3b82f6') + `<span class=tname>${esc(this.name)}</span>`; },
        busy() { return !this.url; }, show() {}, close: () => { if (confirm('Stop this VS Code?')) post('/code/stop', {id: e.id}).then(handle); }};
      edState(eds[e.id], e); tabAdded(key);
    } else edState(eds[e.id], e);
  }
  bar();
});
// Settings → VS Code: the container setup for new editors (/vscode/setup), saved machine-wide over [vscode].
const VS_SW = [['ssh_agent', 'SSH agent', "forward the host's ssh agent: git push over ssh"], ['known_hosts', 'Known hosts', '~/.ssh/known_hosts, read-only'],
  ['gitconfig', 'Git config', '~/.gitconfig and ~/.config/git/, read-only'], ['gh_token', 'GitHub token', 'GH_TOKEN from gh auth token: gh, and git over https; docker inspect shows it']];
SETTINGS.push({id: 'vscode', label: 'VS Code', icon: 'code', order: 40, html: async () => {
  const d = await getJSON('/vscode/setup');
  return `<h3>VS Code</h3><p class=dim>For new VS Code tabs, on this machine.</p><form data-form=vscode><h4>From this computer</h4><div class=group>`
    + VS_SW.map(([k, l, a]) => setRow(l, a, `<input type=checkbox data-vs=${k}${d[k] ? ' checked' : ''}>`)).join('') + '</div><h4>Image</h4><div class=group>'
    + setRow('Packages', 'extra apt packages, space separated; a change builds the image again', `<input data-vs=packages value="${esc(d.packages.join(' '))}" placeholder="ripgrep python3-venv">`)
    + infoRow('Image', '', `<code>${esc(d.image)}</code>`) + '</div>'
    + `<h4>Editor settings</h4><p class="dim note">Added to the editor's settings when missing; keys already there stay.</p>`
    + `<textarea class=vsed data-vs=editor rows=8 spellcheck=false>${esc(JSON.stringify(d.editor, null, 2))}</textarea>`
    + `<div class=cact><button type=button data-vsact=reset title="back to the config file">Reset</button><button type=button class=primary data-vsact=save>Save</button></div></form>`;
}});
$('#view').addEventListener('click', e => {
  const b = e.target.closest('[data-vsact]'); if (!b) return;
  const f = b.closest('form'), done = r => { handle(r); if (r.toast?.kind !== 'err') { delete f.dataset.dirty; draw(true); } };
  if (b.dataset.vsact === 'reset') return post('/vscode/reset', {}).then(done);
  let editor;
  try { editor = JSON.parse(f.querySelector('[data-vs=editor]').value || '{}'); } catch (err) { return handle({toast: {kind: 'err', title: 'Editor settings: not JSON', body: err.message}}); }
  post('/vscode/setup', {editor, packages: f.querySelector('[data-vs=packages]').value.split(/\s+/).filter(Boolean),
    ...Object.fromEntries(VS_SW.map(([k]) => [k, f.querySelector(`[data-vs=${k}]`).checked]))}).then(done);
});
