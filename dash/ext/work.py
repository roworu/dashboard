"""Tasks (a board: backlog, todo, doing, done) and the knowledge base (a wiki of pages and files, its own page).

Tasks are markdown files in <task_dir>/open and /done. The knowledge base is the doc folder: markdown pages that link
each other with [[page-name]], and any other files.
The workspace has its own; each repo has its own under <repo_dir>/<repo>/ (same folder names)."""

import base64
import csv
import fcntl
import json
import mimetypes
import os
import re
import shutil
import socket
import threading
import time
from pathlib import Path
from string import Template

from dash.core import (
    CHECK,
    COND,
    NAME,
    ROOT,
    RULES,
    SLUG,
    TOOLS,
    Target,
    bump,
    clean,
    conf,
    is_secret,
    render_md,
    set_setting,
    setting,
    toast,
)
from dash.ext.repos import repo_dir, repos
from dash.ext.terminals import TERMS

CONF = conf(__name__)
TASKS = CONF.get("task_dir", ".dashboard/tasks")
DOCS = CONF.get("doc_dir", ".dashboard/docs")
REPO_DIR = CONF.get("repo_dir", ".dashboard/repos")
STORE = CONF.get(
    "store", ""
)  # shared folder for every workspace's tasks and docs; "" = keep them in the workspace
# the store folder saved in Settings, machine-wide; over [work] store
SAVED = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "dashboard" / "store.json"
HOST = socket.gethostname()
LINK_DIRS = CONF.get(
    "link_dirs", ["docs"]
)  # besides the root and the item folders: where links follow a moved file
ITEM = re.compile(r"(.+)/(open|done)/[\w.-]+\.md")
WIKI = re.compile(
    r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]"
)  # [[page-name]], [[page#section]], [[page|label]]
MDLINK = re.compile(r"\]\(([^)\s]+\.md)(?:#[^)]*)?\)")  # [text](other.md)
TEXT = {
    ".md",
    ".txt",
    ".csv",
    ".tsv",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ".sql",
    ".py",
    ".sh",
    ".log",
    ".xml",
    ".html",
}
MAX_UPLOAD = 50 * 2**20
STATES = (
    "backlog",
    "todo",
    "doing",
    "done",
)  # task board columns; done = the done/ folder, the others a `status:` line in open/
PROMPTS = {
    "task": "Continue the task in `{path}`. Read it and the knowledge base pages it links, "
    "check the live status of its tickets and PRs, then work on the next unchecked item.",
    "doc": "Read the knowledge base page or file `{path}` and the pages it links to. Summarize it in a few lines, "
    "then wait for my questions.",
}
_write_lock = threading.Lock()
WATCH_EVERY = 2  # seconds between looks at the task and doc folders
_files = {"sig": frozenset(), "n": 0}  # what the folders held at the last look; n counts the changes seen
SIDE_VIEWS = ("tasks", "notes")  # what the side panel of a repo agent tab shows


def scopes() -> dict[str, str]:
    """Scope ("" = workspace, else repo name) -> task folder, relative to the root."""
    names = {p.name for p in repos()} | {
        p.name for p in (ROOT / REPO_DIR).glob("*") if p.is_dir()
    }
    return {"": TASKS} | {n: f"{REPO_DIR}/{n}/{Path(TASKS).name}" for n in sorted(names)}


def item_scope(rel: str) -> str | None:
    """Scope of a task path ("" = workspace), or None if rel is not one."""
    m = ITEM.fullmatch(rel or "")
    return next((sc for sc, d in scopes().items() if m[1] == d), None) if m else None


def item_path(rel: str) -> Path | None:
    """Path of a task or markdown page, or None if rel is not one."""
    p = ROOT / rel
    return (
        p
        if (item_scope(rel) is not None or (doc_scope(rel) is not None and rel.endswith(".md")))
        and p.is_file()
        else None
    )


def doc_dirs() -> dict[str, str]:
    """Scope ("" = workspace, else repo name) -> document folder, relative to the root."""
    return {sc: f"{REPO_DIR}/{sc}/{Path(DOCS).name}" if sc else DOCS for sc in scopes()}


