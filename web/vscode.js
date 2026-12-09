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
