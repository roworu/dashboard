
hooks.newtab.push(() => [{label: 'Code', sub: 'VS Code on the workspace root, in a container', icon: 'M16 18l6-6-6-6M8 6l-6 6 6 6',
                          color: '#3b82f6', run: () => post('/code', {kind: 'root'}).then(handle)}]);
const eds = {};  // VS Code tabs by container name
hooks.tabsets.code = eds;
TAB_ICONS.code = 'M16 18l6-6-6-6M8 6l-6 6 6 6';
// VS Code tabs: one iframe per editor container; the server sends the full list when it changes.
// While it starts: a panel with the current step and elapsed time; then the editor iframe.
function edState(o, e) {
  o.tab.querySelector('.sub').textContent = e.url ? 'VS Code' : 'starting…';
  o.tab.classList.toggle('busy', !e.url);
  if (e.url && o.url !== e.url) {
    o.url = e.url; clearInterval(o.timer);
    o.el.innerHTML = `<iframe src="${esc(e.url)}" allow="clipboard-read; clipboard-write"></iframe>`;
  } else if (!e.url) {
    if (!o.el.querySelector('.edwait')) {
      o.el.innerHTML = `<div class=edwait><div class=spin></div><h3>Starting VS Code: ${esc(e.title)}</h3>`
        + `<p class=step></p><p class=meta><span class=el></span> · ${esc(e.folder)}</p></div>`;
      const tick = () => { o.el.querySelector('.el').textContent = Math.round(Date.now() / 1000 - e.since) + ' s'; };
      tick(); o.timer = setInterval(tick, 1000);
    }
    o.el.querySelector('.step').textContent = e.step + '…';
  }
}
function syncEditors(list) {
  for (const id of Object.keys(eds)) if (!list.some(e => e.id === id)) {
    clearInterval(eds[id].timer); eds[id].el.remove(); eds[id].tab.remove(); delete eds[id];
    TS.order = TS.order.filter(i => i !== id); TS.pin = TS.pin.filter(i => i !== id); delete TS.grp[id];
    if (active === id) show('dash');
  }
  for (const e of list) {
    const o = eds[e.id];
    if (o) { edState(o, e); continue; }
    const el = document.createElement('div');
    el.className = 'term code'; el.hidden = !(want === e.id || active === e.id);
    $('#terms').append(el);
    const tab = document.createElement('button');
    tab.className = 'tab'; tab.dataset.id = e.id; tab.dataset.kind = tab.dataset.type = 'code'; tab.draggable = true; tab.title = e.folder;
    tab.innerHTML = `<span class=tic><svg class=ticon viewBox="0 0 24 24"><path d="${TAB_ICONS.code}"/></svg></span>`
      + `<span class=tt><span class=tl>${esc(e.title)}</span><span class=sub>VS Code</span></span>`
      + '<span class=x title="stop and close"><i class="i i-x"></i></span>';
    eds[e.id] = {el, tab, title: e.title, close: (anchor, tab) => confirmClose(anchor, tab, () => post('/code/stop', {id: e.id}).then(handle))};
    edState(eds[e.id], e);
  }
  saveTabs();
  if (eds[want]) { show(want); want = null; }
}
es.addEventListener('editors', e => syncEditors(JSON.parse(e.data)));
hooks.tabmenu.push(id => hooks.tabsets.term?.[id] ? [['code', 'Open folder in VS Code', () => post('/code', {kind: 'term', name: id}).then(handle)]] : []);
