"""Repos block: git state of each repo under the repos folder, background fetch, pull and branch switch."""

import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dash.core import ROOT, Source, Target, agent, ago, conf, enabled, forget, run, toast

CONF = conf(__name__)
REPOS = ROOT / CONF.get("dir", "repos")
if not REPOS.is_dir():  # e.g. opened in a folder of repos: the repos are the workspace folders
    REPOS = ROOT
FETCH_EVERY = CONF.get("fetch_every", 120)  # seconds between background `git fetch` runs
_fetched: dict[str, tuple[float, bool, str]] = {}  # repo -> (time, ok, output)
_fetching = {"on": False}  # a background fetch round is running
_rows: dict[str, tuple[tuple, float, dict]] = {}  # repo -> (git signature, time, row) of the last render
ROW_TTL = 30  # seconds a row is kept while git's files do not change (edits in the work tree touch none of them)
GIT_FILES = ("HEAD", "index", "FETCH_HEAD", "ORIG_HEAD", "packed-refs", "logs/HEAD", "refs/heads", "refs/remotes/origin",
             "refs/stash")


def repos() -> list[Path]:
    """Git repos in the repos folder."""
    return sorted(p for p in REPOS.iterdir() if (p / ".git").exists()) if REPOS.is_dir() else []


def repo_dir(name: str) -> Path | None:
    """Return <repos>/<name> if it is a real repo, else None."""
    p = REPOS / name
    return p if name and "/" not in name and (p / ".git").exists() else None


def branches(repo: Path) -> tuple[str, list[str], list[str]]:
    """(current branch, local branches, remote-only branches), newest first."""
    _, cur = run(["git", "branch", "--show-current"], repo)
    fmt = "--format=%(refname:short)"
    _, loc = run(
        ["git", "for-each-ref", "--sort=-committerdate", fmt, "refs/heads"], repo
    )
    _, rem = run(
        [
            "git",
            "for-each-ref",
            "--sort=-committerdate",
            "--count=60",
            fmt,
            "refs/remotes/origin",
        ],
        repo,
    )
    local = loc.splitlines()
    remote = [
        r
        for r in rem.splitlines()
        if r not in ("origin", "origin/HEAD") and r[7:] not in local
    ]
    return cur, local, remote


def git_sig(repo: Path) -> tuple:
    """Change times of git's own files: they change on commit, checkout, pull, fetch and stage."""
    out = []
    for f in GIT_FILES:
        try:
            out.append((repo / ".git" / f).stat().st_mtime_ns)
        except OSError:
            out.append(0)
    return (*out, _fetched.get(repo.name, (0, True))[1])


def cached_row(repo: Path) -> dict:
    """repo_row, run again only when git's files changed or the row is ROW_TTL old."""
    sig, hit = git_sig(repo), _rows.get(repo.name)
    if not hit or hit[0] != sig or time.time() - hit[1] > ROW_TTL:
        hit = _rows[repo.name] = (sig, time.time(), repo_row(repo))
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


def repo_row(repo: Path) -> dict:
    """One repo for the panel (web/repos.js draws it): state level, branch, changes, state against the remote
    (as of the last fetch), last commit."""
    s, n = git_state(repo), repo.name
    _, last = run(["git", "log", "-1", "--format=%h%x1f%an%x1f%s%x1f%cr%x1f%H%x1f%ae%x1f%ci%x1f%b"], repo)
    h, who, subj, when, full, mail, date, body = (last.split("\x1f") + [""] * 8)[:8]
    ahead, behind = s["ab"] or (0, 0)
    f = _fetched.get(n)
    lines = lambda *a: run(["git", *a], repo)[1].splitlines()
    log = lambda rng: lines("log", "--format=%h %s · %an, %cr", "-n", "15", rng)
    cur, local, remote = branches(repo)
    lvl = ("bad" if behind or s["conflicts"] or (f and not f[1]) else "warn" if ahead or s["staged"] or s["unstaged"] or s["untracked"]
           else "dim" if not s["ab"] else "ok")
    return {
        "name": n, "path": str(repo), "lvl": lvl, "oid": s["oid"], "upstream": s["upstream"],
        "head": s["head"] if s["head"] != "(detached)" else f"detached at {s['oid'][:9]}",
        "branch": {"cur": cur, "local": local, "remote": remote},
        **{k: s[k] for k in ("conflicts", "staged", "unstaged", "untracked", "stash")},
        "stashes": lines("stash", "list", "--format=%gd %s · %cr") if s["stash"] else [],
        "ahead": ahead, "behind": behind, "tracking": s["ab"] is not None,
        "incoming": log("HEAD..@{u}") if behind else [], "outgoing": log("@{u}..HEAD") if ahead else [],
        "fetch": f and {"ago": ago(f[0]), "ok": f[1], "error": f[2]},
        "commit": {"h": h, "who": who, "subj": subj, "when": when, "full": full, "mail": mail, "date": date, "body": body.strip()},
    }


