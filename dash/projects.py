"""Projects: the folders the dashboard shows, each with its tabs, tasks, pages, repos and editors.

The list is ~/.config/dashboard/projects.json: {"projects": [{"path", "slug", "open"}]}. The open ones are
core.PROJECTS (slug -> folder). Opening one runs the extensions' project_open(slug) (move old data to the store, attach its tabs,
find its editors); closing one runs project_close(slug), which ends its tabs and editors; removing one also drops it
from the list. The slug is fixed when a folder is added, so its tmux socket and store folder stay the same."""

import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import urllib.parse
from pathlib import Path

from dash import core

LIST = core.CONFIG_DIR / "projects.json"
OLD = core.CONFIG_DIR / "workspaces.json"  # the hub's list before projects: every entry becomes an open project
OLD_STATE = (".dashboard", "state.json")  # page settings were kept per workspace: the first one found is taken over
_ver = {"n": 0}  # changes of the list; event streams send it again on a change


def load() -> list[dict]:
    """Known projects: path, slug and whether it is open."""
    try:
        return json.loads(LIST.read_text())["projects"]
    except (OSError, ValueError, KeyError):
        return []


def save(ps: list[dict]) -> None:
    """Write the list."""
    LIST.parent.mkdir(parents=True, exist_ok=True)
    LIST.write_text(json.dumps({"projects": ps}, indent=2) + "\n")


def new_slug(folder: Path, ps: list[dict]) -> str:
    """The folder name as a slug; -2, -3, ... when another project has it."""
    base, n, used = core.slug_of(folder), 1, {p["slug"] for p in ps}
    slug = base
    while slug in used:
        n += 1
        slug = f"{base}-{n}"
    return slug


def migrate() -> None:
    """Take over the hub's workspace list and the first workspace's page settings, once."""
    if LIST.exists() or not OLD.exists():
        return
    try:
        old = [w["path"] for w in json.loads(OLD.read_text())["workspaces"]]
    except (OSError, ValueError, KeyError, TypeError):
        old = []
    ps: list[dict] = []
    for path in old:
        ps.append({"path": path, "slug": new_slug(Path(path), ps), "open": True})
        st = Path(path).joinpath(*OLD_STATE)
        if core.STATE_FILE.exists() or not st.is_file():
            continue
        try:
            d = json.loads(st.read_text())
        except (OSError, ValueError):
            continue
        for k in ("agent", "mcp_off", "pr_hidden"):  # tab ids ("side") were per workspace
            if k in d:
                core.set_setting(k, d[k])
    save(ps)


def listing(_q: dict | None = None) -> list[dict]:
    """Known projects, in order: slug, name, path, short path, open, and whether the folder exists."""
    home = str(Path.home())
    return [{"slug": p["slug"], "name": Path(p["path"]).name, "path": p["path"], "open": p["slug"] in core.PROJECTS,
             "short": "~" + p["path"][len(home):] if p["path"].startswith(home) else p["path"],
             "exists": Path(p["path"]).is_dir()} for p in load()]


def changed() -> None:
    """Tell the pages the list changed."""
    with core.COND:
        _ver["n"] += 1
        core.bump()


def run_hooks(name: str, slug: str) -> None:
    """project_open or project_close of every extension; one failing must not stop the rest."""
    for f in core.hook(name):
        try:
            f(slug)
        except Exception as e:  # noqa: BLE001
            print(f"{name} {slug}: {e!r}", flush=True)


def open_project(q: dict) -> dict:
    """Add a folder (or a known project by slug) and open it."""
    ps = load()
    if q.get("slug"):
        p = next((x for x in ps if x["slug"] == q["slug"]), None)
        if not p:
            return core.toast("err", f"unknown project: {q['slug']}")
    else:
        path = str(Path(os.path.expanduser(str(q.get("path", "")).strip())).resolve())
        p = next((x for x in ps if x["path"] == path), None)
        if not p:
            p = {"path": path, "slug": new_slug(Path(path), ps), "open": True}
            ps.append(p)
    if not Path(p["path"]).is_dir():
        return core.toast("err", "No such folder", p["path"])
    p["open"] = True
    save(ps)
    if p["slug"] not in core.PROJECTS:
        core.PROJECTS[p["slug"]] = Path(p["path"])
        run_hooks("project_open", p["slug"])
        changed()
    return {"project": p["slug"]}


