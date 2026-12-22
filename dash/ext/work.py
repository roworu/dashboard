"""Tasks (a board: backlog, todo, doing, done) and the knowledge base (a wiki of pages and files, its own page).

Tasks are markdown files in <task_dir>/open and /done. The knowledge base is the doc folder: markdown pages that link
each other with [[page-name]], and any other files.
Each project has its own; each repo has its own under <repo_dir>/<repo>/ (same folder names). All of it lives in the
project's folder in the store (core.home), never in the project. Paths are project paths (core.path):
"<project>/tasks/open/x.md". A scope is a project ("<project>") or one of its repos
("<project>/<repo>"); in single mode (an agent's MCP server) "" and "<repo>"."""

import base64
import csv
import fcntl
import json
import mimetypes
import os
import re
import shutil
import threading
import time
from pathlib import Path

from dash import core
from dash.core import (
    CHECK,
    COND,
    PROJECTS,
    PROMPTS_DIR,
    TOOLS,
    Target,
    bump,
    clean,
    conf,
    home,
    is_secret,
    join,
    path,
    prompt,
    prompt_file,
    rel,
    render_md,
    HOMES,
    notes_file,
    rules,
    saved_store,
    set_setting,
    setting,
    split,
    toast,
)
from dash.ext.repos import repo_dir, repos, repos_dir
from dash.ext.terminals import TERMS

CONF = conf(__name__)
TASKS = CONF.get("task_dir", "tasks")  # folders in the project's store folder
DOCS = CONF.get("doc_dir", "docs")
REPO_DIR = CONF.get("repo_dir", "repos")
OLD_DIR = ".dashboard"  # where projects kept tasks, docs, repos and AGENTS.md (or links to the store) before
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
PROMPTS = {  # prompts/<name> files Settings → Prompts edits: what each is for
    "AGENTS.md": "Main prompt of every agent tab: what the dashboard is and how to use it; a project's notes (Settings → Projects) go below it. $name, $repos, $repos_line, $docs, $repo_docs, $home, $defaults, $code",
    "task.md": "First message of a task's agent tab: $path",
    "doc.md": "First message of a page's agent tab: $path",
    "pr.md": "First message of a PR's agent tab: $owner, $repo, $n",
    "handoff.md": "Message of an agent tab another one starts (MCP tab_new): $task, $context, $done_when",
}
_write_lock = threading.Lock()
WATCH_EVERY = conf("timing").get("watch_every", 2)  # seconds between looks at the task and doc folders
_files = {"sig": frozenset(), "n": 0}  # what the folders held at the last look; n counts the changes seen
SIDE_VIEWS = ("tasks", "notes")  # what the side panel of a repo agent tab shows


def spaces(project: str | None = None) -> dict[str, tuple[str, str]]:
    """Scope (a project, or "<project>/<repo>") -> its task and doc folders as project paths; of one project, or all open ones."""
    out = {}
    for pr in [project] if project is not None else list(PROJECTS):
        d = repos_dir(pr)
        names = {p.name for p in d.iterdir() if (p / ".git").exists()} if d.is_dir() else set()
        names |= {p.name for p in (home(pr) / REPO_DIR).glob("*") if p.is_dir()}
        out[pr] = (join(pr, TASKS), join(pr, DOCS))
        out |= {join(pr, n): (join(pr, f"{REPO_DIR}/{n}/{Path(TASKS).name}"), join(pr, f"{REPO_DIR}/{n}/{Path(DOCS).name}"))
                for n in sorted(names)}
    return out


def scopes(project: str | None = None) -> dict[str, str]:
    """Scope -> task folder as a project path."""
    return {sc: t for sc, (t, _) in spaces(project).items()}


def scope_dir(scope: str) -> Path | None:
    """The folder an agent for a scope runs in: the project's, or the repo's."""
    return PROJECTS[scope] if scope in PROJECTS else repo_dir(scope)


def project_path(rel_: str) -> str:
    """A project path as an agent should read it: the full path in the store."""
    return str(path(rel_))


