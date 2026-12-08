"""Links block: a list of sites with their saved favicons (vendor/icons), from dashboard.toml [[links.items]]."""

from dash.core import Source, conf, esc

LINKS = [(x.get("icon", ""), x["name"], x["url"], x.get("note", "")) for x in conf(__name__).get("items", [])]


def links_html() -> str:
    """Links as a list with icons."""
    rows = "".join(
        f"<li><img class=ic src=/vendor/icons/{i} alt=''><a href='{esc(u)}' target=_blank>{esc(n)}</a><span class=meta>{esc(d)}</span></li>"
        for i, n, u, d in LINKS
    )
    return f"<ul class=links>{rows}</ul>"


SOURCES = {"links": Source("Links", lambda o: {"html": links_html()}, "html", "dash", 6, 4, every=3600, order=40, about="[[links.items]] from the config")}
STATIC = {f"icons/{i}": "image/png" if i.endswith(".png") else "image/x-icon" for i, *_ in LINKS if i}
CSS = """
ul.links{list-style:none;padding:0;margin:0}ul.links li{display:flex;gap:10px;align-items:baseline;padding:5px 2px;border-bottom:1px solid #f1f5f9}
ul.links .ic{width:16px;height:16px;align-self:center}ul.links a{font-weight:500;text-decoration:none}
@media (prefers-color-scheme:dark){ul.links li{border-color:#1f2a3d}}"""
