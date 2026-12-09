"""Tasks and knowledge base pages for agents, from the shell: dashboard.py --work <workspace> <command>.

Writes files the way the Tasks board and the Knowledge base page do (dash/ext/work.py), so agents need not know the format."""

import argparse
import re
import sys
import time
from pathlib import Path

from dash.core import CHECK, ROOT
from dash.ext import work

DATE = re.compile(r"\d{4}-\d{2}-\d{2}_[a-z0-9-]+\.md")
SLUG = re.compile(r"[a-z0-9-]+\.md")


def rel(path: str) -> str:
    """A path given on the command line, relative to the workspace."""
    p = Path(path).expanduser()
    p = p if p.is_absolute() else Path.cwd() / p
    try:
        return p.resolve().relative_to(ROOT).as_posix() if p.exists() else path
    except ValueError:
        return path


def body_arg(text: str | None) -> str:
    """The --body value; "-" reads stdin."""
    return sys.stdin.read() if text == "-" else text or ""


def scope_of(repo: str) -> str:
    """Check a --repo value; exit if the dashboard does not know it."""
    if repo not in work.scopes():
        sys.exit(
            f"unknown repo: {repo} (known: {', '.join(s for s in work.scopes() if s) or 'none'})"
        )
    return repo


def fail(res: dict) -> None:
    """Exit with the error of a work.py action result, if it is one."""
    t = res.get("toast", {})
    if t.get("kind") == "err":
        sys.exit(f"{t['title']} {t.get('body', '')}".strip())


def task_list(a: argparse.Namespace) -> None:
    """Print the tasks: number, state, steps done, path, title."""
    for it in work.items_json():
        if (a.repo is None or it["scope"] == a.repo) and (
            a.all or it["state"] != "done"
        ):
            print(
                f"{'#' + str(it['id']) if it['id'] else '-':<6}{it['state']:<8}{it['done']}/{it['total']:<4}{it['path']}  {it['title']}"
            )


def task_new(a: argparse.Namespace) -> None:
    """Write a new task and print its number and path."""
    res = work.item_new("task", a.title, scope_of(a.repo), a.status)
    fail(res)
    p = ROOT / res["open"]
    body = body_arg(a.body).strip("\n")
    text = p.read_text().replace("tags: []", f"tags: [{tags(a.tags)}]")
    p.write_text(text.removesuffix("- [ ] \n") + (body + "\n" if body else "- [ ] \n"))
    print(f"#{front(text)['id']} {res['open']}")


def task_status(a: argparse.Namespace) -> None:
    """Move a task to backlog, todo, doing or done (done moves it to done/ and fixes links)."""
    res = work.item_status(task_path(a.task), a.state)
    fail(res)
    print(res["moved"]["path"])


def task_path(task: str) -> str:
    """A task given as a number (12 or #12) or a path -> its path relative to the workspace."""
    if task.lstrip("#").isdigit():
        hit = [it["path"] for it in work.items_json() if it["id"] == int(task.lstrip("#"))]
        if len(hit) != 1:
            sys.exit(f"no task #{task.lstrip('#')}" if not hit else f"#{task.lstrip('#')} is on {len(hit)} tasks: run check")
        return hit[0]
    return rel(task)


def note_list(a: argparse.Namespace) -> None:
    """Print the pages: path and their one-line summary."""
    for d in work.docs_json():
        if d["ext"] == ".md" and (a.repo is None or d["scope"] == a.repo):
            print(f"{d['path']}  {d['summary']}")


def note_new(a: argparse.Namespace) -> None:
    """Write a new page, link it from home and print its path."""
    scope = scope_of(a.repo)
    res = work.page_new(scope, a.title)
    fail(res)
    p = ROOT / res["open"]
    body = body_arg(a.body).strip("\n") or "One line: what this page is about."
    text = p.read_text().replace("tags: []", f"tags: [{tags(a.tags)}]")
    p.write_text(text.replace("One line: what this page is about.\n", body + "\n"))
    if p.stem != "home":
        link_home(scope, p.stem, body.splitlines()[0])
    print(res["open"])


def tags(text: str) -> str:
    """ "a, b" -> "a, b" with clean spacing."""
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