def doc_scope(rel: str) -> str | None:
    """Scope of a document path inside a doc folder (no hidden parts, no ..), else None."""
    p = Path(rel)
    if (
        not rel
        or p.is_absolute()
        or any(x.startswith(".") and x not in (".dashboard",) for x in p.parts)
        or ".." in p.parts
    ):
        return None
    return next((sc for sc, d in doc_dirs().items() if rel.startswith(d + "/")), None)


def front(text: str) -> tuple[dict | None, int]:
    """Frontmatter keys and values (None if there is none) and the line where the body starts."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None, 0
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), len(lines))
    meta = {k.strip(): v.strip() for k, _, v in (l.partition(":") for l in lines[1:end])}
    return meta, end + 1 if end < len(lines) else 0  # unclosed: still read, and the whole file is the body


def page_meta(text: str) -> dict:
    """Title, one-line summary, tags, links and search text of a markdown page."""
    meta, start = front(text)
    meta = meta or {}
    body = text.splitlines()[start:]
    nocode = re.sub(
        r"```.*?```|`[^`\n]*`", "", text, flags=re.DOTALL
    )  # [[x]] inside code (e.g. mermaid) is not a link
    title = next((l[2:].strip() for l in body if l.startswith("# ")), "")
    summary = next(
        (
            l.strip()
            for l in body
            if l.strip() and not l.startswith(("#", "|", "-", "*", ">", "```", "<"))
        ),
        "",
    )
    return {
        "title": title,
        "summary": summary[:200],
        "tags": [
            t.strip() for t in meta.get("tags", "").strip("[]").split(",") if t.strip()
        ],
        "links": sorted(set(WIKI.findall(nocode)) | set(MDLINK.findall(nocode))),
        "text": clean(text).lower() if len(text) < 300_000 else "",
    }


def docs_json() -> list[dict]:
    """Every page and file of the knowledge base, workspace and repos (hidden files and folders skipped)."""
    out = []
    for sc, d in doc_dirs().items():
        base = ROOT / d
        for f in sorted(base.rglob("*")) if base.is_dir() else ():
            rel = f.relative_to(ROOT).as_posix()
            if f.is_file() and doc_scope(rel) is not None:
                st = f.stat()
                doc = {
                    "path": rel,
                    "scope": sc,
                    "name": f.relative_to(base).as_posix(),
                    "ext": f.suffix.lower(),
                    "size": st.st_size,
                    "edited": time.strftime(
                        "%Y-%m-%d %H:%M", time.localtime(st.st_mtime)
                    ),
                }
                if doc["ext"] == ".md":
                    doc |= page_meta(f.read_text(errors="replace"))
                out.append(doc)
    return out


def page_new(scope: str, title: str) -> dict:
    """Create a knowledge base page `<slug>.md` in a space's doc folder and open it in the editor."""
    title, d = title.strip(), doc_dirs().get(scope)
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:60]
    if d is None or not slug:
        return toast(
            "err", "Page not created", f"bad space or title: {scope!r} {title!r}"
        )
    rel = f"{d}/{slug}.md"
    if (ROOT / rel).exists():
        return toast("err", f"{rel} already exists")
    (ROOT / rel).parent.mkdir(parents=True, exist_ok=True)
    now = time.strftime("%Y-%m-%d %H:%M")
    (ROOT / rel).write_text(
        f"---\ntags: []\ncreated: {now}\nedited: {now}\n---\n# {title}\n\nOne line: what this page is about.\n"
    )
    return {"docs": True, "open": rel, "edit": True}


def doc_view(rel: str) -> dict:
    """What the reader shows for a document: rendered markdown, text, or how to embed the raw file."""
    if doc_scope(rel) is None or not (p := ROOT / rel).is_file():
        return {"error": f"unknown document: {rel}"}
    ext = p.suffix.lower()
    if ext in TEXT and p.stat().st_size < 2 * 2**20:
        text = p.read_text(errors="replace")
        lines = text.splitlines()
        secret = any(is_secret(l) for l in lines)
        if (
            ext == ".md"
        ):  # frontmatter is shown as tags and dates, not as text; line numbers stay (checkboxes)
            start = front(text)[1]
            return {
                "html": render_md(list(enumerate(lines))[start:]),
                "editable": not secret,
            }
        if ext in (".csv", ".tsv"):
            rows = list(csv.reader(lines, delimiter="\t" if ext == ".tsv" else ","))
            if rows:
                return {
                    "table": rows[:501],
                    "more": len(rows) - 1 if len(rows) > 501 else 0,
                }
        return {"text": text, "editable": False}
    kind = (
        "pdf"
        if ext == ".pdf"
        else "image"
        if (mimetypes.guess_type(p.name)[0] or "").startswith("image/")
        else "file"
    )
    return {"embed": kind}


