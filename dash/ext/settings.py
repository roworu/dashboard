"""Settings: a fixed tab with every page setting, one section per extension (hooks.settings in the page JS).
Each change applies at once and is kept in the browser (localStorage)."""

PAGE = {
    "id": "settings",
    "icon": "sliders",
    "label": "Settings",
    "html": "<div class=sethead><h2>Settings</h2><p class=meta>Changes apply at once and are kept in this browser.</p></div><div id=setpage></div>",
}
