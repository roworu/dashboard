"""The page: web/index.html filled with the vendor assets, page constants and the extensions' files."""

import json
import re

from dash import core


def consts() -> dict:
    """The page constants (web/API.md), written as `let` globals before the page JS."""
    from dash import projects

    ag = core.agent()
    agents = {k: {"label": a.label, "commands": list(a.commands), "icon": a.icon, "color": a.color} for k, a in core.AGENTS.items()}
    return {"PROJECTS": projects.listing(), "VERSION": core.version(), "TIMING": core.conf("timing"), "TOKEN": core.TOKEN,
            "BUILD": core.BUILD, "WEB": core.WEB, "EXT": [core.short(m) for m in core.EXTS],
            "HELP": [r for m in core.EXTS for r in getattr(m, "HELP", [])], "AGENTS": agents, "AGENT": ag and {"name": ag.name, "label": ag.label}}


def consts_js() -> str:
    """The page constants as JS."""
    return "".join(f"let {k} = {json.dumps(v)};".replace("</", "<\\/") for k, v in consts().items())


def web(name: str) -> str:
    """A page file from the first of core.WEB_DIRS that has it ([ui] dir, then web/), or ''."""
    f = next((d / name for d in core.WEB_DIRS if (d / name).is_file()), None)
    return f.read_text() if f else ""


def shell_html() -> str:
    """The page from index.html. {{head}} = vendor assets and constants; {{ext.css}}, {{ext.js}} = the enabled
    extensions' <name>.css / .js; {{<file>}} = that page file."""
    assets = [a for m in core.EXTS for a in getattr(m, "ASSETS", [])]
    head = ("".join(f"<link rel=stylesheet href=/vendor/{a}>" for a in assets if a.endswith(".css"))
            + "".join(f"<script src=/vendor/{a}></script>" for a in assets if a.endswith(".js"))
            + "<script>" + consts_js() + "</script>")
    names = [core.short(m) for m in core.EXTS]

    def fill(m: re.Match) -> str:
        """{{head}}, {{ext.css}} / {{ext.js}} (the enabled extensions' files, in order) or one page file."""
        if m[1] == "head":
            return head
        files = [f"{n}.{m[1][4:]}" for n in names] if m[1] in ("ext.css", "ext.js") else [m[1]]
        return "".join(web(f) for f in files)

    return re.sub(r"\{\{([\w.-]+)\}\}", fill, web("index.html"))
