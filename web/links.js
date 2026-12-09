// Links view: {items: [{icon, name, url, note}]} (links.py); icons are served under /vendor/icons/.
PATHS.links = 'M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7';
VIEWS.push({id: 'links', label: 'Links', icon: 'links', order: 50, src: 'links.links', draw: d => head(ic('links') + 'Links') + '<div class=grid>'
  + (d.items.map(l => `<a class=lcard href="${esc(l.url)}" target=_blank>` + (l.icon ? `<img src="/vendor/icons/${esc(l.icon)}" alt="">` : ic('links'))
    + `<span><b>${esc(l.name)}</b><span class=dim>${esc(l.note)}</span></span></a>`).join('') || '<p class=dim>no links: add [[links.items]] to the config</p>') + '</div>'});
