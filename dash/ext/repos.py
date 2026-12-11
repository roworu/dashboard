"""Repos block: git state of each repo in each project's repos folder, background fetch, pull and branch switch.
A repo is named "<project>/<folder>" ("<folder>" alone in single mode, core.join)."""

import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dash.core import (
    PROJECTS,
    Source,
    Target,
    agent,
    ago,
    conf,
    enabled,
    forget,
    join,
    run,
    toast,
)

CONF = conf(__name__)
FETCH_EVERY = CONF.get("fetch_every", 120)  # seconds between background `git fetch` runs
_fetched: dict[str, tuple[float, bool, str]] = {}  # repo folder -> (time, ok, output)
_fetching = {"on": False}  # a background fetch round is running
_rows: dict[str, tuple[tuple, float, dict]] = {}  # repo folder -> (git signature, time, row) of the last render
ROW_TTL = 30  # seconds a row is kept while git's files do not change (edits in the work tree touch none of them)
GIT_FILES = ("HEAD", "index", "FETCH_HEAD", "ORIG_HEAD", "packed-refs", "logs/HEAD", "refs/heads", "refs/remotes/origin",
             "refs/stash")


def repos_dir(project: str) -> Path:
    """A project's repos folder: <project>/<[repos] dir>, else the project folder itself (a folder of repos)."""
    d = PROJECTS[project] / CONF.get("dir", "repos")
    return d if d.is_dir() else PROJECTS[project]


def repos() -> dict[str, Path]:
    """Git repos of every open project, by name."""
    out = {}
    for project in list(PROJECTS):
        d = repos_dir(project)
        out |= {join(project, p.name): p for p in sorted(d.iterdir()) if (p / ".git").exists()} if d.is_dir() else {}
    return out


def repo_dir(name: str) -> Path | None:
    """The folder of a repo by name; a bare folder name (a GitHub repo name) finds the first project's clone."""
    project, _, folder = name.rpartition("/")
    if project in PROJECTS and folder:
        p = repos_dir(project) / folder
        return p if (p / ".git").exists() else None
    return next((p for k, p in repos().items() if "/" not in name and p.name == name), None)


def git_sig(repo: Path) -> tuple:
    """Change times of git's own files: they change on commit, checkout, pull, fetch and stage."""
    out = []
    for f in GIT_FILES:
        try:
            out.append((repo / ".git" / f).stat().st_mtime_ns)
        except OSError:
            out.append(0)
    return (*out, _fetched.get(str(repo), (0, True))[1])


def cached_row(name: str, repo: Path) -> dict:
    """repo_row, run again only when git's files changed or the row is ROW_TTL old."""
    sig, hit = git_sig(repo), _rows.get(str(repo))
    if not hit or hit[0] != sig or time.time() - hit[1] > ROW_TTL:
        hit = _rows[str(repo)] = (sig, time.time(), repo_row(repo, name))
    return hit[2]


def git_state(repo: Path) -> dict:
    """One `git status` call: branch, upstream, ahead/behind, stash count and changed files by kind."""
    _, st = run(["git", "status", "--porcelain=v2", "--branch", "--show-stash", "--untracked-files=all"], repo)
    s = {"head": "", "oid": "", "upstream": "", "ab": None, "stash": 0, "staged": [], "unstaged": [], "untracked": [], "conflicts": []}
    for l in st.splitlines():
        if l.startswith("# branch.head "):
            s["head"] = l[14:]
        elif l.startswith("# branch.oid "):
            s["oid"] = l[13:]
        elif l.startswith("# branch.upstream "):
            s["upstream"] = l[18:]
        elif m := re.fullmatch(r"# branch\.ab \+(\d+) -(\d+)", l):
            s["ab"] = (int(m[1]), int(m[2]))
        elif l.startswith("# stash "):
            s["stash"] = int(l[8:])
        elif l.startswith("? "):  # untracked; each file, not a folder as one entry (--untracked-files=all)
            s["untracked"].append(l[2:])
        elif l[:2] in ("1 ", "2 "):  # changed or renamed: XY = staged, unstaged ("." = none); a rename ends "path<TAB>old"
            xy, path = l[2:4], l.split(" ", 8 if l[0] == "1" else 9)[-1].split("\t")[0]
            if xy[0] != ".":
                s["staged"].append(f"{xy[0]} {path}")
            if xy[1] != ".":
                s["unstaged"].append(f"{xy[1]} {path}")
        elif l.startswith("u "):  # merge conflict
            s["conflicts"].append(l.split(" ", 10)[-1])
    return s


def web_url(remote: str) -> str:
    """Browser URL of a git remote (https or scp-like ssh), or ''."""
    m = re.fullmatch(r"(?:https?://(?:[^@/]+@)?|ssh://(?:[^@/]+@)?|[^@/:]+@)([^/:]+)(?::\d+)?[:/](.+?)(?:\.git)?/?", remote.strip())
    return f"https://{m[1]}/{m[2]}" if m else ""


