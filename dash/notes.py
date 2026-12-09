"""Tasks and knowledge base pages for agents: the actions behind the dashboard's MCP tools (dash/mcp.py).

Writes files the way the Tasks board and the Knowledge base page do (dash/ext/work.py), so agents need not know the format.
Each action returns its text for the agent, or raises Fail."""

import re
import time
from pathlib import Path

from dash.core import CHECK, ROOT, clean
from dash.ext import work

DATE = re.compile(r"\d{4}-\d{2}-\d{2}_[a-z0-9-]+\.md")
SLUG = re.compile(r"[a-z0-9-]+\.md")


class Fail(Exception):
    """An action that did not happen; the message says why."""


def rel(path: str) -> str:
    """A path from the agent (absolute, or relative to its folder or the workspace) -> relative to the workspace."""
    p = Path(path).expanduser()
    p = p if p.is_absolute() else Path.cwd() / p
    try:
        return p.resolve().relative_to(ROOT).as_posix() if p.exists() else path
    except ValueError:
        return path


def scope_of(repo: str) -> str:
    """Check a repo name ("" = the workspace)."""
    if repo not in work.scopes():
        raise Fail(f"unknown repo: {repo} (known: {', '.join(s for s in work.scopes() if s) or 'none'})")
    return repo


def fail(res: dict) -> None:
    """Raise the error of a work.py action result, if it is one."""
    t = res.get("toast", {})
    if t.get("kind") == "err":
        raise Fail(f"{t['title']} {t.get('body', '')}".strip())


def task_list(repo: str | None = None, all: bool = False) -> str:
    """The tasks (of one scope, or all with None): number, state, steps done, path, title; done ones only with all."""
    return "\n".join(
        f"{'#' + str(it['id']) if it['id'] else '-':<6}{it['state']:<8}{it['done']}/{it['total']:<4}{it['path']}  {it['title']}"
        for it in work.items_json() if (repo is None or it["scope"] == repo) and (all or it["state"] != "done")
    ) or "no tasks"


def task_new(title: str, repo: str = "", status: str = "", tags: str = "", body: str = "") -> str:
    """Write a new task; return its number and path."""
    res = work.item_new(title, scope_of(repo), status)
    fail(res)
    p = ROOT / res["open"]
    body = body.strip("\n")
    text = p.read_text().replace("tags: []", f"tags: [{clean_tags(tags)}]")
    p.write_text(text.removesuffix("- [ ] \n") + (body + "\n" if body else "- [ ] \n"))
    return f"#{work.front(text)[0]['id']} {res['open']}"


def task_status(task: str, state: str) -> str:
    """Move a task to backlog, todo, doing or done (done moves it to done/ and fixes links); return its path."""
    res = work.item_status(task_path(task), state)
    fail(res)
    return res["moved"]["path"]


def task_path(task: str) -> str:
    """A task given as a number (12 or #12) or a path -> its path relative to the workspace."""
    if task.lstrip("#").isdigit():
        hit = [it["path"] for it in work.items_json() if it["id"] == int(task.lstrip("#"))]
        if len(hit) != 1:
            raise Fail(f"no task #{task.lstrip('#')}" if not hit else f"#{task.lstrip('#')} is on {len(hit)} tasks: run check")
        return hit[0]
    return rel(task)


def note_list(repo: str | None = None) -> str:
    """The pages (of one scope, or all with None): path and their one-line summary."""
    return "\n".join(
        f"{d['path']}  {d['summary']}" for d in work.docs_json() if d["ext"] == ".md" and (repo is None or d["scope"] == repo)
    ) or "no pages"