def item_scope(rel: str) -> str | None:
    """Scope of a task path ("" = workspace), or None if rel is not one."""
    m = ITEM.fullmatch(rel or "")
    return next((sc for sc, d in scopes().items() if m[1] == d), None) if m else None


def item_path(rel: str) -> Path | None:
    """Path of a task or markdown page, or None if rel is not one."""
    if item_scope(rel) is None and (doc_scope(rel) is None or not rel.endswith(".md")):
        return None
    p = path(rel)
    return p if p.is_file() else None


def doc_dirs() -> dict[str, str]:
    """Scope -> document folder as a project path."""
    return {sc: d for sc, (_, d) in spaces().items()}


def doc_scope(rel: str, dirs: dict[str, str] | None = None) -> str | None:
    """Scope of a document path inside a doc folder (no hidden parts, no ..), else None."""
    p = Path(rel)
    if (
        not rel
        or p.is_absolute()
        or any(x.startswith(".") for x in p.parts)
        or ".." in p.parts
    ):
        return None
    return next((sc for sc, d in (dirs or doc_dirs()).items() if rel.startswith(d + "/")), None)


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
    """Every page and file of the knowledge base, projects and repos (hidden files and folders skipped)."""
    out = []
    dirs = doc_dirs()
    for sc, d in dirs.items():
        base = path(d)
        for f in sorted(base.rglob("*")) if base.is_dir() else ():
            rel = f"{d}/{f.relative_to(base).as_posix()}"
            if f.is_file() and doc_scope(rel, dirs) is not None:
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
    if path(rel).exists():
        return toast("err", f"{rel} already exists")
    path(rel).parent.mkdir(parents=True, exist_ok=True)
    now = time.strftime("%Y-%m-%d %H:%M")
    path(rel).write_text(
        f"---\ntags: []\ncreated: {now}\nedited: {now}\n---\n# {title}\n\nOne line: what this page is about.\n"
    )
    return {"docs": True, "open": rel, "edit": True}


def doc_view(rel: str) -> dict:
    """What the reader shows for a document: rendered markdown, text, or how to embed the raw file."""
    if doc_scope(rel) is None or not (p := path(rel)).is_file():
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
    if doc_scope(rel) is None or not (p := path(rel)).is_file():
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
    path(d).mkdir(parents=True, exist_ok=True)
    p, n = path(d) / name, 1
    while p.exists():
        n += 1
        p = p.with_name(f"{Path(name).stem}-{n}{Path(name).suffix}")
    p.write_bytes(data)
    return toast(
        "ok", f"Uploaded {p.name}", d, docs=True, open=f"{d}/{p.name}"
    )


def doc_remove(rel: str) -> dict:
    """Move a document to the Trash (~/.Trash), or delete it where there is none."""
    if doc_scope(rel) is None or not (p := path(rel)).is_file():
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
    """A document (name = its path): the agent in its project or repo, told to read it."""
    sc = doc_scope(name)
    cwd = scope_dir(sc) if sc is not None else None
    if not cwd or not path(name).is_file():
        raise ValueError(f"unknown document: {name}")
    return Target(cwd, Path(name).stem, prompt("doc.md", path=project_path(name)))


