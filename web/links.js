// Links view: {items: [{icon, name, url, note, own?}], file} (links.py): the config's links, then the ones added here
// (own = their index; × removes one); icons are served under /vendor/icons/.
PATHS.links = 'M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7';
VIEWS.push({id: 'links', label: 'Links', icon: 'links', order: 50, src: 'links.links', draw: d => head(ic('links') + 'Links') + '<div class=grid>'
  + d.items.map(l => `<a class=lcard href="${esc(l.url)}" target=_blank title="${esc(l.url)}">` + (l.icon ? `<img src="/vendor/icons/${esc(l.icon)}" alt="">` : ic('links'))
    + `<span><b>${esc(l.name)}</b><span class=dim>${esc(l.note || l.url)}</span></span>`
    + (l.own !== undefined ? `<button class=ldel data-ldel=${l.own} title="remove this link">${ic('x')}</button>` : '') + '</a>').join('') + '</div>'
  + (d.items.length ? '' : '<p class=dim>no links yet: add one here, or [[links.items]] in the config</p>')
  + `<form class=ladd data-ladd><input name=name placeholder="Name"><input name=url placeholder="https://…" required><input name=note placeholder="Note">`
  + `<button class=primary>${ic('plus')}Add link</button></form>`
  + `<p class="dim note">Added here: <code>${esc(d.file)}</code>. From the config: <code>[links] items</code> in ~/.config/dashboard/config.toml.</p>`});
$('#view').addEventListener('click', e => {
  const b = e.target.closest('[data-ldel]'); if (!b) return;
  e.preventDefault(); post('/links/remove', {own: +b.dataset.ldel}).then(r => { handle(r); draw(true); });
});
$('#view').addEventListener('submit', e => {
  const f = e.target.closest('[data-ladd]'); if (!f) return;
  e.preventDefault();
  post('/links/add', Object.fromEntries(new FormData(f))).then(r => { handle(r); if (r.toast?.kind !== 'err') { delete f.dataset.dirty; f.reset(); draw(true); } });
});
