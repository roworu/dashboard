"""Links view: sites from the config ([links] items, with favicons from vendor/icons or ~/.config/dashboard/icons) and
ones added in the page, kept in links.json in the store."""

import json
from pathlib import Path

from dash.core import Source, conf, store, toast

LINKS = [(x.get("icon", ""), x["name"], x["url"], x.get("note", "")) for x in conf(__name__).get("items", [])]


def own_file() -> Path:
    """The links added in the page: links.json in the store."""
    return Path(store()).expanduser() / "links.json"


def own() -> list[dict]:
    """The links added in the page: [{name, url, note}]."""
    try:
        return [x for x in json.loads(own_file().read_text())["items"] if isinstance(x, dict)]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def links() -> dict:
    """Links for the view (web/links.js draws them): the config's, then the page's (own: their index in links.json)."""
    return {"items": [{"icon": i, "name": n, "url": u, "note": d} for i, n, u, d in LINKS]
            + [{"icon": "", "name": x.get("name", ""), "url": x.get("url", ""), "note": x.get("note", ""), "own": k}
               for k, x in enumerate(own())],
            "file": str(own_file())}


def save(items: list[dict]) -> None:
    """Write the page's links."""
    own_file().parent.mkdir(parents=True, exist_ok=True)
    own_file().write_text(json.dumps({"items": items}, indent=2) + "\n")


def add(q: dict) -> dict:
    """Add a link from the page."""
    name, url, note = (str(q.get(k, "")).strip() for k in ("name", "url", "note"))
    if not url.startswith(("http://", "https://")):
        return toast("err", "Link not added", "the address starts with http:// or https://")
    save([*own(), {"name": name or url.split("//", 1)[1].split("/", 1)[0], "url": url, "note": note}])
    return {}


def remove(q: dict) -> dict:
    """Remove a link added in the page (by its index)."""
    items, k = own(), int(q.get("own", -1))
    if not 0 <= k < len(items):
        return toast("err", "No such link")
    save(items[:k] + items[k + 1:])
    return {}


SOURCES = {"links": Source(lambda o: links(), every=3600)}
POST = {"/links/add": add, "/links/remove": remove}
STATIC = {f"icons/{i}": "image/png" if i.endswith(".png") else "image/x-icon" for i, *_ in LINKS if i}