def search(query: str, repo: str | None = None, kind: str = "", limit: int = 20) -> str:
    """Tasks (done ones too) and pages holding every word of query, best first, with the lines that match."""
    words = query.lower().split()
    if not words:
        raise Fail("empty query")
    found = [("task", f"#{it['id']} {it['state']}" if it["id"] else it["state"], it) for it in work.items_json()] if kind != "note" else []
    found += [("page", "", d) for d in work.docs_json() if d["ext"] == ".md"] if kind != "task" else []
    hits = []
    for k, info, x in found:
        if (repo is None or x["scope"] == repo) and all(w in x["text"] for w in words):
            score = sum(10 * x["title"].lower().count(w) + x["text"].count(w) for w in words)
            hits.append((-score, k, info, x))
    out = []
    for _, k, info, x in sorted(hits, key=lambda h: h[0])[:limit]:
        lines = [l.strip()[:160] for l in clean((ROOT / x["path"]).read_text(errors="replace")).splitlines()
                 if any(w in l.lower() for w in words) and not l.startswith("# ")]
        out.append(" ".join(filter(None, (k, info, x["path"]))) + f"  {x['title']}" + "".join(f"\n    {l}" for l in lines[:3]))
    more = f"\n({len(hits) - limit} more)" if len(hits) > limit else ""
    return "\n".join(out) + more if out else "nothing found"


def note_new(title: str, repo: str = "", tags: str = "", body: str = "") -> str:
    """Write a new page and link it from home; return its path."""
    scope = scope_of(repo)
    res = work.page_new(scope, title)
    fail(res)
    p = ROOT / res["open"]
    body = body.strip("\n") or "One line: what this page is about."
    text = p.read_text().replace("tags: []", f"tags: [{clean_tags(tags)}]")
    p.write_text(text.replace("One line: what this page is about.\n", body + "\n"))
    if p.stem != "home":
        link_home(scope, p.stem, body.splitlines()[0])
    return res["open"]


def clean_tags(text: str) -> str:
    """"a,b , c" -> "a, b, c"."""
    return ", ".join(t.strip() for t in text.split(",") if t.strip())


def link_home(scope: str, name: str, summary: str) -> None:
    """Add `- [[name]]: summary` to the scope's home page; make home if there is none."""
    home = ROOT / work.doc_dirs()[scope] / "home.md"
    if not home.exists():
        now = time.strftime("%Y-%m-%d %H:%M")
        home.write_text(
            f"---\ntags: [index]\ncreated: {now}\nedited: {now}\n---\n# Home\n\nIndex of all pages.\n\n"
        )
    text = home.read_text().rstrip("\n")
    sep = (
        "\n" if text.splitlines()[-1].startswith("- ") else "\n\n"
    )  # join the list, or start one
    home.write_text(work.touch_edited(f"{text}{sep}- [[{name}]]: {summary}\n"))


def fix_dates(p: Path, meta: dict, keys: tuple[str, ...]) -> list[str]:
    """Add missing frontmatter keys and set `edited` to the file time if that is later; return what changed."""
    text, out = p.read_text(), []
    mtime = time.strftime("%Y-%m-%d %H:%M", time.localtime(p.stat().st_mtime))
    for k in keys:
        if k not in meta:
            text = work.set_meta(text, k, "[]" if k == "tags" else mtime)
            out.append(f"no {k}:")
    if meta.get("edited", mtime) < mtime:
        text = work.set_meta(text, "edited", mtime)
        out.append("edited: older than the file")
    if out:
        p.write_text(text)
    return out


def check_task(p: Path, fix: bool) -> list[tuple[str, bool]]:
    """Problems of one task file: (text, fixed)."""
    out, text = [], p.read_text(errors="replace")
    meta = work.front(text)[0]
    if not DATE.fullmatch(p.name):
        out.append(("name is not YYYY-MM-DD_topic-words.md", False))
    if meta is None:
        out.append(("no frontmatter", fix))
        if fix:
            p.write_text(work.set_meta(text, "tags", "[]"))
            meta = {"tags": "[]"}
    elif "status" in meta and (
        p.parent.name == "done" or meta["status"] not in work.STATES[:3]
    ):
        out.append((f"bad status: {meta['status']}", fix))
        if fix:
            p.write_text(work.set_meta(text, "status", ""))
    if meta is not None:
        out += (
            [(x, True) for x in fix_dates(p, meta, ("created", "edited"))]
            if fix
            else []
        )
    if not re.search(r"^# ", text, re.MULTILINE):
        out.append(("no # title", False))
    if not any(CHECK.match(l) for l in text.splitlines()):
        out.append(("no - [ ] steps", False))
    return out