def doc_file(rel: str) -> tuple[bytes, str]:
    """Raw bytes of a document, for the browser (PDF, images, downloads)."""
    if doc_scope(rel) is None or not (p := ROOT / rel).is_file():
        return b"not found", "text/plain"
    ctype = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
    # A page that runs here shares the dashboard's origin and could read its token: show it as text.
    return p.read_bytes(), "text/plain" if ctype in ("text/html", "application/xhtml+xml", "text/xml") else ctype


def doc_upload(scope: str, name: str, b64: str) -> dict:
    """Save an uploaded file into a scope's doc folder; never overwrites (adds -2, -3, ...)."""
    d = doc_dirs().get(scope)
    name = Path(name.replace("\\", "/")).name.strip()
    if d is None or not name or name.startswith("."):
        return toast(
            "err", "Upload refused", f"bad scope or file name: {scope!r} {name!r}"
        )
    data = base64.b64decode(b64)
    if len(data) > MAX_UPLOAD:
        return toast("err", "Upload refused", f"{name} is over {MAX_UPLOAD >> 20} MB")
    (ROOT / d).mkdir(parents=True, exist_ok=True)
    p, n = ROOT / d / name, 1
    while p.exists():
        n += 1
        p = p.with_name(f"{Path(name).stem}-{n}{Path(name).suffix}")
    p.write_bytes(data)
    return toast(
        "ok", f"Uploaded {p.name}", d, docs=True, open=p.relative_to(ROOT).as_posix()
    )


def doc_remove(rel: str) -> dict:
    """Move a document to the Trash (~/.Trash), or delete it where there is none."""
    if doc_scope(rel) is None or not (p := ROOT / rel).is_file():
        return toast("err", f"unknown document: {rel}")
    trash = Path.home() / ".Trash"
    if trash.is_dir():
        to = trash / p.name
        if to.exists():
            to = trash / f"{p.stem} {time.strftime('%H.%M.%S')}{p.suffix}"
        p.rename(to)
    else:
        p.unlink()
    return toast(
        "ok",
        f"Removed {p.name}",
        "Moved to the Trash." if trash.is_dir() else "",
        docs=True,
    )


def doc_target(name: str) -> Target:
    """A document (name = its path): the agent in the root or its repo, told to read it."""
    sc = doc_scope(name)
    cwd = (repo_dir(sc) if sc else ROOT) if sc is not None else None
    if not cwd or not (ROOT / name).is_file():
        raise ValueError(f"unknown document: {name}")
    return Target(
        cwd,
        Path(name).stem,
        PROMPTS["doc"].format(path=name if cwd == ROOT else ROOT / name),
    )


