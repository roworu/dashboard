"""The page: web/index.html filled with the prefix script, vendor assets, page constants and the extensions' files."""

import json
import re

from dash import core

# Behind the hub the page lives at /<slug>/ while its code uses absolute paths (/api/..., /vendor/...): this runs first
# and adds the prefix to fetch, EventSource and src/href/action attributes. Browser storage is shared by every page on
# the hub, so keys get the prefix too (each workspace keeps its own settings, as on its own port).
PREFIX_JS = r"""(() => {
  const B = __BASE__; if (!B) return;
  const fix = u => typeof u === 'string' && /^\/(?!\/)/.test(u) && !u.startsWith(B + '/') ? B + u : u;
  const f = window.fetch; window.fetch = (u, o) => f(fix(u), o);
  const ES = window.EventSource; window.EventSource = class extends ES { constructor(u, o) { super(fix(u), o); } };
  const sp = Storage.prototype, g = sp.getItem, st = sp.setItem, rm = sp.removeItem;
  sp.getItem = function (k) { return g.call(this, B + ':' + k); };
  sp.setItem = function (k, v) { return st.call(this, B + ':' + k, v); };
  sp.removeItem = function (k) { return rm.call(this, B + ':' + k); };
  const el = n => { for (const a of ['src', 'href', 'action']) { const v = n.getAttribute(a); if (v && fix(v) !== v) n.setAttribute(a, fix(v)); } };
  new MutationObserver(ms => { for (const m of ms) {
    if (m.type === 'attributes') el(m.target);
    else for (const n of m.addedNodes) if (n.nodeType === 1) { el(n); n.querySelectorAll('[src],[href],[action]').forEach(el); }
  } }).observe(document.documentElement, {subtree: true, childList: true, attributes: true, attributeFilter: ['src', 'href', 'action']});
})();"""


def consts(base: str) -> dict:
    """The page constants (web/API.md), written as `let` globals before the page JS."""
    ag = core.agent()
    agents = {k: {"label": a.label, "commands": list(a.commands), "icon": a.icon, "color": a.color} for k, a in core.AGENTS.items()}
    return {"ROOT": str(core.ROOT), "NAME": core.NAME, "VERSION": core.version(), "HUB": core.hub.HUB_PORT, "BASE": base, "TOKEN": core.TOKEN,
            "BUILD": core.BUILD, "WEB": core.WEB, "EXT": [core.short(m) for m in core.EXTS],
            "HELP": [r for m in core.EXTS for r in getattr(m, "HELP", [])], "AGENTS": agents, "AGENT": ag and {"name": ag.name, "label": ag.label}}


def consts_js(base: str) -> str:
    """The page constants as JS."""
    return "".join(f"let {k} = {json.dumps(v)};".replace("</", "<\\/") for k, v in consts(base).items())


def web(name: str) -> str:
    """A page file from the first of core.WEB_DIRS that has it ([ui] dir, then web/), or ''."""
    f = next((d / name for d in core.WEB_DIRS if (d / name).is_file()), None)
    return f.read_text() if f else ""


def shell_html(base: str = "") -> str:
    """The page from index.html; base = the hub's /<slug> prefix, or ''. {{head}} = prefix script, vendor assets and
    constants; {{ext.css}}, {{ext.js}} = the enabled extensions' <name>.css / .js; {{<file>}} = that page file."""
    assets = [a for m in core.EXTS for a in getattr(m, "ASSETS", [])]
    head = ("<script>" + PREFIX_JS.replace("__BASE__", json.dumps(base)) + "</script>"
            + "".join(f"<link rel=stylesheet href={base}/vendor/{a}>" for a in assets if a.endswith(".css"))
            + "".join(f"<script src={base}/vendor/{a}></script>" for a in assets if a.endswith(".js"))
            + "<script>" + consts_js(base) + "</script>")
    names = [core.short(m) for m in core.EXTS]

    def fill(m: re.Match) -> str:
        """{{head}}, {{ext.css}} / {{ext.js}} (the enabled extensions' files, in order) or one page file."""
        if m[1] == "head":
            return head
        files = [f"{n}.{m[1][4:]}" for n in names] if m[1] in ("ext.css", "ext.js") else [m[1]]
        return "".join(web(f) for f in files)

    return re.sub(r"\{\{([\w.-]+)\}\}", fill, web("index.html"))
