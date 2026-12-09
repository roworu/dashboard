"""Boards: fixed tabs that hold a grid of panels, like Grafana dashboards. A panel shows one data source
(core.Source, declared by extensions in SOURCES) with a visualization and its own options.

Saved in <workspace>/.dashboard/boards.json (not a code file, so saving does not restart the server):
{"boards": [{"id", "title", "icon", "panels": [{"id", "src", "title", "viz", "every", "x", "y", "w", "h", "opts"}]}]}
Without the file, the defaults below hold every source whose `board` names them."""

import json
import re

from dash.core import SOURCES, WS_DIR, toast

FILE = WS_DIR / "boards.json"
DEFAULTS = [("dash", "Dashboard", "layout")]


def default_panels(board: str) -> list[dict]:
    """The panels a default board starts with; no x/y, so the grid places them in order."""
    return [
        {"id": src.replace(".", "-"), "src": src, "w": s.w, "h": s.h, "opts": {}}
        for src, s in sorted(SOURCES.items(), key=lambda kv: kv[1].order)
        if s.board == board
    ]


def defaults() -> list[dict]:
    """Default boards."""
    return [
        {"id": i, "title": t, "icon": ic, "panels": default_panels(i)}
        for i, t, ic in DEFAULTS
    ]


RENAMED = {"claude.mcp": "ai.mcp"}  # sources that moved: saved panels follow them


def load() -> list[dict]:
    """Saved boards, else the defaults."""
    try:
        boards = json.loads(FILE.read_text())["boards"]
        for p in (p for b in boards for p in b["panels"]) if valid(boards) else ():
            p["src"] = RENAMED.get(p["src"], p["src"])
        return boards if valid(boards) else defaults()
    except (OSError, ValueError, KeyError, TypeError):
        return defaults()


def valid(boards: object) -> bool:
    """Boards have the expected shape: ids that are safe as element ids, panels with a source."""
    ok_id = lambda x: isinstance(x, str) and re.fullmatch(r"[a-z][\w-]{0,40}", x)
    return (
        isinstance(boards, list)
        and bool(boards)
        and all(
            isinstance(b, dict)
            and ok_id(b.get("id"))
            and isinstance(b.get("title"), str)
            and isinstance(b.get("panels"), list)
            and all(
                isinstance(p, dict)
                and ok_id(p.get("id"))
                and isinstance(p.get("src"), str)
                for p in b["panels"]
            )
            for b in boards
        )
        and len({b["id"] for b in boards}) == len(boards)
    )


def save(boards: object) -> dict:
    """Write the boards from the page."""
    if not valid(boards):
        return toast("err", "Boards not saved", "unexpected shape")
    FILE.parent.mkdir(exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps({"boards": boards}, indent=1) + "\n")
    tmp.replace(FILE)
    return {}


def catalog() -> dict:
    """Sources for the page: what the Add panel list and the panel editor need."""
    return {
        k: {
            "title": s.title,
            "viz": s.viz,
            "w": s.w,
            "h": s.h,
            "every": s.every,
            "options": s.options,
            "about": s.about,
            "single": s.single,
            "group": k.split(".")[0],
        }
        for k, s in SOURCES.items()
    }


def data(q: dict) -> dict:
    """GET /data?src=<id>&opts=<json>[&fresh=1]."""
    from dash.core import source_data

    try:
        opts = json.loads(q.get("opts", ["{}"])[0])
    except ValueError:
        opts = {}
    return source_data(q.get("src", [""])[0], opts if isinstance(opts, dict) else {}, "fresh" in q)


GET = {"/data": data}
POST = {"/boards/save": lambda q: save(q.get("boards"))}
