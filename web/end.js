
initBoards();
{  // after a reload (the page reloads itself on a code change): show the tab that was open; tabs added later via want
  const a = sessionStorage.getItem('active');
  if (a && $(`.tab.fixed[data-id="${a}"]`)) show(a); else { show(BOARDS[0].id); if (a) want = a; }
}
updateHealth(); loadPanel();
