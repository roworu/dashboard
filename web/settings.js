
hooks.show.push(id => {  // drawn on every visit, so it shows the current values
  if (id !== 'settings') return;
  $('#setpage').replaceChildren(...hooks.settings.map(s => {
    const sec = document.createElement('section'); sec.className = 'setsec';
    sec.innerHTML = `<div class=seth><h3>${esc(s.title)}</h3>${s.about ? `<p class=meta>${esc(s.about)}</p>` : ''}</div><div></div>`;
    s.render(sec.lastChild); return sec;
  }));
});