def repos_data() -> dict:
    """Git state of every repo under repos/, the buttons to show and the state of the background fetch."""
    with ThreadPoolExecutor() as ex:
        rows = list(ex.map(cached_row, repos()))
    times = [f[0] for f in _fetched.values()]
    return {"repos": rows, "agent": bool(agent()), "code": enabled("vscode"),
            "fetch": {"on": _fetching["on"], "every": FETCH_EVERY // 60, "ago": ago(min(times)) if times else None}}


def fetch_repo(repo: Path) -> tuple[str, bool, str]:
    """`git fetch` one repo and record the result."""
    code, out = run(["git", "fetch", "--quiet", "--prune"], repo, timeout=90)
    _fetched[repo.name] = (time.time(), code == 0, out)
    return repo.name, code == 0, out


def git_pull(name: str) -> dict:
    """Fast-forward-only pull of one repo, with a summary of what came in."""
    repo = repo_dir(name)
    if not repo:
        return toast("err", f"unknown repo: {name}")
    head = lambda: run(["git", "rev-parse", "--short", "HEAD"], repo)[1]
    before = head()
    code, out = run(["git", "pull", "--ff-only"], repo, timeout=120)
    after = head()
    forget("repos.repos")
    if code:
        return toast("err", f"{name}: pull failed", out[-1500:], reload=True)
    _fetched[name] = (time.time(), True, "")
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


def git_checkout(name: str, branch: str) -> dict:
    """Switch a repo to a local branch, or create a tracking branch for a remote-only one."""
    repo = repo_dir(name)
    if not repo:
        return toast("err", f"unknown repo: {name}")
    cur, local, remote = branches(repo)
    if branch == cur:
        return toast("info", f"{name}: already on {branch}")
    if branch in local:
        cmd = ["git", "switch", branch]
    elif branch in remote:
        cmd = ["git", "switch", "--track", branch]
    else:
        return toast("err", f"{name}: unknown branch {branch}", reload=True)
    _, changes = run(["git", "status", "--porcelain", "--untracked-files=no"], repo)
    if changes:
        n = len(changes.splitlines())
        return toast(
            "err",
            f"{name}: {n} uncommitted change(s)",
            f"Commit or stash first.\n\n{changes}",
            reload=True,
        )
    code, out = run(cmd, repo)
    forget("repos.repos")
    if code:
        return toast("err", f"{name}: switch failed", out, reload=True)
    _, now = run(["git", "branch", "--show-current"], repo)
    _, last = run(["git", "log", "-1", "--format=%h %s · %an, %cr"], repo)
    return toast("ok", f"{name}: now on {now}", f"{last}\n{out}", reload=True)


def fetch_loop() -> None:
    """Fetch all repos every FETCH_EVERY seconds so 'behind remote' stays current."""
    while True:
        _fetching["on"] = True
        with ThreadPoolExecutor() as ex:
            list(ex.map(fetch_repo, repos()))
        _fetching["on"] = False
        time.sleep(FETCH_EVERY)


def repo_target(name: str) -> Target:
    """A repo's folder."""
    p = repo_dir(name)
    if not p:
        raise ValueError(f"unknown repo: {name}")
    return Target(p, name)


SOURCES = {"repos": Source("Repos", lambda o: repos_data(),
                          "repos", "dash", 5, 6, every=5, order=20, about="branches, changes and remote state of the workspace repos")}
TARGETS = {"repo": repo_target}
POST = {
    "/pull": lambda q: git_pull(q.get("repo", "")),
    "/checkout": lambda q: git_checkout(q.get("repo", ""), q.get("branch", "")),
}
THREADS = [fetch_loop]