def parse_item(p: Path, scope: str | None = None) -> dict:
    """Everything the Tasks board needs about one task file; scope is looked up when not given."""
    raw = p.read_text(errors="replace")
    lines = raw.splitlines()
    meta, start = front(raw)
    meta = meta or {}
    rows = list(enumerate(lines))[start:]
    rel = p.relative_to(ROOT).as_posix()
    scope = item_scope(rel) if scope is None else scope
    status = p.parent.name
    title = next((l[2:].strip() for _, l in rows if l.startswith("# ")), "")
    title = title or re.sub(r"^\d{4}-\d{2}-\d{2}_", "", p.stem).replace("-", " ")
    checks = [CHECK.match(l)[2] in "xX" for _, l in rows if CHECK.match(l)]
    mtime = p.stat().st_mtime
    state = (
        "done"
        if status == "done"
        else meta.get("status", "todo")
        if meta.get("status") in STATES[:3]
        else "todo"
    )
    return {
        "path": rel,
        "name": p.name,
        "scope": scope,
        "status": status,
        "state": state,
        "title": title,
        "created": meta.get("created", ""),
        "edited": meta.get("edited")
        or time.strftime("%Y-%m-%d %H:%M", time.localtime(mtime)),
        "tags": [
            t.strip() for t in meta.get("tags", "").strip("[]").split(",") if t.strip()
        ],
        "done": sum(checks),
        "total": len(checks),
        "id": int(meta["id"]) if meta.get("id", "").isdigit() else 0,
        "step": next((m[4] for _, l in rows if (m := CHECK.match(l)) and m[2] == " "), ""),
        "html": render_md(rows),
        "text": ((f"#{meta['id']} " if meta.get("id") else "") + title + " " + clean(raw)).lower(),
        "mtime": mtime,
        "editable": not any(is_secret(l) for l in lines),
    }


def items_json() -> list[dict]:
    """All tasks, open and done, of the workspace and its repos."""
    return [
        parse_item(p, sc)
        for sc, d in scopes().items()
        for s in ("open", "done")
        for p in sorted((ROOT / d / s).glob("*.md"))
    ]


def touch_edited(text: str) -> str:
    """Set the frontmatter `edited:` line to now, if there is one."""
    now = time.strftime("%Y-%m-%d %H:%M")
    if not text.startswith("---"):
        return text
    head, sep, rest = text[3:].partition("\n---")
    head = re.sub(r"^edited:.*$", f"edited: {now}", head, count=1, flags=re.MULTILINE)
    return "---" + head + sep + rest


def item_check(rel: str, line: int, checked: bool) -> dict:
    """Tick or untick the checkbox on one line."""
    p = item_path(rel)
    if not p:
        return toast("err", f"unknown file: {rel}")
    with _write_lock:
        lines = p.read_text().splitlines(keepends=True)
        body = lines[line].rstrip("\r\n") if 0 <= line < len(lines) else ""
        m = CHECK.match(body)
        if not m or (m[2] in "xX") == checked:
            return toast(
                "err", "File changed on disk", "Reloaded; try again.", items=True
            )
        lines[line] = (
            m[1] + ("x" if checked else " ") + m[3] + m[4] + lines[line][len(body) :]
        )
        p.write_text(touch_edited("".join(lines)))
    return {"items": True}


def item_raw(rel: str) -> dict:
    """Raw file text for the editor; refused for files with secret-looking lines."""
    p = item_path(rel)
    if not p:
        return toast("err", f"unknown file: {rel}")
    text = p.read_text()
    if any(is_secret(l) for l in text.splitlines()):
        return toast(
            "err",
            "Not editable here",
            "The file has secret-looking lines. Edit it in your editor.",
        )
    return {"text": text, "mtime": p.stat().st_mtime}


def item_save(rel: str, text: str, mtime: float) -> dict:
    """Save editor text unless the file changed since it was opened."""
    p = item_path(rel)
    if not p:
        return toast("err", f"unknown file: {rel}")
    with _write_lock:
        if abs(p.stat().st_mtime - mtime) > 1e-3:
            return toast(
                "err",
                "Not saved: file changed on disk",
                "Copy your text, cancel, and edit again.",
            )
        p.write_text(touch_edited(text))
    return toast("ok", f"Saved {p.name}", items=True)


def item_move(rel: str) -> dict:
    """Move a file between open/ and done/ and fix links to its old path."""
    p = item_path(rel)
    if not p or item_scope(rel) is None:
        return toast("err", f"unknown file: {rel}")
    m = ITEM.fullmatch(rel)
    new = f"{m[1]}/{'done' if m[2] == 'open' else 'open'}/{p.name}"  # only that folder: a repo may be named open or done
    if (ROOT / new).exists():
        return toast("err", f"{new} already exists")
    (ROOT / new).parent.mkdir(parents=True, exist_ok=True)
    p.rename(ROOT / new)
    fixed = 0
    for f in [
        *ROOT.glob("*.md"),
        *[
            g
            for d in (*LINK_DIRS, TASKS, DOCS, REPO_DIR)
            for g in (ROOT / d).rglob("*.md")
        ],
    ]:
        text = f.read_text(errors="replace")
        if rel in text:
            f.write_text(text.replace(rel, new))
            fixed += 1
    where = "done" if "/done/" in new else "open"
    return toast(
        "ok",
        f"Moved to {where}: {p.name}",
        f"Links fixed in {fixed} file(s).",
        items=True,
        path=new,
    )


