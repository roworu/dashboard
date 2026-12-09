"""Tasks (a board: backlog, todo, doing, done) and the knowledge base (a wiki of pages and files, its own page).

Tasks are markdown files in <task_dir>/open and /done. The knowledge base is the doc folder: markdown pages that link
each other with [[page-name]], and any other files.
The workspace has its own; each repo has its own under <repo_dir>/<repo>/ (same folder names)."""

import base64
import csv
import json
import mimetypes
import re
import shlex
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
    Source,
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
LINK_DIRS = CONF.get(
    "link_dirs", ["docs"]
)  # besides the root and the item folders: where links follow a moved file
ITEM = re.compile(r"(.+)/(open|done)/[\w.-]+\.md")
KINDS = {"task": "task"}  # target kind -> item kind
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


def scopes() -> dict[str, dict[str, str]]:
    """Scope ("" = workspace, else repo name) -> {"task": dir}, relative to the root."""
    names = {p.name for p in repos()} | {
        p.name for p in (ROOT / REPO_DIR).glob("*") if p.is_dir()
    }
    out = {"": {"task": TASKS}}
    for n in sorted(names):
        out[n] = {"task": f"{REPO_DIR}/{n}/{Path(TASKS).name}"}
    return out


def item_info(rel: str) -> tuple[str, str] | None:
    """(scope, kind) of a task path, or None if rel is not one."""
    m = ITEM.fullmatch(rel or "")
    for scope, dirs in scopes().items() if m else ():
        for kind, d in dirs.items():
            if m[1] == d:
                return scope, kind
    return None


def item_path(rel: str) -> Path | None:
    """Path of a task or markdown page, or None if rel is not one."""
    p = ROOT / rel
    return (
        p
        if (item_info(rel) or (doc_scope(rel) is not None and rel.endswith(".md")))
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


def page_meta(text: str) -> dict:
    """Title, one-line summary, tags, links and search text of a markdown page."""
    lines = text.splitlines()
    meta, start = {}, 0
    if lines and lines[0].strip() == "---":
        end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), 0)
        meta = dict(
            (k.strip(), v.strip())
            for k, _, v in (l.partition(":") for l in lines[1:end])
            if v
        )
        start = end + 1
    body = lines[start:]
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
            start = (
                next(
                    (i + 1 for i in range(1, len(lines)) if lines[i].strip() == "---"),
                    0,
                )
                if lines and lines[0].strip() == "---"
                else 0
            )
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
    return p.read_bytes(), mimetypes.guess_type(p.name)[0] or "application/octet-stream"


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


def parse_item(p: Path) -> dict:
    """Everything the Tasks board needs about one task file."""
    raw = p.read_text(errors="replace")
    lines = raw.splitlines()
    meta, start = {}, 0
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                start = i + 1
                break
            k, _, v = lines[i].partition(":")
            if v:
                meta[k.strip()] = v.strip()
    rows = list(enumerate(lines))[start:]
    rel = p.relative_to(ROOT).as_posix()
    scope, kind = item_info(rel)
    status = p.parent.name
    title = next((l[2:].strip() for _, l in rows if l.startswith("# ")), "")
    title = title or re.sub(r"^\d{4}-\d{2}-\d{2}_", "", p.stem).replace("-", " ")
    checks = [CHECK.match(l)[2] in "xX" for _, l in rows if CHECK.match(l)]
    heads = [n for n, (_, l) in enumerate(rows) if l.startswith("## ")]
    nxt = [n for n in heads if re.match(r"## .*next steps", rows[n][1], re.IGNORECASE)]
    next_html = ""
    if nxt:
        end = next((h for h in heads if h > nxt[-1]), len(rows))
        next_html = render_md(rows[nxt[-1] + 1 : end])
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
        "kind": kind,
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
        "next_html": next_html,
        "text": ((f"#{meta['id']} " if meta.get("id") else "") + title + " " + clean(raw)).lower(),
        "mtime": mtime,
        "editable": not any(is_secret(l) for l in lines),
    }


def items_json() -> list[dict]:
    """All tasks, open and done, of the workspace and its repos."""
    return [
        parse_item(p)
        for dirs in scopes().values()
        for d in dirs.values()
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
    if not p:
        return toast("err", f"unknown file: {rel}")
    new = (
        rel.replace("/open/", "/done/")
        if "/open/" in rel
        else rel.replace("/done/", "/open/")
    )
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
    if not p or item_info(rel)[1] != "task" or state not in STATES:
        return toast("err", f"cannot move {rel} to {state}")
    old = parse_item(p)["state"]
    if (old == "done") != (state == "done"):
        res = item_move(rel)
        if res["toast"]["kind"] == "err":
            return res
        rel = (
            rel.replace("/open/", "/done/")
            if state == "done"
            else rel.replace("/done/", "/open/")
        )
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
    for dirs in scopes().values():
        for s in ("open", "done"):
            for p in (ROOT / dirs["task"] / s).glob("*.md"):
                m = re.search(r"^id:\s*(\d+)\s*$", p.read_text(errors="replace").partition("\n---")[0], re.MULTILINE)
                if m:
                    out.append(int(m[1]))
    return out


def next_id() -> int:
    """The number for a new task: one more than the highest, so a number (#12) names one task in the workspace."""
    return max(task_ids(), default=0) + 1


def item_new(kind: str, title: str, scope: str = "", state: str = "") -> dict:
    """Create a new task in the open/ folder of the workspace or a repo and open it in the editor."""
    title = title.strip()
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:60] or "untitled"
    dirs = scopes().get(scope)
    if not dirs:
        return toast("err", f"unknown repo: {scope}")
    rel = f"{dirs['task']}/open/{time.strftime('%Y-%m-%d')}_{slug}.md"
    if (ROOT / rel).exists():
        return toast("err", f"{rel} already exists")
    (ROOT / rel).parent.mkdir(parents=True, exist_ok=True)
    now = time.strftime("%Y-%m-%d %H:%M")
    body = "- [ ] \n"
    status = f"status: {state}\n" if state in STATES[:3] else ""
    with _write_lock:  # two new tasks at once must not get the same number
        (ROOT / rel).write_text(
            f"---\nid: {next_id()}\ntags: []\n{status}created: {now}\nedited: {now}\n---\n# {title}\n\n{body}"
        )
    return {"items": True, "open": rel, "edit": True}


def item_target(kind: str):
    """Target maker for a task (name = [repo/]file): the agent in the root or the repo, told to continue it."""

    def fn(name: str) -> Target:
        scope, _, file = name.rpartition("/")
        dirs, cwd = scopes().get(scope), repo_dir(scope) if scope else ROOT
        path = (
            next(
                (
                    f"{dirs[KINDS[kind]]}/{s}/{file}"
                    for s in ("open", "done")
                    if (ROOT / f"{dirs[KINDS[kind]]}/{s}/{file}").is_file()
                ),
                "",
            )
            if dirs
            else ""
        )
        if not cwd or "/" in scope or not file or not path:
            raise ValueError(f"unknown {kind}: {name}")
        title = re.sub(r"^\d{4}-\d{2}-\d{2}_", "", Path(file).stem)
        return Target(
            cwd, title, PROMPTS[kind].format(path=path if cwd == ROOT else ROOT / path)
        )

    return fn


TARGETS = {k: item_target(k) for k in KINDS} | {"doc": doc_target}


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
        tool=f"python3 {shlex.quote(str(TOOLS / 'dashboard.py'))} --work {shlex.quote(str(ROOT))}",
    )
    RULES.parent.mkdir(exist_ok=True)
    RULES.write_text(text)


def store_home() -> Path:
    """This workspace's folder in the store: <store>/<folder name>, -2, -3... if another workspace has it."""
    base = Path(STORE).expanduser()
    n = 1
    while True:
        home = base / (SLUG if n == 1 else f"{SLUG}-{n}")
        mark = (
            home / ".workspace"
        )  # the workspace path, so a same-named folder elsewhere gets its own
        if not mark.exists():
            home.mkdir(parents=True, exist_ok=True)
            mark.write_text(f"{ROOT}\n")
            return home
        if mark.read_text().strip() == str(ROOT):
            return home
        n += 1