def parse_item(p: Path, scope: str | None = None, rel_: str = "") -> dict:
    """Everything the Tasks board needs about one task file (rel_: its project path); scope is looked up when not given."""
    raw = p.read_text(errors="replace")
    lines = raw.splitlines()
    meta, start = front(raw)
    meta = meta or {}
    rows = list(enumerate(lines))[start:]
    rel_ = rel_ or rel(p)
    scope = item_scope(rel_) if scope is None else scope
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
        "path": rel_,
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
    """All tasks, open and done, of the open projects and their repos."""
    return [
        parse_item(p, sc, f"{d}/{s}/{p.name}")
        for sc, d in scopes().items()
        for s in ("open", "done")
        for p in sorted((path(d) / s).glob("*.md"))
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
    if path(new).exists():
        return toast("err", f"{new} already exists")
    path(new).parent.mkdir(parents=True, exist_ok=True)
    p.rename(path(new))
    fixed = 0
    slug, old_in, new_in = split(rel)[0], split(rel)[1], split(new)[1]  # links in files are paths in the store folder
    for f in home(slug).rglob("*.md"):
        text = f.read_text(errors="replace")
        if old_in in text:
            f.write_text(text.replace(old_in, new_in))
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
        p = path(rel)
    with _write_lock:
        p.write_text(
            touch_edited(
                set_meta(p.read_text(), "status", "" if state == "done" else state)
            )
        )
    return {"items": True, "moved": {"path": rel, "from": old, "to": state}}


def task_ids(project: str) -> list[int]:
    """The `id:` numbers of every task, open and done, in a project and its repos."""
    out = []
    for d in scopes(project).values():
        for s in ("open", "done"):
            for p in (path(d) / s).glob("*.md"):
                n = (front(p.read_text(errors="replace"))[0] or {}).get("id", "")
                if n.isdigit():
                    out.append(int(n))
    return out


def next_id(project: str) -> int:
    """The number for a new task: one more than the highest, so a number (#12) names one task in the project."""
    return max(task_ids(project), default=0) + 1


def item_new(title: str, scope: str = "", state: str = "") -> dict:
    """Create a new task in the open/ folder of a project or a repo and open it in the editor."""
    title = title.strip()
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:60] or "untitled"
    d = scopes().get(scope)
    if not d:
        return toast("err", f"unknown repo: {scope}")
    rel = f"{d}/open/{time.strftime('%Y-%m-%d')}_{slug}.md"
    if path(rel).exists():
        return toast("err", f"{rel} already exists")
    path(rel).parent.mkdir(parents=True, exist_ok=True)
    now = time.strftime("%Y-%m-%d %H:%M")
    body = "- [ ] \n"
    status = f"status: {state}\n" if state in STATES[:3] else ""
    project = split(rel)[0]
    # Two new tasks at once must not get the same number: the page and each agent's MCP server are separate processes.
    path(join(project, TASKS)).mkdir(parents=True, exist_ok=True)
    with open(path(join(project, TASKS)) / ".ids.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path(rel).write_text(
            f"---\nid: {next_id(project)}\ntags: []\n{status}created: {now}\nedited: {now}\n---\n# {title}\n\n{body}"
        )
    return {"items": True, "open": rel, "edit": True}


def task_target(name: str) -> Target:
    """A task (name = <scope>/<file>, or <file> in single mode's ""): the agent in its project or repo, told to continue it."""
    scope, _, file = name.rpartition("/")
    d = scopes().get(scope)
    cwd = scope_dir(scope) if d else None
    found = next((f"{d}/{s}/{file}" for s in ("open", "done") if path(f"{d}/{s}/{file}").is_file()), "") if d else ""
    if not cwd or not file or not found:
        raise ValueError(f"unknown task: {name}")
    title = re.sub(r"^\d{4}-\d{2}-\d{2}_", "", Path(file).stem)
    return Target(cwd, title, prompt("task.md", path=project_path(found)))


TARGETS = {"task": task_target, "doc": doc_target}


def main_prompt(project: str) -> str:
    """The main prompt of a project's agent tabs (what the dashboard is, how to use it): the AGENTS.md prompt, filled in."""
    root = PROJECTS[project]
    repos = conf("repos").get("dir", "repos")
    line = (
        f"Repos in `{repos}/` are read-only in a root session: read them, but never edit, commit, push or open PRs from here."
        if (root / repos).is_dir()
        else "The git repos in this folder are read-only in a root session: read them, but never edit, commit, push or open PRs from here."
    )
    return prompt(
        "AGENTS.md",
        name=root.name,
        docs=str(path(join(project, DOCS))),
        repo_docs=str(path(join(project, REPO_DIR))) + f"/<repo>/{Path(DOCS).name}",
        repos=f"`{repos}/`" if (root / repos).is_dir() else "a git repo in this folder",
        repos_line=line,
        home=str(home(project)),
        defaults=str(TOOLS / "defaults.toml"),
        code=str(TOOLS),
    ) + "\n"