def set_meta(text: str, key: str, value: str) -> str:
    """Set (or with value "" remove) one frontmatter line; adds frontmatter if there is none."""
    if not text.startswith("---\n"):
        text = "---\n\n---\n" + text  # an empty head, so the split below finds its end
    head, sep, rest = text[4:].partition("\n---")
    lines = [l for l in head.split("\n") if l and not l.startswith(key + ":")]
    if value:
        lines.append(f"{key}: {value}")
    return "---\n" + "\n".join(lines) + sep + rest


def item_status(rel: str, state: str) -> dict:
    """Move a task to a board column: done is the done/ folder, the others a `status:` line in open/."""
    p = item_path(rel)
    if not p or item_scope(rel) is None or state not in STATES:
        return toast("err", f"cannot move {rel} to {state}")
    old = parse_item(p)["state"]
    if (old == "done") != (state == "done"):
        res = item_move(rel)
        if res["toast"]["kind"] == "err":
            return res
        rel = res["path"]
        p = ROOT / rel
    with _write_lock:
        p.write_text(
            touch_edited(
                set_meta(p.read_text(), "status", "" if state == "done" else state)
            )
        )
    return {"items": True, "moved": {"path": rel, "from": old, "to": state}}


def task_ids() -> list[int]:
    """The `id:` numbers of every task, open and done, in the workspace and its repos."""
    out = []
    for d in scopes().values():
        for s in ("open", "done"):
            for p in (ROOT / d / s).glob("*.md"):
                n = (front(p.read_text(errors="replace"))[0] or {}).get("id", "")
                if n.isdigit():
                    out.append(int(n))
    return out


def next_id() -> int:
    """The number for a new task: one more than the highest, so a number (#12) names one task in the workspace."""
    return max(task_ids(), default=0) + 1


def item_new(title: str, scope: str = "", state: str = "") -> dict:
    """Create a new task in the open/ folder of the workspace or a repo and open it in the editor."""
    title = title.strip()
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:60] or "untitled"
    d = scopes().get(scope)
    if not d:
        return toast("err", f"unknown repo: {scope}")
    rel = f"{d}/open/{time.strftime('%Y-%m-%d')}_{slug}.md"
    if (ROOT / rel).exists():
        return toast("err", f"{rel} already exists")
    (ROOT / rel).parent.mkdir(parents=True, exist_ok=True)
    now = time.strftime("%Y-%m-%d %H:%M")
    body = "- [ ] \n"
    status = f"status: {state}\n" if state in STATES[:3] else ""
    (ROOT / TASKS).mkdir(parents=True, exist_ok=True)
    # Two new tasks at once must not get the same number: the page and each agent's MCP server are separate processes.
    with open(ROOT / TASKS / ".ids.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        (ROOT / rel).write_text(
            f"---\nid: {next_id()}\ntags: []\n{status}created: {now}\nedited: {now}\n---\n# {title}\n\n{body}"
        )
    return {"items": True, "open": rel, "edit": True}


def task_target(name: str) -> Target:
    """A task (name = [repo/]file): the agent in the root or the repo, told to continue it."""
    scope, _, file = name.rpartition("/")
    d, cwd = scopes().get(scope), repo_dir(scope) if scope else ROOT
    path = next((f"{d}/{s}/{file}" for s in ("open", "done") if (ROOT / f"{d}/{s}/{file}").is_file()), "") if d else ""
    if not cwd or "/" in scope or not file or not path:
        raise ValueError(f"unknown task: {name}")
    title = re.sub(r"^\d{4}-\d{2}-\d{2}_", "", Path(file).stem)
    return Target(cwd, title, PROMPTS["task"].format(path=path if cwd == ROOT else ROOT / path))


