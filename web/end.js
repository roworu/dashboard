// After every extension: first view, bar, theme.
VIEWS.sort((a, b) => a.order - b.order);
if (!viewOf(view) && !view.includes(':')) view = VIEWS[0].id;
applyTheme(); bar();
for (const v of VIEWS) if (v.src) fetch('/data?src=' + v.src);  // warm the server's cache: the first PRs load takes seconds
if (TABS[view] || view.includes(':')) $('#view').hidden = true;  // a tab: shown when it arrives (terminals.js)
else { $('#view').dataset.v = view; draw(); }