def check_page(
    d: dict, names: set[str], homes: dict[str, set[str]], fix: bool
) -> list[tuple[str, bool]]:
    """Problems of one knowledge base page: (text, fixed). Pages without frontmatter are sources and stay as they are."""
    p, out = ROOT / d["path"], []
    meta = work.front(p.read_text(errors="replace"))[0]
    if meta is None:
        return [
            (
                "no frontmatter (if you wrote it, add one; sources stay as they are)",
                False,
            )
        ]
    if not SLUG.fullmatch(Path(d["name"]).name):
        out.append(("name is not topic-words.md", False))
    if not d["title"]:
        out.append(("no # title", False))
    if not d["summary"]:
        out.append(("no line under the title that says what the page is about", False))
    for link in d["links"]:
        if not link.endswith(".md") and norm(link.split("/")[-1]) not in names:
            out.append((f"broken link: [[{link}]]", False))
    stem = Path(d["name"]).stem
    if stem != "home" and stem not in homes.get(d["scope"], set()):
        out.append(("not linked from home", fix))
        if fix:
            link_home(d["scope"], stem, d["summary"])
    if fix:
        out += [(x, True) for x in fix_dates(p, meta, ("tags", "created", "edited"))]
    return out


def norm(s: str) -> str:
    """Link name as the page matches it: lower case, no .md, spaces and dashes alike."""
    return re.sub(r"[\s_-]+", "-", s.lower().removesuffix(".md")).strip("-")


def check_ids(paths: list[Path], fix: bool) -> dict[Path, list[tuple[str, bool]]]:
    """Tasks with no number or a number another task has; fix numbers the ones without, oldest first."""
    out, seen, missing = {}, {}, []
    for p in paths:
        meta = work.front(p.read_text(errors="replace"))[0] or {}
        if meta.get("id", "").isdigit():
            seen.setdefault(int(meta["id"]), []).append(p)
        else:
            missing.append((meta.get("created") or time.strftime("%Y-%m-%d %H:%M", time.localtime(p.stat().st_mtime)), p))
    for n, ps in seen.items():
        for p in ps[1:] if len(ps) > 1 else ():
            out.setdefault(p, []).append((f"number #{n} is also on {ps[0].relative_to(ROOT)}", False))
    n = max(seen, default=0)
    for _, p in sorted(missing):
        out.setdefault(p, []).append(("no id: (task number)", fix))
        if fix:
            n += 1
            p.write_text(work.set_meta(p.read_text(), "id", str(n)))
    return out


def check(fix: bool = False) -> str:
    """Format problems of every task and page, one `path: problem` line each; fix repairs the safe ones."""
    out = []
    tasks = [p for d in work.scopes().values() for s in ("open", "done") for p in sorted((ROOT / d / s).glob("*.md"))]
    ids = check_ids(tasks, fix)
    for p in tasks:
        out += report(p.relative_to(ROOT).as_posix(), check_task(p, fix) + ids.get(p, []))
    pages = [d for d in work.docs_json() if d["ext"] == ".md"]
    names = {norm(Path(d["name"]).name) for d in pages} | {norm(d["title"]) for d in pages if d["title"]}
    homes = {d["scope"]: set(d["links"]) for d in pages if d["name"] == "home.md"}
    for d in pages:
        out += report(d["path"], check_page(d, names, homes, fix))
    return "\n".join(out) or "ok"


def report(path: str, problems: list[tuple[str, bool]]) -> list[str]:
    """Problems as `path: problem` lines, fixed ones marked."""
    return [f"{path}: {text}{' (fixed)' if fixed else ''}" for text, fixed in problems]
