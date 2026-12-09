"""Links block: a list of sites with their saved favicons (vendor/icons), from dashboard.toml [[links.items]]."""

from dash.core import Source, conf

LINKS = [(x.get("icon", ""), x["name"], x["url"], x.get("note", "")) for x in conf(__name__).get("items", [])]


def links() -> dict:
    """Links for the panel (web/links.js draws them)."""
    return {"items": [{"icon": i, "name": n, "url": u, "note": d} for i, n, u, d in LINKS]}


SOURCES = {"links": Source(lambda o: links(), every=3600)}
STATIC = {f"icons/{i}": "image/png" if i.endswith(".png") else "image/x-icon" for i, *_ in LINKS if i}