def front(text: str) -> dict | None:
    """Frontmatter keys and values, or None if there is none."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), 0)
    return {
        k.strip(): v.strip() for k, _, v in (l.partition(":") for l in lines[1:end])
    }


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
    meta = front(text)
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
    meta = front(p.read_text(errors="replace"))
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
    """Tasks with no number or a number another task has; --fix numbers the ones without, oldest first."""
    out, seen, missing = {}, {}, []
    for p in paths:
        meta = front(p.read_text(errors="replace")) or {}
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


def check(a: argparse.Namespace) -> None:
    """Check every task and page for format problems; --fix repairs the safe ones. Exit 1 if any are left."""
    left = 0
    tasks = [p for dirs in work.scopes().values() for s in ("open", "done") for p in sorted((ROOT / dirs["task"] / s).glob("*.md"))]
    ids = check_ids(tasks, a.fix)
    for p in tasks:
        left += report(p.relative_to(ROOT).as_posix(), check_task(p, a.fix) + ids.get(p, []))
    pages = [d for d in work.docs_json() if d["ext"] == ".md"]
    names = {norm(Path(d["name"]).name) for d in pages} | {
        norm(d["title"]) for d in pages if d["title"]
    }
    homes = {d["scope"]: set(d["links"]) for d in pages if d["name"] == "home.md"}
    for d in pages:
        left += report(d["path"], check_page(d, names, homes, a.fix))
    if not left:
        print("ok")
    sys.exit(1 if left else 0)


def report(path: str, problems: list[tuple[str, bool]]) -> int:
    """Print problems as `path: problem`; return how many are not fixed."""
    for text, fixed in problems:
        print(f"{path}: {text}{' (fixed)' if fixed else ''}")
    return sum(not f for _, f in problems)


def cli(args: list[str]) -> None:
    """Parse the command line and run the command."""
    ap = argparse.ArgumentParser(
        prog="dashboard.py --work <workspace>", description=__doc__.split("\n")[0]
    )
    sub = ap.add_subparsers(required=True, metavar="command")
    t = sub.add_parser("task", help="tasks").add_subparsers(
        required=True, metavar="action"
    )
    n = sub.add_parser("note", help="knowledge base pages").add_subparsers(
        required=True, metavar="action"
    )
    repo = {"default": "", "help": "a repo's tasks or pages (default: the workspace's)"}

    c = t.add_parser("list", help="open tasks: state, steps done, path, title")
    c.add_argument("--repo", default=None, help="only this repo ('' = the workspace)")
    c.add_argument("--all", action="store_true", help="done ones too")
    c.set_defaults(fn=task_list)
    c = t.add_parser("new", help="write a task, print its path")
    c.add_argument("title")
    c.add_argument("--repo", **repo)
    c.add_argument(
        "--status",
        default="",
        choices=["", *work.STATES[:3]],
        help="board column (default todo)",
    )
    c.add_argument("--tags", default="", help="comma separated")
    c.add_argument(
        "--body",
        help="markdown under the title: `- [ ] step` lines, links; - reads stdin",
    )
    c.set_defaults(fn=task_new)
    c = t.add_parser(
        "status", help="move a task to a column; done moves it to done/ and fixes links"
    )
    c.add_argument("task", help="its number (12 or #12) or path")
    c.add_argument("state", choices=work.STATES)
    c.set_defaults(fn=task_status)

    c = n.add_parser("list", help="pages and their one-line summary")
    c.add_argument("--repo", default=None, help="only this repo ('' = the workspace)")
    c.set_defaults(fn=note_list)
    c = n.add_parser("new", help="write a page, link it from home, print its path")
    c.add_argument("title")
    c.add_argument("--repo", **repo)
    c.add_argument("--tags", default="", help="comma separated")
    c.add_argument(
        "--body",
        help="markdown under the title; first line says what the page is about; - reads stdin",
    )
    c.set_defaults(fn=note_new)

    c = sub.add_parser("check", help="check every task and page for format problems")
    c.add_argument(
        "--fix",
        action="store_true",
        help="fix the safe ones: dates, status, links from home",
    )
    c.set_defaults(fn=check)
    a = ap.parse_args(args)
    work.link_store()  # as the server does at start: new task and doc folders go to the shared store
    a.fn(a)
