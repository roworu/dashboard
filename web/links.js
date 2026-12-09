// Links panel: {items: [{icon, name, url, note}]} (dash/ext/links.py); icons are served under /vendor/icons/.
hooks.viz.links = {label: 'Links', render(el, d) {
  el.innerHTML = '<ul class=links>' + d.items.map(l => `<li><img class=ic src="/vendor/icons/${attr(l.icon)}" alt="">`
    + `<a href="${attr(l.url)}" target=_blank>${esc(l.name)}</a><span class=meta>${esc(l.note)}</span></li>`).join('') + '</ul>';
}};
