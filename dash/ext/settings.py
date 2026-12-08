"""Settings: a fixed tab with every page setting, one section per extension (hooks.settings in the page JS).
Each change applies at once and is kept in the browser (localStorage)."""

PAGE = {
    "id": "settings",
    "icon": "sliders",
    "label": "Settings",
    "html": "<div class=sethead><h2>Settings</h2><p class=meta>Changes apply at once and are kept in this browser.</p></div><div id=setpage></div>",
}

CSS = """
main#settings:not([hidden]){padding:24px 28px 40px;height:calc(100vh - var(--hh));box-sizing:border-box;overflow:auto}
.sethead,#setpage{max-width:760px;margin:0 auto}.sethead h2{margin:0;font-size:20px;font-weight:600}.sethead p{margin:4px 0 18px}
#setpage{display:flex;flex-direction:column;gap:16px}
.setsec{background:var(--pbg,#fff);border:1px solid #e2e8f0;border-radius:14px;padding:0;overflow:hidden}
.setsec>.seth{padding:14px 20px 10px}.setsec h3{margin:0;font-size:14px;font-weight:600}.setsec>.seth p{margin:2px 0 0}
.setsec>div:last-child{padding:0 20px 8px}
.setsec label{display:flex;justify-content:space-between;align-items:center;gap:16px;min-height:36px;padding:7px 0;border-top:1px solid #f1f5f9}
.setsec label>span{display:flex;flex-direction:column}.setsec label small{font-size:11.5px}
.setsec select,.setsec input:not([type=checkbox]):not([type=range]){width:230px;height:32px;box-sizing:border-box;padding:0 10px;border:1px solid #e2e8f0;border-radius:8px;font:inherit;font-size:13px;background:inherit;color:inherit}
.setsec input[type=range]{width:230px;accent-color:#6366f1}
.setsec input[type=checkbox]{appearance:none;width:36px;height:20px;border-radius:999px;background:#cbd5e1;position:relative;cursor:pointer;transition:background .15s;margin:0;flex:none}
.setsec input[type=checkbox]::after{content:'';position:absolute;top:2px;left:2px;width:16px;height:16px;border-radius:50%;background:#fff;box-shadow:0 1px 2px #0003;transition:transform .15s}
.setsec input[type=checkbox]:checked{background:#6366f1}.setsec input[type=checkbox]:checked::after{transform:translateX(16px)}
.setsec>div:last-child>p{margin:10px 0}
body.white .setsec label{border-color:var(--n200)}body.white .setsec :is(select,input:not([type=checkbox]):not([type=range])){border-color:var(--n200);background:var(--surface)}
@media (prefers-color-scheme:dark){.setsec{border-color:#243049}.setsec label{border-color:#1f2a3d}
.setsec select,.setsec input:not([type=checkbox]):not([type=range]){border-color:#2b3954;background:#182133}.setsec input[type=checkbox]{background:#334155}}
"""

JS = r"""
hooks.show.push(id => {  // drawn on every visit, so it shows the current values
  if (id !== 'settings') return;
  $('#setpage').replaceChildren(...hooks.settings.map(s => {
    const sec = document.createElement('section'); sec.className = 'setsec';
    sec.innerHTML = `<div class=seth><h3>${esc(s.title)}</h3>${s.about ? `<p class=meta>${esc(s.about)}</p>` : ''}</div><div></div>`;
    s.render(sec.lastChild); return sec;
  }));
});
"""
