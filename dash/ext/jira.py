"""Jira: your open issues and the ones named in open notes and tasks; issue keys in any text become links."""

import base64
import json
import os
import re
import urllib.parse
import urllib.request

from dash.core import ROOT, Source, cached, clean, conf, esc

CONF = conf(__name__)
JIRA = CONF.get("site", "").rstrip("/")
KEY = CONF.get("project", "[A-Z][A-Z0-9]+")  # issue keys look like <project>-<n>
JIRA_CONF = ROOT / CONF.get("env_file", ".secrets/jira.env")  # JIRA_EMAIL / JIRA_API_TOKEN, mode 600; never in a repo
SCAN_DIRS = CONF.get("scan_dirs", [".dashboard/tasks/open", ".dashboard/docs", ".dashboard/repos/*/tasks/open", ".dashboard/repos/*/docs"])  # where to look for mentioned keys


def linkify(s: str) -> str:
    """Issue keys become links to Jira (only with a site set)."""
    if not JIRA:
        return s
    return re.sub(rf"(?<![\w/-])({KEY}-\d+)", rf'<a href="{JIRA}/browse/\1" target=_blank>\1</a>', s)


def jira_auth() -> str | None:
    """Basic auth value from JIRA_EMAIL/JIRA_API_TOKEN in the env or in JIRA_CONF."""
    conf = dict(os.environ)
    if JIRA_CONF.is_file():
        for line in JIRA_CONF.read_text().splitlines():
            k, _, v = line.partition("=")
            conf.setdefault(k.strip(), v.strip().strip("'\""))
    email, token = conf.get("JIRA_EMAIL"), conf.get("JIRA_API_TOKEN")
    return (
        base64.b64encode(f"{email}:{token}".encode()).decode()
        if email and token
        else None
    )


def jira_search(auth: str, jql: str) -> list[dict]:
    """Issues matching a JQL query (Jira Cloud REST v3)."""
    q = urllib.parse.urlencode(
        {"jql": jql, "fields": "summary,status,assignee,updated", "maxResults": 100}
    )
    req = urllib.request.Request(
        f"{JIRA}/rest/api/3/search/jql?{q}",
        headers={"Authorization": f"Basic {auth}", "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)["issues"]


def jira_table(issues: list[dict]) -> str:
    """Issues as a table with key, title, status, assignee, updated."""
    rows = []
    for i in issues:
        f = i["fields"]
        st = f["status"]
        who = (f.get("assignee") or {}).get("displayName", "—")
        rows.append(
            f"<tr><td><a href='{JIRA}/browse/{i['key']}' target=_blank>{i['key']}</a></td><td>{esc(f['summary'])}</td>"
            f"<td><span class='badge s-{st['statusCategory']['key']}'>{esc(st['name'])}</span></td>"
            f"<td class=meta>{esc(who)}<br>{f['updated'][:10]}</td></tr>"
        )
    return f"<table>{''.join(rows) or '<tr><td>none</td></tr>'}</table>"


def jira_html() -> str:
    """My open Jira issues and the ones mentioned in open notes and tasks."""
    if not JIRA:
        return "<p class=meta>Set <code>site</code> (and <code>project</code>) under <code>[jira]</code> in <code>.dashboard/config.toml</code>.</p>"
    text = " ".join(
        clean(f.read_text(errors="replace"))
        for d in SCAN_DIRS
        for f in ROOT.glob(f"{d}/*.md")
    )
    keys = sorted(set(re.findall(rf"\b{KEY}-\d+\b", text)), key=lambda k: (k.split("-")[0], int(k.split("-")[1])))
    auth = jira_auth()
    if not auth:
        pills = " ".join(
            f'<a class=pill href="{JIRA}/browse/{k}" target=_blank>{k}</a>'
            for k in keys
        )
        return (
            f"<p>{pills}</p><p class=meta>To show titles and status, create an API token at "
            "<a href='https://id.atlassian.com/manage-profile/security/api-tokens' target=_blank>id.atlassian.com</a> "
            f"and put <code>JIRA_EMAIL=...</code> and <code>JIRA_API_TOKEN=...</code> in <code>{JIRA_CONF}</code> "
            "(<code>chmod 600</code>), then restart the dashboard.</p>"
        )
    try:
        mine = jira_search(
            auth,
            "assignee = currentUser() AND statusCategory != Done ORDER BY updated DESC",
        )
        noted = (
            jira_search(auth, f"key in ({','.join(keys)}) ORDER BY updated DESC")
            if keys
            else []
        )
    except Exception as e:  # noqa: BLE001 (any HTTP/JSON error is shown on the page)
        return f"<p class=err>Jira: {esc(e)}</p>"
    return (
        f"<h4>Assigned to me, not done ({len(mine)})</h4>{jira_table(mine)}"
        f"<h4>Mentioned in open notes and tasks ({len(noted)})</h4>{jira_table(noted)}"
    )


SOURCES = {"jira": Source("Jira", lambda o: {"html": cached("jira", jira_html, o["fresh"])}, "html", "dash", 5, 5, every=300, order=30,
                         about="your open issues and the ones your notes mention")}
CSS = """
.pill{display:inline-block;padding:2px 8px;margin:2px;background:#eef2ff;border-radius:10px;text-decoration:none}
.s-new{background:#e5e7eb}.s-indeterminate{background:#dbeafe;color:#1e40af}.s-done{background:#dcfce7;color:#166534}
@media (prefers-color-scheme:dark){
.pill{background:#1c2350;border-color:#2b3570}
.s-done{background:#12351f;color:#86efac}.s-new{background:#29292c}.s-indeterminate{background:#172c4d;color:#93c5fd}
}"""