def agent_rules(project: str) -> Path:
    """Write the system prompt for a new agent tab: the main prompt, then the project's notes if it has any. It is a copy
    outside the project (core.rules), made again at each start, so edits reach the next tab."""
    nf = notes_file(project)
    notes = nf.read_text().strip() if nf.is_file() else ""
    p = rules(project)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(main_prompt(project) + (f"\n## Notes for this project\n\n{notes}\n" if notes else ""))
    return p


def prompts_info() -> dict:
    """The dashboard's prompts Settings → Prompts edits (the text in use, its file, the default) and each open project's notes."""
    ps = [{"name": n, "about": about, "text": (text := prompt_file(n).read_text()), "file": str(prompt_file(n)), "default": str(PROMPTS_DIR / n),
           "custom": text.strip() != (PROMPTS_DIR / n).read_text().strip()} for n, about in PROMPTS.items()]
    nf = {s: notes_file(s) for s in list(PROJECTS)}
    pr = [{"slug": s, "name": PROJECTS[s].name, "path": str(PROJECTS[s]), "home": str(home(s)), "file": str(f),
           "text": f.read_text() if f.is_file() else ""} for s, f in nf.items()]
    return {"prompts": ps, "projects": pr}


def prompt_save(q: dict) -> dict:
    """Save a prompt in the store; empty text puts back the default from prompts/."""
    name, text = str(q.get("name", "")), str(q.get("text", ""))
    if name not in PROMPTS:
        return toast("err", f"unknown prompt: {name}")
    own = prompt_file(name)
    own.write_text(text.rstrip() + "\n" if text.strip() else (PROMPTS_DIR / name).read_text())
    return toast("ok", f"Saved {name}" if text.strip() else f"{name}: back to the default", str(own), reload=True)


def notes_save(q: dict) -> dict:
    """Save a project's notes for its agent tabs; empty text removes them (its tabs get the main prompt only)."""
    slug, text = str(q.get("slug", "")), str(q.get("text", ""))
    if slug not in PROJECTS:
        return toast("err", f"unknown project: {slug}")
    if text.strip():
        notes_file(slug).write_text(text.rstrip() + "\n")
    else:
        notes_file(slug).unlink(missing_ok=True)
    return toast("ok", f"Saved the notes of {PROJECTS[slug].name}" if text.strip() else f"No notes for {PROJECTS[slug].name}",
                 "New agent tabs get them below the main prompt." if text.strip() else "New agent tabs get the main prompt only.", reload=True)


def move_home(old: Path, new: Path) -> None:
    """Move what a store folder holds into another; what the new one has already wins (the old copy stays)."""
    for f in list(old.iterdir()) if old.is_dir() and old != new else ():
        if f.name == ".workspace":
            continue
        if (new / f.name).exists() or (new / f.name).is_symlink():
            print(f"store: {new / f.name} exists, {f} left as it is")
            continue
        new.mkdir(parents=True, exist_ok=True)
        shutil.move(f, new / f.name)


def take_old(project: str) -> None:
    """Move what an older dashboard kept in <project>/.dashboard (tasks, docs, repos, AGENTS.md, links to the store,
    and any other file) into the project's store folder, then drop the folder."""
    old, to = PROJECTS[project] / OLD_DIR, home(project)
    for name, new in (("tasks", TASKS), ("docs", DOCS), ("repos", REPO_DIR), ("AGENTS.md", "AGENTS.md")):
        p, new = old / name, to / new
        new.parent.mkdir(parents=True, exist_ok=True)
        if p.is_symlink():
            target = Path(os.readlink(p))
            target = target if target.is_absolute() else p.parent / target
            p.unlink()
            if target.exists() and not new.exists() and target.resolve() != new.resolve():
                shutil.move(target, new)
        elif p.exists() and not new.exists():
            shutil.move(p, new)
        elif p.exists():
            print(f"store: {new} exists, {p} left as it is")
    for p in list(old.iterdir()) if old.is_dir() else ():  # the rest (boards.json, state.json, ...) as it is
        if (to / p.name).exists() or (to / p.name).is_symlink():
            print(f"store: {to / p.name} exists, {p} left as it is")
        else:
            shutil.move(p, to / p.name)
    try:
        old.rmdir()
    except OSError:
        pass