def repo_row(repo: Path, n: str = "") -> dict:
    """One repo for the panel (web/repos.js draws it): its name and project, state level, branch, changes, state
    against the remote (as of the last fetch), last commit."""
    s, n = git_state(repo), n or repo.name
    _, last = run(["git", "log", "-1", "--format=%h%x1f%an%x1f%s%x1f%cr%x1f%H"], repo)
    h, who, subj, when, full = (last.split("\x1f") + [""] * 5)[:5]
    ahead, behind = s["ab"] or (0, 0)
    f = _fetched.get(str(repo))
    lines = lambda *a: run(["git", *a], repo)[1].splitlines()
    log = lambda rng: lines("log", "--format=%h %s · %an, %cr", "-n", "15", rng)
    _, cur = run(["git", "branch", "--show-current"], repo)
    lvl = ("bad" if behind or s["conflicts"] or (f and not f[1]) else "warn" if ahead or s["staged"] or s["unstaged"] or s["untracked"]
           else "dim" if not s["ab"] else "ok")
    return {
        "name": n, "project": n.rpartition("/")[0], "folder": repo.name, "path": str(repo), "url": web_url(run(["git", "remote", "get-url", "origin"], repo)[1]), "lvl": lvl, "oid": s["oid"], "upstream": s["upstream"],
        "head": s["head"] if s["head"] != "(detached)" else f"detached at {s['oid'][:9]}",
        "branch": cur,
        **{k: s[k] for k in ("conflicts", "staged", "unstaged", "untracked", "stash")},
        "stashes": lines("stash", "list", "--format=%gd %s · %cr") if s["stash"] else [],
        "ahead": ahead, "behind": behind, "tracking": s["ab"] is not None,
        "incoming": log("HEAD..@{u}") if behind else [], "outgoing": log("@{u}..HEAD") if ahead else [],
        "fetch": f and {"ago": ago(f[0]), "ok": f[1], "error": f[2]},
        "commit": {"h": h, "who": who, "subj": subj, "when": when, "full": full},
    }


def repos_data() -> dict:
    """Git state of every repo of the open projects, the buttons to show and the state of the background fetch."""
    rs = repos()
    with ThreadPoolExecutor() as ex:
        rows = list(ex.map(cached_row, rs, rs.values()))
    times = [f[0] for f in _fetched.values()]
    return {"repos": rows, "agent": bool(agent()), "code": enabled("vscode"),
            "fetch": {"on": _fetching["on"], "every": FETCH_EVERY // 60, "ago": ago(min(times)) if times else None}}


def fetch_repo(repo: Path) -> tuple[str, bool, str]:
    """`git fetch` one repo and record the result."""
    code, out = run(["git", "fetch", "--quiet", "--prune"], repo, timeout=90)
    _fetched[str(repo)] = (time.time(), code == 0, out)
    return repo.name, code == 0, out


def git_pull(name: str) -> dict:
    """Fast-forward-only pull of one repo, with a summary of what came in."""
    repo = repo_dir(name)
    if not repo:
        return toast("err", f"unknown repo: {name}")
    head = lambda: run(["git", "rev-parse", "--short", "HEAD"], repo)[1]
    before = head()
    # Merge @{u}, not FETCH_HEAD as `git pull` does: a fetch running at once adds its lines there ("Cannot fast-forward to multiple branches").
    code, out = run(["git", "fetch", "--quiet"], repo, timeout=120)
    if not code:
        code, out = run(["git", "merge", "--ff-only", "@{u}"], repo, timeout=120)
    after = head()
    forget("repos.repos")
    if code:
        return toast("err", f"{name}: pull failed", out[-1500:], reload=True)
    _fetched[str(repo)] = (time.time(), True, "")
    if before == after:
        return toast("info", f"{name}: already up to date", f"at {after}", reload=True)
    rng = f"{before}..{after}"
    _, n = run(["git", "rev-list", "--count", rng], repo)
    _, stat = run(["git", "diff", "--shortstat", before, after], repo)
    _, log = run(["git", "log", "--format=%h %s · %an", "-n", "10", rng], repo)
    return toast(
        "ok",
        f"{name}: pulled {n} new commit(s)",
        f"{before} → {after}\n{stat}\n\n{log}",
        reload=True,
    )


def fetch_loop() -> None:
    """Fetch all repos every FETCH_EVERY seconds so 'behind remote' stays current."""
    while True:
        _fetching["on"] = True
        with ThreadPoolExecutor() as ex:
            list(ex.map(fetch_repo, repos().values()))
        _fetching["on"] = False
        time.sleep(FETCH_EVERY)


def repo_target(name: str) -> Target:
    """A repo's folder; its tabs are named after the folder, without the project."""
    p = repo_dir(name)
    if not p:
        raise ValueError(f"unknown repo: {name}")
    return Target(p, p.name)


SOURCES = {"repos": Source(lambda o: repos_data(), every=5)}
TARGETS = {"repo": repo_target}
POST = {
    "/pull": lambda q: git_pull(q.get("repo", "")),
}
THREADS = [fetch_loop]
