"""Page frame: base CSS, header, tab bar, block layout, and the JS hook registry the extensions' JS uses."""

import json
import re
import urllib.parse

from dash import boards, core


# Small icons as CSS masks (Lucide-style 24px strokes); they take the text color. Use <i class="i i-NAME"></i>.
GLYPHS = {
    "spark": "M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9zM19 16l.8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8z",
    "down": "M12 4v15M18 13l-6 6-6-6",
    "check": "M20 6L9 17l-5-5",
    "undo": "M3 7v6h6M21 17a9 9 0 0 0-15-6.7L3 13",
    "edit": "M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z",
    "lock": "M5 11h14v10H5zM8 11V7a4 4 0 0 1 8 0v4",
    "refresh": "M21 12a9 9 0 1 1-2.6-6.4L21 8M21 3v5h-5",
    "msg": "M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z",
    "chev": "M9 18l6-6-6-6",
    "down2": "M6 9l6 6 6-6",
    "expand": "M7 15l5 5 5-5M7 9l5-5 5 5",
    "collapse": "M7 20l5-5 5 5M7 4l5 5 5-5",
    "code": "M16 18l6-6-6-6M8 6l-6 6 6 6",
    "grip": "M9 5h.01M9 12h.01M9 19h.01M15 5h.01M15 12h.01M15 19h.01",
    "more": "M5 12h.01M12 12h.01M19 12h.01",
    "x": "M18 6L6 18M6 6l12 12",
    "plus": "M12 5v14M5 12h14",
}
# Header and page icons (inline SVG paths).
ICONS = {
    "spark": "M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9zM19 16l.8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8z",
    "term": "M4 17l6-6-6-6M12 19h8",
    "panel": "M3 4h18v16H3zM9 4v16",
    "refresh": "M21 12a9 9 0 1 1-2.6-6.4L21 8M21 3v5h-5",
    "activity": "M22 12h-4l-3 9L9 3l-3 9H2",
    "sliders": "M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6",
    "layout": "M3 3h7v9H3zM14 3h7v5h-7zM14 12h7v9h-7zM3 16h7v5H3z",
    "power": "M18.4 6.6a9 9 0 1 1-12.8 0M12 2v10",
    "code": "M16 18l6-6-6-6M8 6l-6 6 6 6",
    "help": "M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20zM9.1 9a3 3 0 0 1 5.8 1c0 2-3 3-3 3M12 17h.01",
}


def glyph_css(glyphs: dict) -> str:
    """CSS mask classes .i-<name> for the glyphs."""
    return "".join(
        ".i-%s{--i:url(\"data:image/svg+xml,%s\")}" % (k, urllib.parse.quote(
            "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' "
            f"stroke-width='{3 if k in ('grip', 'more') else 2}' stroke-linecap='round' stroke-linejoin='round'><path d='{d}'/></svg>"))
        for k, d in glyphs.items()
    )


def web(name: str) -> str:
    """A page file (CSS or JS) from the first of core.WEB_DIRS that has it, or ''."""
    f = next((d / name for d in core.WEB_DIRS if (d / name).is_file()), None)
    return f.read_text() if f else ""


def icon(name: str) -> str:
    """Inline SVG icon for a fixed tab."""
    return f"<svg class=ficon viewBox='0 0 24 24'><path d='{ICONS.get(name, ICONS['layout'])}'/></svg>"


# One neutral scale for every theme: the CSS's slate and gray shades become --n50..--n900 (Tailwind steps). Dark is
# zinc (gray, not blue); light (body.white) is warm stone, so a light color never clashes with another. White backgrounds are --surface.
NEUTRALS = dict.fromkeys(["f8fafc", "f9fafb", "f6f8fa"], 50) | dict.fromkeys(["f1f5f9", "f3f4f6", "f4f5f7"], 100) \
    | dict.fromkeys(["e2e8f0", "e5e7eb", "e6e6e6"], 200) | dict.fromkeys(["cbd5e1", "d1d5db", "d0d7de"], 300) \
    | dict.fromkeys(["94a3b8", "9ca3af"], 400) | dict.fromkeys(["64748b", "6b7280"], 500) | dict.fromkeys(["475569", "4b5563"], 600) \
    | dict.fromkeys(["334155", "374151"], 700) | dict.fromkeys(["1e293b", "1f2937"], 800) | dict.fromkeys(["0f172a", "111827"], 900)
PALETTE = """:root{--n50:#fafafa;--n100:#f4f4f5;--n200:#e4e4e7;--n300:#d4d4d8;--n400:#a1a1aa;--n500:#71717a;--n600:#52525b;--n700:#3f3f46;
--n800:#27272a;--n900:#18181b;--surface:#fff}
body.white{--n50:#fafaf9;--n100:#f5f5f4;--n200:#e7e5e4;--n300:#d6d3d1;--n400:#a8a29e;--n500:#78716c;--n600:#57534e;--n700:#44403c;
--n800:#292524;--n900:#1c1917;--surface:#fdfdfc}
"""


def neutral_vars(css: str) -> str:
    """Slate and gray hex colors to the neutral variables, white backgrounds to --surface (8-digit hex with alpha stays)."""
    css = re.sub(r"#([0-9a-fA-F]{6})(?![0-9a-fA-F])", lambda m: f"var(--n{NEUTRALS[m[1].lower()]})" if m[1].lower() in NEUTRALS else m[0], css)
    return re.sub(r"background:#fff(?:fff)?(?![0-9a-fA-F])", "background:var(--surface)", css)