TARGETS = {"task": task_target, "doc": doc_target}


def init_rules() -> None:
    """Write .dashboard/AGENTS.md (rules for agent tabs) if missing; a repo, or a workspace with its own AGENTS.md or CLAUDE.md, gets none."""
    if (
        RULES.exists()
        or (ROOT / ".git").exists()
        or (ROOT / "AGENTS.md").exists()
        or (ROOT / "CLAUDE.md").exists()
    ):
        return
    repos = conf("repos").get("dir", "repos")
    line = (
        f"Repos in `{repos}/` are read-only in a root session: read them, but never edit, commit, push or open PRs from here."
        if (ROOT / repos).is_dir()
        else "The git repos in this folder are read-only in a root session: read them, but never edit, commit, push or open PRs from here."
    )
    text = Template((TOOLS / "templates" / "AGENTS.md").read_text()).safe_substitute(
        name=NAME,
        tasks=TASKS,
        repo_tasks=f"{REPO_DIR}/<repo>/{Path(TASKS).name}",
        docs=DOCS,
        repo_docs=f"{REPO_DIR}/<repo>/{Path(DOCS).name}",
        repos=f"`{repos}/`" if (ROOT / repos).is_dir() else "a git repo in this folder",
        repos_line=line,
        defaults=str(TOOLS / "defaults.toml"),
        code=str(TOOLS),
    )
    RULES.parent.mkdir(exist_ok=True)
    RULES.write_text(text)


def saved_store() -> str:
    """The store folder saved in Settings, "" if none."""
    try:
        return str(json.loads(SAVED.read_text())["store"])
    except (OSError, ValueError, KeyError, TypeError):
        return ""


def store() -> str:
    """The store folder: the one saved in Settings, else [work] store."""
    return saved_store() or STORE


def store_home() -> Path:
    """This workspace's folder in the store: <store>/<folder name>, -2, -3... if another workspace on this machine has it.

    The .workspace mark lists "<host> <path>" per machine, so the same workspace on another machine (the store synced
    between them) shares the folder."""
    base = Path(store()).expanduser()
    me = f"{HOST} {ROOT}"
    n = 1
    while True:
        home = base / (SLUG if n == 1 else f"{SLUG}-{n}")
        mark = home / ".workspace"
        old = mark.read_text() if mark.exists() else ""
        lines = [f"{HOST} {l}" if l.startswith("/") else l for l in old.splitlines() if l.strip()]  # a bare path: written here
        if me in lines or all(l.split(" ", 1)[0] != HOST for l in lines):
            text = "\n".join(lines if me in lines else [*lines, me]) + "\n"
            if text != old:  # the store may be synced: write only on a change
                home.mkdir(parents=True, exist_ok=True)
                mark.write_text(text)
            return home
        n += 1


def link_store() -> None:
    """Link task, doc and repo folders to the store, so every path still works.

    Missing folders are linked. A link into another store home (the store changed) is moved over with its folder,
    unless the new store has that folder already (the other machine's copy wins; the old one stays). Real folders and
    links made by hand are left alone."""
    if not store():
        return
    home = None
    for d in (TASKS, DOCS, REPO_DIR):
        p = ROOT / d
        if p.is_symlink():
            old = Path(os.readlink(p))
            if not (old.parent / ".workspace").is_file():
                continue
            home = home or store_home()
            if old.parent.resolve() == home.resolve():
                continue
            shared = home / Path(d).name
            if old.exists() and not shared.exists():
                shutil.move(old, shared)
            elif old.exists():
                print(f"store: {shared} exists, {old} left as it is")
            p.unlink()
        elif p.exists():
            continue
        home = home or store_home()
        shared = home / Path(d).name
        shared.mkdir(exist_ok=True)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.symlink_to(shared, target_is_directory=True)


def store_info() -> dict:
    """The store saved in Settings ("" = none), the one in the config, and the folder this workspace's tasks are in."""
    tasks = ROOT / TASKS
    return {"store": saved_store(), "conf": STORE, "home": str(tasks.resolve().parent) if tasks.is_symlink() else ""}