def link_store() -> None:
    """Link missing task, doc and repo folders to the store, so every path still works; existing folders are left alone."""
    dirs = [
        d
        for d in (TASKS, DOCS, REPO_DIR)
        if not (ROOT / d).exists() and not (ROOT / d).is_symlink()
    ]
    if not STORE or not dirs:
        return
    home = store_home()
    for d in dirs:
        shared = home / Path(d).name
        shared.mkdir(exist_ok=True)
        (ROOT / d).parent.mkdir(parents=True, exist_ok=True)
        (ROOT / d).symlink_to(shared, target_is_directory=True)


def start() -> None:
    """Link the shared store, then write the workspace rules."""
    link_store()
    init_rules()
    _files["sig"] = files_sig()


def files_sig() -> frozenset:
    """Every file in the task and doc folders with its mtime and size: any change there changes this."""
    dirs = [f"{d}/{s}" for ds in scopes().values() for d in ds.values() for s in ("open", "done")]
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
}
POST = {
    "/item/check": lambda q: item_check(
        q.get("path", ""), int(q["line"]), bool(q["checked"])
    ),
    "/item/raw": lambda q: item_raw(q.get("path", "")),
    "/item/save": lambda q: item_save(
        q.get("path", ""), str(q["text"]), float(q["mtime"])
    ),
    "/item/move": lambda q: item_move(q.get("path", "")),
    "/item/new": lambda q: item_new(
        q.get("kind", ""),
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
}
check = items_json
HELP = [["Search the tasks board or the knowledge base", "/", "/"]]
# The board panel is drawn by its own visualization (JS below): it loads /api/items itself and keeps fixed element ids.
SOURCES = {
    "board": Source(
        "Tasks",
        lambda o: {},
        "kanban",
        "dash",
        12,
        12,
        every=0,
        single=True,
        order=0,
        about="tasks as a board: backlog, todo, doing, done; drag a card to change its status",
    ),
}
TASKS_BODY = """<div class=wbar><input id=tq type=search placeholder="Search tasks…  ( / )"><select id=tscope title="workspace or repo"></select>
<span id=tcount class=meta></span><button class=btn id=newtask>+ Task</button></div>
<div class=kwrap><div id=kanban><p class=meta>loading…</p></div></div>"""
PAGE = {  # a fixed tab: the wiki pages and files of the workspace and each repo
    "id": "kb",
    "icon": "book",
    "label": "Knowledge base",
    "html": """<div class=kb><nav class=kbsp><div class=kbh>Spaces</div><div id=nspaces></div>
<div class=kbtip>Drop files anywhere on this page to upload them into the picked space.</div></nav>
<aside class=kblist><div class=kbtop><div class=seg id=ntabs><button data-v=pages>Pages <span class=kn></span></button><button data-v=files>Files <span class=kn></span></button></div>
<input id=nq type=search placeholder="Search…  ( / )"></div><div id=nlist></div>
<div class=kbfoot><button class=btn id=kbadd></button><input type=file id=kbfile multiple hidden></div></aside>
<div id=nread><p class=meta>loading…</p></div></div><div id=kbpop hidden></div>""",
}
ICONS = {
    "book": "M4 19.5A2.5 2.5 0 0 1 6.5 17H20V2H6.5A2.5 2.5 0 0 0 4 4.5zM4 19.5A2.5 2.5 0 0 0 6.5 22H20v-5"
}
GLYPHS = {"up": "M12 20V5M6 11l6-6 6 6"}

CSS = """
.wbar{display:flex;gap:6px;align-items:center;margin-bottom:8px}.wbar input[type=search]{flex:1;min-width:120px;padding:5px 10px;border:1px solid #e2e8f0;border-radius:8px;background:#f8fafc;font:inherit;font-size:13px;color:inherit}
.wbar select{padding:4px 6px;border:1px solid #e2e8f0;border-radius:8px;background:#fff;font:inherit;font-size:12.5px;color:inherit}
.sb.v-kanban{display:flex;flex-direction:column}
.kwrap{flex:1;min-height:0;display:flex;gap:10px}
#kanban{flex:1;min-width:0;display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px}
.kcol{display:flex;flex-direction:column;min-height:0;background:#f8fafc;border-radius:10px;padding:6px;border:2px solid transparent;transition:border-color .1s}
.kcol.over{border-color:#6366f1;background:#eef2ff}
.kh{display:flex;align-items:center;gap:7px;padding:2px 4px 8px;font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:.05em;color:#475569}
.kh .ib{margin-left:auto;opacity:.5}.kh:hover .ib{opacity:1}.kn{font-weight:500;color:#94a3b8}
.kdot{width:8px;height:8px;border-radius:50%}.kdot.backlog{background:#94a3b8}.kdot.todo{background:#3b82f6}.kdot.doing{background:#f59e0b}.kdot.done{background:#22c55e}
.kl{flex:1;min-height:40px;overflow:auto;display:flex;flex-direction:column;gap:6px}.kempty{margin:8px 4px;color:#94a3b8;font-size:12px}
.kcard{background:#fff;border:1px solid #e2e8f0;border-radius:8px;padding:8px 10px;cursor:grab;box-shadow:0 1px 2px #0f172a0d}
.kcard:hover{border-color:#cbd5e1}.kcard.on{border-color:#6366f1;box-shadow:0 0 0 1px #6366f1}.kcard.drag{opacity:.4}
.kid{color:#6b7280;font-weight:500}.kt{font-weight:600;font-size:13px;line-height:1.3}.kcol[data-st=done] .kt{color:#6b7280;font-weight:500}
.km{display:flex;align-items:center;gap:6px;margin-top:6px;font-size:11.5px;color:#64748b}.km .grow{flex:1}
.kscope{font-size:10.5px;font-weight:600;padding:0 6px;border-radius:4px;background:#f1f5f9;color:#475569;max-width:140px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.tags{display:flex;gap:6px;flex-wrap:wrap;font-size:11.5px;color:#64748b;margin-top:3px}.tag{cursor:pointer}.tag:hover{color:#4f46e5;text-decoration:underline}
.mini{display:inline-block;width:40px;height:5px;background:#e5e7eb;border-radius:3px;overflow:hidden}.mini span{display:block;height:5px;background:#22c55e}
#tpop{position:fixed;inset:0;z-index:9;background:#0f172a59;display:flex;align-items:flex-start;justify-content:center;padding:6vh 16px}#tpop[hidden]{display:none}
#tdetail{width:min(760px,100%);max-height:86vh;overflow:auto;box-sizing:border-box;padding:16px 20px;background:#fff;border-radius:12px;box-shadow:0 20px 60px #0f172a40}
main#kb:not([hidden]){height:calc(100vh - var(--hh));box-sizing:border-box;padding:0}
.kb{height:100%;display:grid;grid-template-columns:250px 340px minmax(0,1fr)}.kb.drop{box-shadow:inset 0 0 0 3px #6366f1}
.kbsp{background:#f8fafc;border-right:1px solid #e2e8f0;padding:16px 10px;overflow:auto;display:flex;flex-direction:column}
.kbh{font-size:11px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:#64748b;padding:0 10px 8px}
.sp{display:flex;align-items:center;gap:9px;padding:7px 8px;border-radius:8px;cursor:pointer;font-size:13px;color:#334155}.sp:hover{background:#eef2f7}
.sp.on{background:#e0e7ff;color:#3730a3;font-weight:600}.sp .spn{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.sp .n{font-size:11px;color:#94a3b8;font-weight:500}
.sic{flex:none;width:20px;height:20px;border-radius:6px;display:grid;place-items:center;font-size:11px;font-weight:700;background:#cbd5e1;color:#334155}
.sic.ws{background:#6366f1;color:#fff}.sic.all{background:none;color:#64748b;font-size:15px}
.kbtip{margin-top:auto;padding:10px;font-size:11.5px;color:#94a3b8;line-height:1.4}
.kblist{display:flex;flex-direction:column;min-width:0;border-right:1px solid #e2e8f0}
.kbtop{padding:14px 12px 10px;display:flex;flex-direction:column;gap:8px;border-bottom:1px solid #f1f5f9}
.seg{display:flex;background:#f1f5f9;border-radius:9px;padding:3px;gap:2px}.seg button{flex:1;display:flex;justify-content:center;align-items:baseline;gap:6px;border:0;background:none;padding:5px 10px;cursor:pointer;font:inherit;font-size:13px;color:#475569;border-radius:7px}.seg button.on{background:#fff;color:#0f172a;font-weight:600;box-shadow:0 1px 2px #0f172a1f}.seg .kn{font-size:11px;font-weight:500;opacity:.65}
#nq{width:100%;box-sizing:border-box;padding:6px 10px;border:1px solid #e2e8f0;border-radius:8px;background:#f8fafc;font:inherit;font-size:13px;color:inherit}
#nlist{flex:1;overflow:auto;padding:6px 8px}
.kr{display:flex;gap:10px;align-items:center;padding:9px 10px;border-radius:8px;cursor:pointer;margin:1px 0}.kr:hover{background:#f1f5f9}
.kr.on{background:#eef2ff;box-shadow:inset 3px 0 #6366f1}.krx{flex:1;min-width:0}
.kr1{display:flex;gap:8px;align-items:baseline}.krt{flex:1;min-width:0;font-weight:600;font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.krw{flex:none;font-size:11px;color:#94a3b8}.kr2{display:flex;gap:6px;align-items:center;font-size:11.5px;color:#64748b;margin-top:2px;overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
.kr.isdone .krt{color:#6b7280;font-weight:500}
.fbadge{flex:none;width:34px;height:40px;border-radius:6px;display:grid;place-items:center;font-size:9px;font-weight:800;text-transform:uppercase;color:#fff;background:#64748b}
.fbadge.md{background:#6366f1}.fbadge.pdf{background:#dc2626}.fbadge.csv{background:#16a34a}.fbadge.img{background:#0891b2}.fbadge.doc{background:#2563eb}.fbadge.ppt{background:#ea580c}.fbadge.txt{background:#475569}
.kgrp{display:flex;align-items:center;gap:6px;padding:14px 10px 6px;font-size:11px;font-weight:700;letter-spacing:.05em;text-transform:uppercase;color:#64748b;cursor:pointer;user-select:none}
.kgrp .i{width:11px;height:11px;transform:rotate(90deg);transition:transform .15s}.kgrp.folded .i{transform:none}
.kbfoot{padding:10px 12px;border-top:1px solid #f1f5f9}.kbfoot .btn{width:100%;justify-content:center}
.kbempty{border:2px dashed #e2e8f0;border-radius:10px;padding:22px 14px;margin:8px 4px;text-align:center;color:#94a3b8;font-size:12.5px;line-height:1.5}
.kbempty.big{margin:60px auto;max-width:360px}
#nread{overflow:auto;padding:26px 40px 40px}#nread .reader{max-width:880px;margin:0 auto}
.rd-crumb{font-size:12px;color:#94a3b8;margin-bottom:6px}.rd-crumb span{margin:0 3px;opacity:.7}
#nread .reader .rd-t{font-size:24px;letter-spacing:-.02em}#nread .reader .rd-a{margin-bottom:18px;padding-bottom:14px}
#nread .reader .rd-b{font-size:14px;line-height:1.7;max-width:none}#nread .reader .rd-b h2{font-size:17px;margin:24px 0 6px}
.reader .rd-b pre{white-space:pre;overflow-x:auto}.reader .rd-b code{font:12.5px "JetBrainsMono NF",ui-monospace,monospace;background:#f1f5f9;padding:1px 5px;border-radius:4px}
.btn.ghost{border-color:transparent;background:none;box-shadow:none;color:#64748b}.btn.ghost:hover{color:#dc2626;background:#fef2f2}
.kbl{color:#4f46e5;text-decoration:none;border-bottom:1px dashed #a5b4fc}.kbl:hover{border-bottom-style:solid}.kbmiss{color:#b91c1c;border-bottom:1px dashed #fca5a5;cursor:help}
.rd-crumb a{color:inherit;font-weight:600;text-decoration:none}.rd-crumb a:hover{color:#4f46e5}.rd-crumb .sep{margin:0 8px}
.rd-file{font:11.5px "JetBrainsMono NF",ui-monospace,monospace;opacity:.8}.krs{display:block;white-space:normal;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical}
.rd-back{margin-top:28px;padding-top:12px;border-top:1px solid #f1f5f9;display:flex;flex-wrap:wrap;gap:6px 14px;font-size:13px;align-items:baseline}.rd-back b{font-size:11px;text-transform:uppercase;letter-spacing:.05em;color:#64748b;margin-right:4px}
#kbpop{position:fixed;z-index:30;width:420px;max-height:320px;overflow:hidden;background:#fff;border:1px solid #e2e8f0;border-radius:12px;box-shadow:0 12px 36px #0f172a33;padding:14px 16px;pointer-events:none}
#kbpop .pt{font-weight:700;font-size:15px}#kbpop .pm{font-size:11.5px;color:#64748b;margin:2px 0 8px}#kbpop .pb{font-size:12.5px;line-height:1.55;-webkit-mask-image:linear-gradient(#000 70%,transparent);mask-image:linear-gradient(#000 70%,transparent)}
#kbpop .pb h1{display:none}#kbpop pre{white-space:pre;overflow:hidden}#kbpop .pb h2{font-size:13px;margin:8px 0 2px}
.rd-pre{white-space:pre-wrap;font:12px "JetBrainsMono NF",ui-monospace,monospace;background:#f8fafc;border-radius:8px;padding:12px}
.rd-frame{width:100%;height:calc(100vh - var(--hh) - 230px);border:1px solid #e2e8f0;border-radius:8px}.rd-img{max-width:100%;border-radius:8px}
.rd-table{overflow:auto;max-height:calc(100vh - var(--hh) - 240px);border:1px solid #e2e8f0;border-radius:8px}
.rd-table table{font-size:12px;border-collapse:separate;border-spacing:0}.rd-table th{position:sticky;top:0;background:#f8fafc;font-weight:600;white-space:nowrap;z-index:1}
.rd-table td{max-width:340px;overflow-wrap:anywhere}.rd-table td a{white-space:nowrap}.rd-table tr:hover td{background:#f8fafc}
.reader .rd-t{font-size:18px;font-weight:700;letter-spacing:-.01em;line-height:1.3}
.reader .rd-m{display:flex;flex-wrap:wrap;gap:4px 10px;align-items:center;margin:6px 0 8px;font-size:12px;color:#64748b}
.reader .rd-a{display:flex;flex-wrap:wrap;gap:6px;align-items:center;padding-bottom:10px;border-bottom:1px solid #f1f5f9;margin-bottom:4px}
.reader .rd-a select{padding:4px 6px;border:1px solid #e2e8f0;border-radius:8px;background:#fff;font:inherit;font-size:12.5px;color:inherit}
.reader .rd-b{line-height:1.6;max-width:820px}.reader .rd-b h1{display:none}.reader .rd-b h2,.reader .rd-b h4{font-size:14px;margin:16px 0 4px}
.reader .rd-p{margin-top:14px;font-size:11.5px;color:#94a3b8}
li.chk{list-style:none;margin-left:-20px}li.chk label{cursor:pointer}li.chk.checked label{color:#6b7280;text-decoration:line-through}
.term.hasside{flex-direction:row}.term.hasside>.tx{min-width:0}
.sidep{flex:0 0 var(--sidew,320px);position:relative;overflow:auto;box-sizing:border-box;padding:10px;border-left:1px solid #e2e8f0;background:#fff;font-size:13px}
.sidep .sgrip{position:sticky;float:left;top:-10px;margin:-10px 0 -10px -10px;width:6px;height:calc(100% + 20px);cursor:col-resize}.sidep .sgrip:hover,.sidep.drag .sgrip{background:#93c5fd}
.sidep .s1{display:flex;align-items:center;gap:7px;font-weight:500}.sidep .s2{font-size:11.5px;color:#64748b;margin:2px 0 0 15px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.sidep .sf{display:flex;gap:6px;padding:0 6px 8px}.sidep .sq{flex:1;min-width:0}.sidep .sf>*{font:inherit;font-size:12px;padding:4px 8px;border:1px solid #e2e8f0;border-radius:6px;background:inherit;color:inherit}
.sidep .sh{font-size:11px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:#64748b;padding:0 6px 8px}
.sidep a{display:block;padding:6px;border-radius:6px;color:inherit;text-decoration:none}.sidep a:hover{background:#f1f5f9}.sidep .kdot{flex:none}
.srail{flex:none;display:flex;flex-direction:column;gap:4px;padding:6px 3px;border-left:1px solid #e2e8f0;background:#f8fafc}
.srail button{writing-mode:vertical-rl;border:0;background:none;padding:10px 3px;border-radius:5px;cursor:pointer;font:inherit;font-size:11.5px;color:#64748b}
.srail button:hover{background:#eef2f7}.srail button.on{background:#e0e7ff;color:#3730a3;font-weight:600}
textarea.ed{width:100%;min-height:320px;font:12px ui-monospace,monospace;border:1px solid #cbd5e1;border-radius:6px;padding:8px;margin-top:8px}
@media (prefers-color-scheme:dark){
.wbar input[type=search]{background:#161619;border-color:#38383b}.wbar select,.reader .rd-a select,textarea.ed{background:#202023;border-color:#38383b;color:#e2e8f0}
.kcol{background:#161619}.kcol.over{background:#1c2350}.kh{color:#94a3b8}.kn{color:#64748b}
.kcard{background:#202023;border-color:#2f2f32}.kcard:hover{border-color:#334155}.kcol[data-st=done] .kt{color:#94a3b8}
.kscope{background:#29292c;color:#cbd5e1}.km,.tags{color:#94a3b8}.tag:hover{color:#a5b4fc}.mini{background:#2f2f32}
#tdetail{background:#18181b}.reader .rd-m{color:#94a3b8}.reader .rd-a{border-color:#29292c}
.kbsp{background:#161619;border-color:#29292c}.seg{background:#29292c}.seg button{color:#94a3b8}.seg button.on{background:#38383b;color:#f1f5f9;box-shadow:none}.sp{color:#cbd5e1}.sp:hover{background:#202023}.sp.on{background:#1e2a5a;color:#c7d2fe}
.sic{background:#313134;color:#cbd5e1}.sic.ws{background:#4f46e5;color:#fff}.sic.all{background:none}
.kblist,.kbtop,.kbfoot{border-color:#29292c}#nq{background:#161619;border-color:#38383b}
.kr:hover{background:#202023}.kr.on{background:#1c2350}.kr2{color:#94a3b8}.kr.isdone .krt{color:#64748b}.kbempty{border-color:#2f2f32;color:#64748b}
.reader .rd-b code{background:#29292c}.kbl{color:#a5b4fc;border-color:#4f46e5}.kbmiss{color:#fca5a5;border-color:#7f1d1d}.rd-back{border-color:#29292c}
#kbpop{background:#1a1a1d;border-color:#38383b;color:#e2e8f0}.btn.ghost{color:#94a3b8}.btn.ghost:hover{background:#3f1820;color:#fca5a5}
.rd-pre{background:#161619}.rd-frame,.rd-table{border-color:#2f2f32}.rd-table th{background:#202023}.rd-table tr:hover td{background:#202023}
.sidep{background:#161619;border-color:#29292c}.sidep .sf>*{border-color:#38383b}.sidep a:hover{background:#202023}.srail{background:#111114;border-color:#29292c}.srail button.on{background:#1e2a5a;color:#c7d2fe}.srail button:hover{background:#202023}
}"""

JS = r"""
// ---- tasks (board, /api/items) and the knowledge base (its own page, /api/docs) ----
const W = Object.assign({tscope: '*', tq: '', nscope: '*', nq: '', ntab: 'pages', sel: '', fold: {}}, JSON.parse(localStorage.getItem('work2') || '{}'));
const STATES = ['backlog', 'todo', 'doing', 'done'], LABEL = {backlog: 'Backlog', todo: 'To do', doing: 'Doing', done: 'Done'};
let items = [], scopes = [''], ed = null, detail = '';  // ed: {path, text, orig, mtime} while editing; detail: task open in the popup
const scopeName = s => s || 'Workspace';
const itemName = it => (it.scope ? it.scope + '/' : '') + it.name;  // agent target name
const saveW = () => localStorage.setItem('work2', JSON.stringify(W));
const byEdited = (a, b) => b.edited.localeCompare(a.edited);
const matches = (it, q) => q.toLowerCase().split(/\s+/).filter(Boolean).every(w => it.text.includes(w) || it.tags.some(t => t.includes(w)));
function relDay(s) {  // 'YYYY-MM-DD HH:MM' -> today, yesterday, 3 d ago, or the date
  const d = Math.round((new Date(new Date().toDateString()) - new Date(s.slice(0, 10) + 'T00:00')) / 864e5);
  return d <= 0 ? 'today' : d === 1 ? 'yesterday' : d < 7 ? d + ' d ago' : s.slice(0, 10);
}
const scopeOptions = v => ['*', ...scopes].map(s => `<option value="${esc(s)}"${s === v ? ' selected' : ''}>${s === '*' ? 'All: workspace and repos' : esc(scopeName(s))}</option>`).join('');
const tagsHtml = (it, n = 99) => it.tags.length ? `<div class=tags>${it.tags.slice(0, n).map(t => `<span class=tag data-tag="${esc(t)}">#${esc(t)}</span>`).join('')}`
  + (it.tags.length > n ? `<span title="${esc(it.tags.slice(n).join(', '))}">+${it.tags.length - n}</span>` : '') + '</div>' : '';
async function loadItems() {
  if (ed || !($('#kanban') || $('#nlist'))) return;  // don't re-render under the editor; no panel on a board
  [items, scopes, docs] = await Promise.all(['/api/items', '/api/scopes', '/api/docs'].map(async u => (await fetch(u)).json()));
  docView = null;  // documents may have changed
  for (const k of ['tscope', 'nscope']) if (W[k] !== '*' && !scopes.includes(W[k])) W[k] = '*';
  const has = p => items.some(i => i.path === p), other = p => p.includes('/open/') ? p.replace('/open/', '/done/') : p.replace('/done/', '/open/');
  if (detail && !has(detail)) detail = has(other(detail)) ? other(detail) : '';
  saveW(); renderAll();
}
function renderAll() { renderBoard(); renderKB(); renderSides(); }
// One task, read or edited: title, facts, buttons, body (checkboxes tick in place, [[page]] links open the knowledge base).
function reader(it, closable) {
  const facts = [`<span class=kscope>${esc(scopeName(it.scope))}</span>`, it.total ? `<span>${it.done}/${it.total} done</span>` : '',
    `<span title="${esc(it.edited)}">edited ${relDay(it.edited)}</span>`, it.created ? `<span>created ${esc(it.created.slice(0, 10))}</span>` : ''];
  const acts = [
    `<select data-ract=state title="status">${STATES.map(s => `<option value=${s}${s === it.state ? ' selected' : ''}>${LABEL[s]}</option>`).join('')}</select>`,
    AGENT ? `<button class="btn primary" data-ract=agent><i class="i i-agent"></i>${esc(AGENT.label)}</button>` : '',
    it.editable ? '<button class=btn data-ract=edit><i class="i i-edit"></i>Edit</button>' : '<span class=meta title="secret-looking lines: edit it in your editor"><i class="i i-lock"></i> read only</span>',
    closable ? '<span class=grow></span><button class=ib data-ract=close title="close"><i class="i i-x"></i></button>' : ''];
  const body = ed && ed.path === it.path
    ? `<textarea class=ed></textarea><div class=act><button class=primary data-ed=save>Save</button><button data-ed=cancel>Cancel</button><span class=meta>Ctrl+S saves · Esc cancels</span></div>`
    : `<div class=rd-b>${wikiHtml(it.html, '', it.scope)}</div><div class=rd-p>${esc(it.path)}</div>`;
  return `<div class=reader data-path="${esc(it.path)}"><div class=rd-t>${kid(it)}${esc(it.title)}</div><div class=rd-m>${facts.join('')}</div>`
    + `${tagsHtml(it)}<div class=rd-a>${acts.join('')}</div>${body}</div>`;
}
function bindEditor() {
  const ta = document.querySelector('.reader textarea.ed'); if (!ta || !ed) return;
  ta.value = ed.text;
  ta.style.height = Math.min(Math.max(ta.scrollHeight + 10, 320), innerHeight * 0.7) + 'px';
  ta.oninput = () => { ed.text = ta.value; };
  ta.onkeydown = e => {
    if ((e.ctrlKey || e.metaKey) && e.key === 's') { e.preventDefault(); saveEdit(); }
    if (e.key === 'Escape') cancelEdit();
  };
  if (!ta.dataset.f) { ta.dataset.f = 1; ta.focus(); }
}
// ---- board ----
const kid = it => it.id ? `<span class=kid>#${it.id}</span> ` : '';  // the task number, like a ticket's
function kcard(it) {
  const pct = it.total ? Math.round(100 * it.done / it.total) : null;
  return `<div class="kcard${detail === it.path ? ' on' : ''}" draggable=true data-path="${esc(it.path)}"><div class=kt>${kid(it)}${esc(it.title)}</div>${tagsHtml(it, 3)}
    <div class=km>${W.tscope === '*' && it.scope ? `<span class=kscope>${esc(it.scope)}</span>` : ''}
    ${pct === null ? '' : `<span>${it.done}/${it.total}</span><span class=mini><span style="width:${pct}%"></span></span>`}<span class=grow></span><span>${relDay(it.edited)}</span></div></div>`;
}
function renderDetail() {  // the task popup, over any page (the board, a terminal's side panel)
  if (!$('#tpop')) {
    document.body.insertAdjacentHTML('beforeend', '<div id=tpop hidden><div id=tdetail></div></div>');
    $('#tpop').addEventListener('mousedown', e => { if (e.target.id === 'tpop') closeDetail(); });  // a click outside the box
  }
  const it = items.find(i => i.path === detail);
  $('#tpop').hidden = !it; $('#tdetail').innerHTML = it ? reader(it, true) : '';
  bindEditor();
}
async function closeDetail() { if (!ed || await cancelEdit()) { detail = ''; renderBoard(); } }
addEventListener('keydown', e => { if (e.key === 'Escape' && detail && !e.target.closest('textarea.ed') && !$('#tpop').hidden) closeDetail(); });  // Esc in the editor cancels only the edit
function renderBoard() {
  renderDetail();
  if (!$('#kanban')) return;
  const list = items.filter(it => it.kind === 'task' && (W.tscope === '*' || it.scope === W.tscope) && matches(it, W.tq)).sort(byEdited);
  $('#kanban').innerHTML = STATES.map(st => {
    const col = list.filter(it => it.state === st);
    return `<div class=kcol data-st=${st}><div class=kh><span class="kdot ${st}"></span>${LABEL[st]}<span class=kn>${col.length}</span>`
      + `<button class=ib data-new=${st} title="new task here"><i class="i i-plus"></i></button></div>`
      + `<div class=kl>${col.map(kcard).join('') || '<p class=kempty>Drop a task here</p>'}</div></div>`;
  }).join('');
  $('#tscope').innerHTML = scopeOptions(W.tscope);
  $('#tcount').textContent = `${list.length} task${list.length === 1 ? '' : 's'}`;
  if ($('#tq') !== document.activeElement) $('#tq').value = W.tq;
}
// Drop on another column: change the status, then offer an agent session that knows about the change.
async function moveTask(path, st, at) {
  const it = items.find(i => i.path === path);
  if (!it || it.state === st) return;
  if (ed && ed.path === path && !(await cancelEdit())) return;
  const res = await post('/item/status', {path, state: st});
  await handle(res);
  if (!res.moved || !AGENT) return;
  const {from, to} = res.moved;
  if (await ask({title: `${it.title}: ${LABEL[from]} → ${LABEL[to]}`, ok: 'Start session', at,
                 body: `Start a new ${AGENT.label} session? It is told the status changed and checks the task, its tickets, PRs and knowledge base pages against it.`}))
    post('/agent', {kind: 'task', name: itemName(it), extra: `Its status on the task board just changed from "${LABEL[from]}" to "${LABEL[to]}". `
      + 'Take that into account: check the task file, its tickets, PRs and the knowledge base pages it links against the new status, update what needs it, and tell me what you changed or what is missing.'}).then(handle);
}
function boardMount() {
  const kb = $('#kanban');
  kb.addEventListener('dragstart', e => { const c = e.target.closest('.kcard'); if (!c) return; e.dataTransfer.setData('text/plain', c.dataset.path); c.classList.add('drag'); });
  kb.addEventListener('dragend', e => { e.target.closest('.kcard')?.classList.remove('drag'); kb.querySelectorAll('.over').forEach(c => c.classList.remove('over')); });
  kb.addEventListener('dragover', e => { const c = e.target.closest('.kcol'); if (!c) return; e.preventDefault();
    kb.querySelectorAll('.over').forEach(x => x !== c && x.classList.remove('over')); c.classList.add('over'); });
  kb.addEventListener('drop', e => { const c = e.target.closest('.kcol'); if (!c) return; e.preventDefault(); c.classList.remove('over');
    moveTask(e.dataTransfer.getData('text/plain'), c.dataset.st, {x: e.clientX, y: e.clientY}); });
  kb.addEventListener('click', e => {
    const tag = e.target.closest('.tag'); if (tag) { W.tq = tag.dataset.tag; saveW(); return renderBoard(); }
    const n = e.target.closest('[data-new]'); if (n) return newItem('task', n.dataset.new);
    const c = e.target.closest('.kcard'); if (!c) return;
    if (ed && ed.path !== c.dataset.path) return;  // finish the edit first
    detail = c.dataset.path; renderBoard();
  });
  $('#tq').addEventListener('input', e => { W.tq = e.target.value; saveW(); renderBoard(); });
  $('#tscope').addEventListener('change', e => { W.tscope = e.target.value; saveW(); renderBoard(); });
  $('#newtask').onclick = () => newItem('task', 'todo');
}
// ---- knowledge base: spaces (workspace, repos) | list (pages or files) | reader; pages link with [[page-name]] ----
let docs = [], docView = null, kbHist = [];  // docView: {path, data} of the item on screen (/kb/doc); kbHist: where links came from
const docCache = new Map();  // path -> /kb/doc result, for link previews
const FTYPE = {'.md': 'md', '.pdf': 'pdf', '.csv': 'csv', '.tsv': 'csv', '.xlsx': 'csv', '.xls': 'csv', '.png': 'img', '.jpg': 'img', '.jpeg': 'img',
               '.gif': 'img', '.svg': 'img', '.docx': 'doc', '.doc': 'doc', '.pptx': 'ppt', '.txt': 'txt', '.json': 'txt'};
const fsize = n => n < 1024 ? n + ' B' : n < 1048576 ? Math.round(n / 1024) + ' KB' : (n / 1048576).toFixed(1) + ' MB';
const pageTitle = d => d.title || d.name.split('/').pop();
const norm = s => s.toLowerCase().replace(/\.md$/, '').replace(/[\s_]+/g, '-');
function resolveLink(target, from, scope) {  // [[name]] or a relative .md path -> a page path ('' if none); the same space wins
  try { target = decodeURIComponent(target); } catch {}
  const pages = docs.filter(d => d.ext === '.md');
  if (/\.md$/i.test(target) && from) {
    const out = [];
    for (const p of (from.slice(0, from.lastIndexOf('/')) + '/' + target).split('/')) p === '..' ? out.pop() : p && p !== '.' && out.push(p);
    if (pages.some(d => d.path === out.join('/'))) return out.join('/');
  }
  const n = norm(target.split('/').pop()), hits = pages.filter(d => norm(d.name.split('/').pop()) === n || norm(d.title || '') === n);
  return (hits.find(d => d.scope === scope) || hits[0])?.path || '';
}
function wikiHtml(html, from, scope) {  // [[page]], [[page#part]], [[page|label]] -> in-page links (html is already escaped); not in code
  return html.split(/(<pre[\s\S]*?<\/pre>|<code>[\s\S]*?<\/code>)/).map((part, i) => i % 2 ? part : part.replace(/\[\[([^\]|#]+)(#[^\]|]*)?(?:\|([^\]]+))?\]\]/g, (m, t, h, label) => {
    const p = resolveLink(t.trim().replace(/&amp;/g, '&'), from, scope);
    return p ? `<a class=kbl data-kb="${esc(p)}" href="#">${label || esc(pageTitle(docs.find(d => d.path === p)))}</a>` : `<span class=kbmiss title="no page named ${t}">${label || t}</span>`;
  })).join('');
}
function wikiAnchors(el, from, scope) {  // relative [text](other.md) links in rendered pages open in the knowledge base too
  for (const a of el.querySelectorAll('.rd-b a[href]')) {
    const href = decodeURIComponent(a.getAttribute('href')).split('#')[0];
    if (/^[a-z]+:|^\//i.test(href) || !/\.md$/i.test(href)) continue;
    const p = resolveLink(href, from, scope);
    if (p) { a.dataset.kb = p; a.classList.add('kbl'); a.removeAttribute('target'); a.href = '#'; }
  }
}
const crumb = (scope, ...rest) => `<div class=rd-crumb>${kbHist.length ? '<a href="#" data-kbback>← Back</a><span class=sep>|</span>' : ''}${[esc(scopeName(scope)), ...rest].join(' <span>›</span> ')}</div>`;
const cell = c => /^https?:\/\/\S+$/.test(c.trim())  // a URL cell is a short link, not a tall column of text
  ? `<td><a href="${esc(c.trim())}" target=_blank title="${esc(c.trim())}">${esc(c.trim().split('/')[2].replace(/^www\./, ''))} ↗</a></td>` : `<td>${esc(c)}</td>`;
function docReader(d) {
  const v = docView && docView.path === d.path ? docView.data : null, url = '/kb/file?path=' + encodeURIComponent(d.path), page = d.ext === '.md';
  const acts = [AGENT ? `<button class="btn primary" data-ract=agent><i class="i i-agent"></i>Ask ${esc(AGENT.label)}</button>` : '',
    v && v.editable ? '<button class=btn data-ract=edit><i class="i i-edit"></i>Edit</button>' : '',
    `<a class=btn href="${url}" target=_blank>${page ? 'Raw' : 'Open file'} ↗</a>`,
    '<span class=grow></span><button class="btn ghost" data-ract=remove title="move to the Trash"><i class="i i-x"></i>Remove</button>'];
  const t = v && v.table;
  const body = ed && ed.path === d.path
    ? `<textarea class=ed></textarea><div class=act><button class=primary data-ed=save>Save</button><button data-ed=cancel>Cancel</button><span class=meta>Ctrl+S saves · Esc cancels · link pages with [[page-name]]</span></div>`
    : !v ? '<p class=meta>loading…</p>' : v.error ? `<p class=err>${esc(v.error)}</p>`
    : v.html ? `<div class=rd-b>${wikiHtml(v.html, d.path, d.scope)}</div>`
    : t ? `<div class=rd-table><table><thead><tr>${t[0].map(c => `<th>${esc(c)}</th>`).join('')}</tr></thead><tbody>`
        + t.slice(1).map(r => `<tr>${r.map(cell).join('')}</tr>`).join('') + `</tbody></table></div>`
        + (v.more ? `<p class=meta>First ${t.length - 1} rows of ${v.more}. Open the file for all.</p>` : '')
    : v.text != null ? `<pre class=rd-pre>${esc(v.text)}</pre>`
    : v.embed === 'pdf' ? `<iframe class=rd-frame src="${url}"></iframe>` : v.embed === 'image' ? `<img class=rd-img src="${url}" alt="">`
    : `<div class=kbempty>No preview for this file type.<br><a href="${url}" target=_blank>Open it</a></div>`;
  const back = page ? docs.filter(x => x.path !== d.path && (x.links || []).some(l => resolveLink(l, x.path, x.scope) === d.path)) : [];
  const dir = d.name.includes('/') ? d.name.slice(0, d.name.lastIndexOf('/')) : '';
  return `<div class=reader data-path="${esc(d.path)}">${crumb(d.scope, page ? 'Pages' : 'Files', ...(dir ? [esc(dir)] : []))}`
    + `<div class=rd-t>${esc(pageTitle(d))}</div><div class=rd-m>${page ? '' : `<span>${fsize(d.size)}</span>`}<span title="${esc(d.edited)}">edited ${relDay(d.edited)}</span>`
    + `${page ? `<span class=rd-file>${esc(d.name)}</span>` : ''}</div>${page ? tagsHtml({tags: d.tags || []}) : ''}`
    + `<div class=rd-a>${acts.join('')}</div>${body}`
    + (back.length ? `<div class=rd-back><b>Linked from</b>${back.map(x => `<a class=kbl data-kb="${esc(x.path)}" href="#">${esc(pageTitle(x))}</a>`).join('')}</div>` : '')
    + `<div class=rd-p>${esc(d.path)}</div></div>`;
}
function kbLists() {  // pages and files of the picked space that match the search
  const inSpace = x => W.nscope === '*' || x.scope === W.nscope, words = W.nq.toLowerCase().split(/\s+/).filter(Boolean);
  const hit = d => words.every(w => d.path.toLowerCase().includes(w) || (d.text || '').includes(w) || (d.title || '').toLowerCase().includes(w) || (d.tags || []).some(t => t.includes(w)));
  const mine = docs.filter(d => inSpace(d) && hit(d));
  return {pages: mine.filter(d => d.ext === '.md').sort((a, b) => pageTitle(a).localeCompare(pageTitle(b))),
          files: mine.filter(d => d.ext !== '.md').sort((a, b) => a.name.localeCompare(b.name))};
}
function renderKB() {
  if (!$('#nlist')) return;
  if (!['pages', 'files'].includes(W.ntab)) W.ntab = 'pages';
  const {pages, files} = kbLists(), all = W.nscope === '*';
  const count = s => docs.filter(d => s === '*' || d.scope === s).length;  // spaces: all, the workspace, each repo
  $('#nspaces').innerHTML = ['*', ...scopes].map(s => `<div class="sp${s === W.nscope ? ' on' : ''}" data-space="${esc(s)}">`
    + `<span class="sic${s === '*' ? ' all' : s ? '' : ' ws'}">${s === '*' ? '∗' : esc(scopeName(s)[0].toUpperCase())}</span>`
    + `<span class=spn>${s === '*' ? 'All spaces' : esc(scopeName(s))}</span><span class=n>${count(s) || ''}</span></div>`).join('');
  $('#ntabs').querySelectorAll('button').forEach(b => {
    b.classList.toggle('on', b.dataset.v === W.ntab);
    b.querySelector('.kn').textContent = (b.dataset.v === 'pages' ? pages : files).length;
  });
  const list = W.ntab === 'pages' ? pages : files;
  if (!docs.some(x => x.path === W.sel)) W.sel = list[0]?.path || '';
  const chip = x => all ? `<span class=kscope>${esc(scopeName(x.scope))}</span>` : '';
  const page = d => `<div class="kr${d.path === W.sel ? ' on' : ''}" data-path="${esc(d.path)}"><div class=krx>`
    + `<div class=kr1><span class=krt>${esc(pageTitle(d))}</span><span class=krw>${relDay(d.edited)}</span></div>`
    + `<div class="kr2 krs">${esc(d.summary || '')}</div>`
    + ((d.tags || []).length || all ? `<div class=kr2>${chip(d)}${(d.tags || []).slice(0, 3).map(t => '#' + esc(t)).join(' ')}</div>` : '') + '</div></div>';
  const file = d => {
    const dir = d.name.includes('/') ? d.name.slice(0, d.name.lastIndexOf('/') + 1) : '';
    return `<div class="kr${d.path === W.sel ? ' on' : ''}" data-path="${esc(d.path)}"><span class="fbadge ${FTYPE[d.ext] || ''}">${esc(d.ext.slice(1, 5) || 'file')}</span>`
      + `<div class=krx><div class=kr1><span class=krt title="${esc(d.name)}">${esc(d.name.slice(dir.length))}</span></div>`
      + `<div class=kr2>${chip(d)}${dir ? esc(dir) + ' · ' : ''}${fsize(d.size)} · ${relDay(d.edited)}</div></div></div>`;
  };
  $('#nlist').innerHTML = list.map(W.ntab === 'pages' ? page : file).join('')
    || `<div class=kbempty>${W.nq ? 'Nothing matches.' : W.ntab === 'pages' ? 'No pages here yet.' : 'No files yet.<br>Drop files here or use Upload.'}</div>`;
  $('#kbadd').innerHTML = W.ntab === 'pages' ? '<i class="i i-plus"></i>New page' : '<i class="i i-up"></i>Upload files';
  $('#kbadd').title = `into ${all ? 'the workspace' : scopeName(W.nscope)}`;
  if ($('#nq') !== document.activeElement) $('#nq').value = W.nq;
  const d = docs.find(x => x.path === W.sel);
  $('#nread').innerHTML = d ? docReader(d) : '<div class="kbempty big">Pick a page or a file on the left.</div>';
  if (d) wikiAnchors($('#nread'), d.path, d.scope);
  if (d && (!docView || docView.path !== d.path)) {
    const path = d.path; docView = {path, data: null};
    fetch('/kb/doc?path=' + encodeURIComponent(path)).then(r => r.json()).then(data => { docCache.set(path, data); if (docView.path === path) { docView.data = data; renderKB(); } });
  }
  bindEditor();
}
async function upload(files) {
  const scope = W.nscope === '*' ? '' : W.nscope;  // the space picked on the left, else the workspace
  for (const f of files) {
    const b64 = await new Promise(r => { const fr = new FileReader(); fr.onload = () => r(fr.result.split(',')[1] || ''); fr.readAsDataURL(f); });
    await post('/kb/upload', {scope, name: f.name, b64}).then(handle);
  }
  W.ntab = 'files'; saveW(); renderKB();
}
async function kbPick(path, viaLink) {
  if (!path || path === W.sel) return;
  if (ed && !(await cancelEdit())) return;
  if (viaLink && W.sel) kbHist.push(W.sel); else if (!viaLink) kbHist = [];
  const d = docs.find(x => x.path === path);
  if (d) W.ntab = d.ext === '.md' ? 'pages' : 'files';
  W.sel = path; saveW(); renderKB();
  $('#nlist .kr.on')?.scrollIntoView({block: 'nearest'}); $('#nread').scrollTop = 0;
}
function kbMount() {
  $('#nspaces').addEventListener('click', e => { const s = e.target.closest('[data-space]'); if (s) { W.nscope = s.dataset.space; saveW(); renderKB(); } });
  $('#ntabs').addEventListener('click', e => { const b = e.target.closest('[data-v]'); if (b) { W.ntab = b.dataset.v; W.sel = ''; saveW(); renderKB(); } });
  $('#nlist').addEventListener('click', e => kbPick(e.target.closest('.kr')?.dataset.path));
  $('#nread').addEventListener('click', e => {
    const tag = e.target.closest('.tag'); if (tag) { W.nq = tag.dataset.tag; W.ntab = 'pages'; saveW(); renderKB(); }
    if (e.target.closest('[data-kbback]')) { e.preventDefault(); const p = kbHist.pop(); if (p) { W.sel = p; saveW(); renderKB(); } }
  });
  $('#nq').addEventListener('input', e => { W.nq = e.target.value; saveW(); renderKB(); });
  $('#kbadd').onclick = () => W.ntab === 'pages' ? newPage() : $('#kbfile').click();
  $('#kbfile').onchange = e => { upload([...e.target.files]); e.target.value = ''; };
  const kb = $('.kb');
  kb.addEventListener('dragover', e => { if ([...e.dataTransfer.types].includes('Files')) { e.preventDefault(); kb.classList.add('drop'); } });
  kb.addEventListener('dragleave', e => { if (!kb.contains(e.relatedTarget)) kb.classList.remove('drop'); });
  kb.addEventListener('drop', e => { if (!e.dataTransfer.files.length) return; e.preventDefault(); kb.classList.remove('drop'); upload([...e.dataTransfer.files]); });
}
function newPage() {
  const scope = W.nscope === '*' ? '' : W.nscope;
  ask({title: `New page in ${scopeName(scope)}`, body: 'A short topic name; it becomes the file name and [[link]] name.', text: true, placeholder: 'title', ok: 'Create'})
    .then(title => { if (title && title.trim()) post('/kb/new', {scope, title}).then(handle); });
}
// Links to pages, anywhere (pages, tasks): click opens the page in the knowledge base, hover shows a preview.
document.addEventListener('click', e => {
  const a = e.target.closest('a[data-kb]'); if (!a) return;
  e.preventDefault(); $('#kbpop').hidden = true;
  if ($('#kb').hidden) { show('kb'); kbHist = []; }
  kbPick(a.dataset.kb, true);
});
let popTimer;
document.addEventListener('mouseover', e => {
  const a = e.target.closest('a[data-kb]'); if (!a) return;
  clearTimeout(popTimer);
  popTimer = setTimeout(async () => {
    const path = a.dataset.kb, d = docs.find(x => x.path === path); if (!d) return;
    const v = docCache.get(path) || await (await fetch('/kb/doc?path=' + encodeURIComponent(path))).json(); docCache.set(path, v);
    const pop = $('#kbpop'), r = a.getBoundingClientRect();
    pop.innerHTML = `<div class=pt>${esc(pageTitle(d))}</div><div class=pm>${esc(scopeName(d.scope))} · edited ${relDay(d.edited)}</div>`
      + `<div class=pb>${v.html ? wikiHtml(v.html, path, d.scope) : esc(d.summary || '')}</div>`;
    pop.hidden = false;
    pop.style.left = Math.min(r.left, innerWidth - pop.offsetWidth - 12) + 'px';
    pop.style.top = (r.bottom + 6 + pop.offsetHeight > innerHeight ? r.top - pop.offsetHeight - 6 : r.bottom + 6) + 'px';
  }, 350);
});
document.addEventListener('mouseout', e => { if (e.target.closest('a[data-kb]')) { clearTimeout(popTimer); $('#kbpop').hidden = true; } });
document.addEventListener('keydown', e => {  // ↑/↓ walk the list of the knowledge base in view
  if (!['ArrowDown', 'ArrowUp'].includes(e.key) || $('#kb')?.hidden || e.target.closest('input,textarea,select,.term')) return;
  const rows = [...document.querySelectorAll('#nlist .kr')], i = rows.findIndex(r => r.classList.contains('on'));
  const next = rows[Math.max(0, Math.min(rows.length - 1, i + (e.key === 'ArrowDown' ? 1 : -1)))];
  if (next) { e.preventDefault(); kbPick(next.dataset.path); }
});
hooks.show.push(id => { if (id !== 'kb') return; if (!$('.kb').dataset.mounted) { $('.kb').dataset.mounted = 1; kbMount(); } loadItems(); });
// ---- shared: reader buttons, editor, new items ----
document.addEventListener('click', async e => {
  const b = e.target.closest('.reader [data-ract], .reader [data-ed]'); if (!b || b.tagName === 'SELECT') return;
  if (b.dataset.ed) return b.dataset.ed === 'save' ? saveEdit() : cancelEdit();
  const path = b.closest('.reader').dataset.path, it = items.find(i => i.path === path) || docs.find(d => d.path === path); if (!it) return;
  const a = b.dataset.ract;
  if (a === 'agent') post('/agent', it.kind ? {kind: 'task', name: itemName(it)} : {kind: 'doc', name: path}).then(handle);
  else if (a === 'remove') { if (await ask({title: `Remove "${it.name}"?`, body: 'It goes to the Trash.', ok: 'Remove', danger: true})) post('/kb/remove', {path}).then(handle); }
  else if (a === 'edit') startEdit(path);
  else if (a === 'close') closeDetail();
});
document.addEventListener('change', e => {
  const el = e.target;
  if (el.matches('.reader select[data-ract=state]')) {
    const r = el.getBoundingClientRect(); moveTask(el.closest('.reader').dataset.path, el.value, {x: r.left, y: r.bottom + 4});
  } else if (el.matches('.reader input[type=checkbox][data-line]')) {
    el.closest('li').classList.toggle('checked', el.checked);
    post('/item/check', {path: el.closest('.reader').dataset.path, line: +el.dataset.line, checked: el.checked}).then(handle);
  }
});
function newItem(kind, state) {
  const scope = W.tscope === '*' ? '' : W.tscope;  // the repo picked in the panel, else the workspace
  ask({title: `New task (${LABEL[state]}) in ${scopeName(scope)}`, text: true, placeholder: 'title', ok: 'Create'})
    .then(title => { if (title && title.trim()) post('/item/new', {kind, title, scope, state}).then(handle); });
}
async function startEdit(path) {
  if (ed && !(await cancelEdit())) return;
  const res = await post('/item/raw', {path});
  if (res.toast) return toast(res.toast);
  ed = {path, text: res.text, orig: res.text, mtime: res.mtime};
  renderAll();
}
async function cancelEdit() {
  if (ed && ed.text !== ed.orig && !(await ask({title: 'Discard your changes?', ok: 'Discard', danger: true}))) return false;
  ed = null; renderAll(); return true;
}
async function saveEdit() {
  const res = await post('/item/save', {path: ed.path, text: ed.text, mtime: ed.mtime});
  if (res.toast && res.toast.kind === 'err') return toast(res.toast);
  ed = null; handle(res);
}
document.addEventListener('keydown', e => {
  const q = [$('#tq'), $('#nq')].find(q => q && !q.closest('main').hidden);  // the search of the board in view
  if (e.key === '/' && q && !e.target.closest('input,textarea,select')) { e.preventDefault(); q.focus(); }
});
hooks.handlers.push(async res => {
  if (res.items || res.docs) await loadItems();
  if (res.open) {
    if (items.some(i => i.path === res.open)) detail = res.open; else { W.sel = res.open; W.nq = ''; W.ntab = res.open.endsWith('.md') ? 'pages' : 'files'; saveW(); }
    renderAll();
    if (res.edit) startEdit(res.open);
  }
});
hooks.refresh.push(() => loadItems());
es.addEventListener('work', () => loadItems());  // task or doc files changed on disk (the server watches the folders)
hooks.agentChange.push(() => renderAll());  // button labels
hooks.busy.push(() => !!ed);  // the page does not reload itself under the editor
hooks.viz.kanban = {label: 'Task board', render(el) {
  if (el.dataset.mounted) return;
  el.dataset.mounted = 1; el.innerHTML = TASKS_BODY; boardMount(); loadItems();
}};
// ---- side panel in repo agent tabs: that repo's open tasks or knowledge base pages, right of the terminal ----
const SIDE_ORDER = ['doing', 'todo', 'backlog', 'done'];
let side = {repos: {}, open: {}};  // /api/side: repo -> folder; tab id -> 'tasks' or 'notes' (kept in state.json)
const sideRepo = t => t.agent && !t.tag ? Object.keys(side.repos).find(n => t.cwd === side.repos[n] || t.cwd.startsWith(side.repos[n] + '/')) : undefined;
function sideMount(t, id) {
  const repo = sideRepo(t); if (!repo || t.side) return;
  t.side = {repo, id};
  t.el.classList.add('hasside');
  t.el.insertAdjacentHTML('beforeend', '<div class=sidep hidden></div><div class=srail>'
    + SIDE_VIEWS.map(v => `<button data-side=${v} title="${v === 'tasks' ? 'open tasks' : 'knowledge base pages'} of ${esc(repo)}">${v === 'tasks' ? 'Tasks' : 'Notes'}</button>`).join('') + '</div>');
  t.el.querySelector('.srail').addEventListener('click', e => {
    const b = e.target.closest('[data-side]'); if (!b) return;
    const view = side.open[id] === b.dataset.side ? '' : b.dataset.side;
    if (view) side.open[id] = view; else delete side.open[id];
    renderSide(t); t.fit.fit(); post('/side', {id: +id, view});
  });
  t.el.querySelector('.sidep').addEventListener('pointerdown', e => {  // drag the left edge; one width for all tabs
    if (!e.target.closest('.sgrip')) return;
    e.preventDefault();
    const p = e.currentTarget, w0 = p.offsetWidth, x0 = e.clientX;
    p.classList.add('drag'); p.setPointerCapture(e.pointerId);
    const move = ev => sideWidth(w0 + x0 - ev.clientX, t);
    p.addEventListener('pointermove', move);
    p.addEventListener('pointerup', () => { p.removeEventListener('pointermove', move); p.classList.remove('drag'); localStorage.setItem('sideW', side.w); }, {once: true});
  });
  renderSide(t);
}
function sideWidth(w, t) {  // 200 px up to 70% of the tab
  side.w = Math.round(Math.max(200, Math.min(w, t.el.clientWidth * 0.7)));
  document.documentElement.style.setProperty('--sidew', side.w + 'px');
  t.fit.fit();
}
function renderSide(t) {
  const {repo, id} = t.side, view = side.open[id] || '', p = t.el.querySelector('.sidep');
  t.el.querySelectorAll('.srail button').forEach(b => b.classList.toggle('on', b.dataset.side === view));
  p.hidden = !view; if (!view) return;
  if (p.dataset.view !== view) {  // the head once per view, so typing in the search keeps its focus over live updates
    p.dataset.view = view;
    p.innerHTML = `<div class=sgrip title="drag to resize"></div><div class=sh>${esc(repo)} · ${view === 'tasks' ? 'Tasks' : 'Notes'}</div>`
      + (view === 'tasks' ? `<div class=sf><input class=sq type=search placeholder="Search tasks" value="${esc(t.side.q || '')}"><select class=sst title="status">`
        + [['open', 'Open'], ...STATES.map(s => [s, LABEL[s]]), ['all', 'All']].map(([v, l]) => `<option value=${v}${v === (t.side.st || 'open') ? ' selected' : ''}>${l}</option>`).join('')
        + '</select></div>' : '') + '<div class=sl></div>';
    p.querySelector('.sf')?.addEventListener('input', () => { t.side.q = p.querySelector('.sq').value; t.side.st = p.querySelector('.sst').value; renderSide(t); });
  }
  const st = t.side.st || 'open', shown = i => st === 'all' || (st === 'open' ? i.status === 'open' : i.state === st);
  const rows = view === 'tasks'
    ? items.filter(i => i.scope === repo && i.kind === 'task' && shown(i) && matches(i, t.side.q || ''))
        .sort((a, b) => SIDE_ORDER.indexOf(a.state) - SIDE_ORDER.indexOf(b.state) || byEdited(a, b))
        .map(i => `<a href="#" data-task="${esc(i.path)}" title="${esc(i.name)}"><div class=s1><span class="kdot ${i.state}"></span>${kid(i)}${esc(i.title)}</div>`
          + `<div class=s2>${[LABEL[i.state], i.total ? `${i.done}/${i.total} done` : '', relDay(i.edited), ...i.tags.map(t => '#' + t)].filter(Boolean).map(esc).join(' · ')}</div>`
          + (i.step ? `<div class=s2>next: ${esc(i.step)}</div>` : '') + '</a>')
    : docs.filter(d => d.scope === repo && d.ext === '.md').sort((a, b) => pageTitle(a).localeCompare(pageTitle(b)))
        .map(d => `<a href="#" data-kb="${esc(d.path)}" title="${esc(d.name)}"><div class=s1>${esc(pageTitle(d))}</div>`
          + (d.summary ? `<div class=s2>${esc(d.summary)}</div>` : '')
          + `<div class=s2>${[relDay(d.edited), ...(d.tags || []).map(t => '#' + t)].map(esc).join(' · ')}</div></a>`);
  p.querySelector('.sl').innerHTML = rows.join('') || `<p class=meta>${view === 'tasks' ? 'No tasks.' : 'No pages.'}</p>`;
}
function renderSides() { for (const t of Object.values(hooks.tabsets.term || {})) if (t.side) renderSide(t); }
hooks.termAdd.push((t, m) => sideMount(t, String(m.id)));
if (+localStorage.getItem('sideW')) document.documentElement.style.setProperty('--sidew', localStorage.getItem('sideW') + 'px');
fetch('/api/side').then(r => r.json()).then(d => {  // tabs that came before the answer get their panel now
  side = d;
  for (const [id, t] of Object.entries(hooks.tabsets.term || {})) sideMount(t, id);
  loadItems();
});
document.addEventListener('click', async e => {  // a task in a side panel opens in the popup, over the terminal
  const a = e.target.closest('a[data-task]'); if (!a) return;
  e.preventDefault();
  if (ed && ed.path !== a.dataset.task && !(await cancelEdit())) return;
  detail = a.dataset.task;
  renderBoard();
});
"""
JS = f"const TASKS_BODY = {json.dumps(TASKS_BODY)}, SIDE_VIEWS = {json.dumps(SIDE_VIEWS)};\n" + JS