def store_info() -> dict:
    """The store saved in Settings ("" = none), the one in the config, and each open project's folder in the store."""
    return {"store": saved_store(), "conf": core.STORE, "homes": {project: str(home(project)) for project in list(PROJECTS)}}


def save_store(q: dict) -> dict:
    """Save the store folder from Settings ("" = back to [work] store) and move the open projects' folders there."""
    path_ = str(q.get("store", "")).strip()
    if path_ and not Path(path_).expanduser().is_absolute():
        return toast("err", "Storage not saved", "a full path, like ~/Sync/dashboard")
    olds = {project: home(project) for project in list(PROJECTS)}
    if path_:
        core.SAVED.parent.mkdir(parents=True, exist_ok=True)
        core.SAVED.write_text(json.dumps({"store": path_}, indent=2) + "\n")
    else:
        core.SAVED.unlink(missing_ok=True)
    HOMES.clear()
    try:
        for project, old in olds.items():
            move_home(old, home(project))
    except OSError as e:
        return toast("err", "Storage saved, folders not moved", str(e))
    return toast("ok", "Storage saved", "The open projects use it now; closed ones when they open next.")


def project_open(project: str) -> None:
    """Take over the project's old .dashboard folder."""
    take_old(project)


def start() -> None:
    """The files as they are now: changes from here on wake the pages."""
    _files["sig"] = files_sig()


def files_sig() -> frozenset:
    """Every file in the task and doc folders with its mtime and size: any change there changes this."""
    dirs = [f"{d}/{s}" for d in scopes().values() for s in ("open", "done")]
    out = set()
    for d in [*dirs, *doc_dirs().values()]:
        for f in path(d).rglob("*"):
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
    """Project and repo folders (agent tabs inside one get a side panel) and the panel each tab shows (state.json)."""
    return {"projects": {k: str(p) for k, p in PROJECTS.items()}, "repos": {k: str(p) for k, p in repos().items()},
            "open": setting("side", {})}


def side_set(tid: int, view: str) -> dict:
    """Show a tab's side panel (tasks or notes), or hide it (""); closed tabs are dropped from state.json."""
    d = {k: v for k, v in setting("side", {}).items() if int(k) in TERMS and k != str(tid)}
    if view in SIDE_VIEWS and tid in TERMS:
        d[str(tid)] = view
    set_setting("side", d)
    return {}


THREADS = [watch_loop]


def hit_lines(q: str, rels: list[str]) -> dict[str, str]:
    """For the search menu: the first line of each task or page (project paths) with every word of q, else with one."""
    words, out = q.lower().split(), {}
    for r in rels[:40]:
        try:
            p = path(r)
            ok = p.suffix == ".md" and p.resolve().is_relative_to(home(split(r)[0]).resolve()) and p.is_file()
            text = p.read_text(errors="replace") if ok and words else ""
        except (OSError, ValueError):
            continue
        lines = [l.strip() for l in clean(text).splitlines()[front(text)[1]:] if l.strip() and not l.startswith("# ")]
        best = next((l for l in lines if all(w in l.lower() for w in words)), None) or next((l for l in lines if any(w in l.lower() for w in words)), "")
        if best:
            out[r] = best[:160]
    return out


GET = {
    "/work/lines": lambda q: hit_lines(q.get("q", [""])[0], q.get("p", [])),
    "/api/items": lambda q: items_json(),
    "/api/scopes": lambda q: list(scopes()),
    "/api/docs": lambda q: docs_json(),
    "/kb/doc": lambda q: doc_view(q.get("path", [""])[0]),
    "/kb/file": lambda q: doc_file(q.get("path", [""])[0]),
    "/api/side": lambda q: side_info(),
    "/api/store": lambda q: store_info(),
    "/prompts": lambda q: prompts_info(),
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
    "/prompts": prompt_save,
    "/project/notes": notes_save,
}
check = items_json