def save_store(q: dict) -> dict:
    """Save the store folder from Settings ("" = back to [work] store) and move this workspace's folders there."""
    path = str(q.get("store", "")).strip()
    if path and not Path(path).expanduser().is_absolute():
        return toast("err", "Storage not saved", "a full path, like ~/Sync/dashboard")
    if path:
        SAVED.parent.mkdir(parents=True, exist_ok=True)
        SAVED.write_text(json.dumps({"store": path}, indent=2) + "\n")
    else:
        SAVED.unlink(missing_ok=True)
    try:
        link_store()
    except OSError as e:
        return toast("err", "Storage saved, folders not moved", str(e))
    return toast("ok", "Storage saved", "This workspace uses it now; other workspaces when they start next.")


def start() -> None:
    """Link the shared store, then write the workspace rules."""
    link_store()
    init_rules()
    _files["sig"] = files_sig()


def files_sig() -> frozenset:
    """Every file in the task and doc folders with its mtime and size: any change there changes this."""
    dirs = [f"{d}/{s}" for d in scopes().values() for s in ("open", "done")]
    out = set()
    for d in [*dirs, *doc_dirs().values()]:
        for f in (ROOT / d).rglob("*"):
            try:
                st = f.stat()
            except OSError:  # removed while we looked
                continue
            out.add((f.as_posix(), st.st_mtime_ns, st.st_size))
    return frozenset(out)


def watch() -> None:
    """Look at the folders once; wake the pages when something changed."""
    sig = files_sig()
    if sig != _files["sig"]:
        with COND:
            _files["sig"] = sig
            _files["n"] += 1
            bump()


def watch_loop() -> None:
    """Watch the task and doc folders, so new and changed files show without a reload (a cheap poll, no dependencies)."""
    while True:
        time.sleep(WATCH_EVERY)
        watch()


def sse(client: dict) -> list[tuple[str, dict]]:
    """A "work" event when the task or doc files changed since this page last heard; COND held."""
    if client.setdefault("work", _files["n"]) == _files["n"]:
        return []
    client["work"] = _files["n"]
    return [("work", {})]


def side_info() -> dict:
    """Repo folders (agent tabs inside one get a side panel) and the panel each tab shows (state.json)."""
    return {"repos": {p.name: str(p) for p in repos()}, "open": setting("side", {})}


def side_set(tid: int, view: str) -> dict:
    """Show a tab's side panel (tasks or notes), or hide it (""); closed tabs are dropped from state.json."""
    d = {k: v for k, v in setting("side", {}).items() if int(k) in TERMS and k != str(tid)}
    if view in SIDE_VIEWS and tid in TERMS:
        d[str(tid)] = view
    set_setting("side", d)
    return {}


THREADS = [watch_loop]


GET = {
    "/api/items": lambda q: items_json(),
    "/api/scopes": lambda q: list(scopes()),
    "/api/docs": lambda q: docs_json(),
    "/kb/doc": lambda q: doc_view(q.get("path", [""])[0]),
    "/kb/file": lambda q: doc_file(q.get("path", [""])[0]),
    "/api/side": lambda q: side_info(),
    "/api/store": lambda q: store_info(),
}
POST = {
    "/item/check": lambda q: item_check(
        q.get("path", ""), int(q["line"]), bool(q["checked"])
    ),
    "/item/raw": lambda q: item_raw(q.get("path", "")),
    "/item/save": lambda q: item_save(
        q.get("path", ""), str(q["text"]), float(q["mtime"])
    ),
    "/item/new": lambda q: item_new(
        str(q.get("title", "")),
        str(q.get("scope", "")),
        str(q.get("state", "")),
    ),
    "/kb/new": lambda q: page_new(str(q.get("scope", "")), str(q.get("title", ""))),
    "/item/status": lambda q: item_status(q.get("path", ""), str(q.get("state", ""))),
    "/kb/upload": lambda q: doc_upload(
        str(q.get("scope", "")), str(q.get("name", "")), str(q.get("b64", ""))
    ),
    "/kb/remove": lambda q: doc_remove(q.get("path", "")),
    "/side": lambda q: side_set(int(q["id"]), str(q.get("view", ""))),
    "/store": save_store,
}
check = items_json