def close_project(q: dict, keep: bool = True) -> dict:
    """End a project's tabs and editors and hide it; keep=False also drops it from the list."""
    slug = str(q.get("slug", ""))
    ps = load()
    if not any(p["slug"] == slug for p in ps):
        return core.toast("err", f"unknown project: {slug}")
    if slug in core.PROJECTS:
        run_hooks("project_close", slug)
        core.PROJECTS.pop(slug, None)
        core.HOMES.pop(slug, None)
    save([p | {"open": False} if p["slug"] == slug else p for p in ps if keep or p["slug"] != slug])
    changed()
    return core.toast("ok", f"{'Closed' if keep else 'Removed'} {slug}", "Its tabs and editors are stopped.")


def start(folder: str = "") -> None:
    """At server start: take over the old list, add the folder given, open every open project."""
    migrate()
    if folder:
        res = open_project({"path": folder})
        if "toast" in res:
            print(res["toast"]["title"], res["toast"]["body"], flush=True)
    for p in load():
        if p["open"] and p["slug"] not in core.PROJECTS and Path(p["path"]).is_dir():
            core.PROJECTS[p["slug"]] = Path(p["path"])
            run_hooks("project_open", p["slug"])


def sse(client: dict) -> list[tuple[str, list]]:
    """The project list when it changed for this page; COND held."""
    if client.get("projects") == _ver["n"]:
        return []
    client["projects"] = _ver["n"]
    return [("projects", listing())]


core.GET["/projects"] = listing
def portal_pick() -> str | None:
    """A folder from the desktop's file chooser portal (xdg-desktop-portal, over gdbus); "" if cancelled, None if none answers."""
    token = "dash" + secrets.token_hex(4)
    mon = subprocess.Popen(["gdbus", "monitor", "--session", "--dest", "org.freedesktop.portal.Desktop"],
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, text=True)
    try:
        mon.stdout.readline()  # "Monitoring signals ...": it listens, so the answer cannot be missed
        r = subprocess.run(["gdbus", "call", "--session", "--dest", "org.freedesktop.portal.Desktop",
                            "--object-path", "/org/freedesktop/portal/desktop", "--method", "org.freedesktop.portal.FileChooser.OpenFile",
                            "", "Open project", f"{{'directory': <true>, 'handle_token': <'{token}'>}}"],
                           capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL)
        handle = re.search(r"'(/[^']+)'", r.stdout)
        if r.returncode or not handle:
            return None
        for line in mon.stdout:  # "<handle>: org.freedesktop.portal.Request.Response (uint32 0, {'uris': <['file:///x']>, ...})"
            if line.startswith(handle[1] + ":") and ".Response" in line:
                m = re.search(r"'uris': <\['file://([^']+)'", line)
                return urllib.parse.unquote(m[1]) if m else ""
        return None
    except (OSError, subprocess.TimeoutExpired):
        return None
    finally:
        mon.kill()


def pick_folder() -> str | None:
    """A folder chosen in the system's folder picker; "" if cancelled, None if there is no picker."""
    if sys.platform == "darwin":
        cmd = ["osascript", "-e", 'POSIX path of (choose folder with prompt "Open project")']
    elif shutil.which("zenity"):
        cmd = ["zenity", "--file-selection", "--directory", "--title=Open project"]
    elif shutil.which("kdialog"):
        cmd = ["kdialog", "--title", "Open project", "--getexistingdirectory", str(Path.home())]
    else:
        return portal_pick() if shutil.which("gdbus") else None
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    except OSError:
        return None
    return p.stdout.strip() if p.returncode == 0 else ""


def pick_project(_q: dict) -> dict:
    """Open the folder chosen in the system's folder picker as a project (or reopen it); nopicker: the page asks for a path."""
    path = pick_folder()
    if path is None:
        return {"nopicker": True}
    return open_project({"path": path}) if path else {}


core.POST.update({
    "/projects/pick": pick_project,
    "/projects/open": open_project,
    "/projects/close": close_project,
    "/projects/remove": lambda q: close_project(q, keep=False),
})