def scale_fonts(css: str) -> str:
    """Every px font size times --fs, the page's text size (Settings); terminals size their own text."""
    return re.sub(r"(font(?:-size)?:(?:[^;{}]*?\s)?)(\d+(?:\.\d+)?)px", r"\1calc(\2px*var(--fs))", css)


def hbtn(icon: str, label: str, title: str, attrs: str = "", cls: str = "") -> str:
    """Header button: icon plus a label that hides when the header is narrow."""
    return (
        f"<button class='hbtn {cls}' title='{title}' {attrs}><svg viewBox='0 0 24 24'><path d='{ICONS[icon]}'/></svg>"
        f"<span class=lbl>{label}</span></button>"
    )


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


def shell_html(base: str = "") -> str:
    """The page: header, tab bar, Dashboard blocks, extension pages, scripts; base = the hub's /<slug> prefix, or ''."""
    exts = core.EXTS
    for m in exts:
        ICONS.update(getattr(m, "ICONS", {}))
    glyphs = GLYPHS | {k: v for m in exts for k, v in getattr(m, "GLYPHS", {}).items()}
    names = [core.short(m) for m in exts]
    css = PALETTE + scale_fonts(neutral_vars(web("page.css") + glyph_css(glyphs) + "".join(web(f"{n}.css") for n in names)))
    js = "".join(getattr(m, "JS", "") + web(f"{n}.js") for m, n in zip(exts, names))
    assets = ["gridstack.min.css", "gridstack-all.js", *(a for m in exts for a in getattr(m, "ASSETS", []))]
    pages = [m.PAGE for m in exts if hasattr(m, "PAGE")]
    bl = boards.load()
    help_rows = [r for m in exts for r in getattr(m, "HELP", [])]
    fixed = [(p["id"], p["icon"], p["label"]) for p in pages if p.get("first")] + [(b["id"], b.get("icon") or "layout", b["title"]) for b in bl] \
        + [(p["id"], p["icon"], p["label"]) for p in pages if not p.get("first")]
    nav = "".join(
        f"<button class='tab fixed{' active' if pid == bl[0]["id"] else ''}{' lastfixed' if i == len(fixed) - 1 else ''}' data-id={pid} title='{core.esc(label)}'>"
        + icon(ic) + core.esc(label) + "</button>"
        for i, (pid, ic, label) in enumerate(fixed)
    )
    ag = core.agent()
    agents = {k: {"label": a.label, "commands": list(a.commands), "icon": a.icon, "color": a.color} for k, a in core.AGENTS.items()}
    consts = {"ROOT": str(core.ROOT), "HUB": core.hub.HUB_PORT, "BASE": base, "TOKEN": core.TOKEN, "BUILD": core.BUILD, "WEB": core.WEB, "BOARDS": bl, "SOURCES": boards.catalog(),
              "DEFAULT_BOARDS": boards.defaults(), "EXT": [core.short(m) for m in exts], "HELP": help_rows,
              "AGENTS": agents, "AGENT": ag and {"name": ag.name, "label": ag.label}}
    return (
        f"<!doctype html><html><head><meta charset=utf-8><title>{core.esc(core.NAME)}</title>"
        + "<script>" + PREFIX_JS.replace("__BASE__", json.dumps(base)) + "</script>"
        + "".join(f"<link rel=stylesheet href={base}/vendor/{a}>" for a in assets if a.endswith(".css"))
        + f"<style>{css}</style></head><body>"
        "<header><div id=hleft>" + hbtn("panel", "Fold", "fold the tab bar to icons, or unfold it (drag its edge narrow to fold too)", "id=tabfold onclick='foldTabs()'", "ghost") + "<button id=health class=health onclick='goHealth()' title='loading…'><span class=hdot></span><span class=hcount></span></button>"
        f"<button id=wsname onclick='wsMenu(event)' title='{core.esc(str(core.ROOT))}: switch, open or stop dashboards'>{core.esc(core.NAME)}</button>"
        "</div>"
        f"<nav id=tabs>{nav}</nav><span class=grow></span>"
        + "".join(f() for f in core.hook("header"))
        + "<span class=grow></span>"
        + "".join(f() for f in core.hook("tools"))
        + hbtn("layout", "Board", "add panels; new, rename, reset or delete boards", "id=boardbtn onclick='boardMenu(event)'", "ghost")
        + hbtn("refresh", "Refresh", "refresh every panel, skipping caches", "id=refbtn onclick='refreshAll()'", "ghost")
        + hbtn("help", "Help", "keys and help", "onclick='showHelp()'", "ghost")
        + f"<button id=dver onclick=\"post('/update').then(handle)\" title='dashboard version: click to pull updates'>{core.esc(core.version())}</button>"
        + "</header><div id=toasts></div><div id=tabmenu hidden></div><div id=vgrip title='drag to resize'></div>"
        + "".join(f"<main id={b['id']} class=board{' hidden' if i else ''}><div class=grid-stack></div></main>" for i, b in enumerate(bl))
        + "".join(f"<main id={p['id']} hidden>{p['html']}</main>" for p in pages)
        + "<div id=terms></div>"
        + "".join(f"<script src={base}/vendor/{a}></script>" for a in assets if a.endswith(".js"))
        + "<script>" + "".join(f"let {k} = {json.dumps(v)};".replace("</", "<\\/") for k, v in consts.items())
        + web("page.js") + web("board.js") + js + web("end.js") + "</script></body></html>"
    )
