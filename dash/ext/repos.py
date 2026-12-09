"""Repos block: git state of each repo under the repos folder, background fetch, pull and branch switch."""

import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dash.core import ROOT, Source, Target, agent, ago, conf, enabled, esc, form, forget, run, toast

CONF = conf(__name__)
REPOS = ROOT / CONF.get("dir", "repos")
if not REPOS.is_dir():  # e.g. opened in a folder of repos: the repos are the workspace folders
    REPOS = ROOT
FETCH_EVERY = CONF.get("fetch_every", 120)  # seconds between background `git fetch` runs
_fetched: dict[str, tuple[float, bool, str]] = {}  # repo -> (time, ok, output)
_fetching = {"on": False}  # a background fetch round is running
_rows: dict[str, tuple[tuple, float, str]] = {}  # repo -> (git signature, time, row html) of the last render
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


def branch_select(repo: Path) -> str:
    """Dropdown to switch branch."""
    cur, local, remote = branches(repo)
    opt = lambda b: f"<option{' selected' if b == cur else ''}>{esc(b)}</option>"
    detached = "" if cur else "<option selected disabled>(detached)</option>"
    rem = (
        f"<optgroup label='remote only'>{''.join(map(opt, remote))}</optgroup>"
        if remote
        else ""
    )
    return (
        f"<select class=branch data-repo='{esc(repo.name)}' title='switch branch'>{detached}"
        f"<optgroup label=local>{''.join(map(opt, local))}</optgroup>{rem}</select>"
    )


def git_sig(repo: Path) -> tuple:
    """Change times of git's own files: they change on commit, checkout, pull, fetch and stage."""
    out = []
    for f in GIT_FILES:
        try:
            out.append((repo / ".git" / f).stat().st_mtime_ns)
        except OSError:
            out.append(0)
    return (*out, _fetched.get(repo.name, (0, True))[1])


def cached_row(repo: Path) -> str:
    """repo_row, run again only when git's files changed or the row is ROW_TTL old."""
    sig, hit = git_sig(repo), _rows.get(repo.name)
    if not hit or hit[0] != sig or time.time() - hit[1] > ROW_TTL:
        hit = _rows[repo.name] = (sig, time.time(), repo_row(repo))
    return hit[2]


FILES_SHOWN = 30  # files listed per group in the changes popup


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


def popup(key: str, summary: str, body: str, cls: str = "") -> str:
    """A click-to-open box under its summary; key keeps it open over panel redraws."""
    return f"<details class='{f'rpop {cls}'.strip()}' data-k='{esc(key)}'><summary>{summary}</summary><div class=rpb>{body}</div></details>"


def section(title: str, lines: list[str]) -> str:
    """A titled list for a popup, at most FILES_SHOWN lines."""
    more = f"\n… and {len(lines) - FILES_SHOWN} more" if len(lines) > FILES_SHOWN else ""
    return f"<h5>{esc(title)} ({len(lines)})</h5><pre>{esc(chr(10).join(lines[:FILES_SHOWN]) + more)}</pre>"


def repo_row(repo: Path) -> str:
    """One repo: state dot, name, branch, changes, state against the remote (as of the last fetch), last commit, buttons.
    Name, changes, remote and last commit open popups with details."""
    s, n = git_state(repo), repo.name
    _, last = run(["git", "log", "-1", "--format=%h%x1f%an%x1f%s%x1f%cr%x1f%H%x1f%ae%x1f%ci%x1f%b"], repo)
    h, who, subj, when, full, mail, date, body = (last.split("\x1f") + [""] * 8)[:8]
    ahead, behind = s["ab"] or (0, 0)
    f = _fetched.get(n)
    # name: branch details
    head = s["head"] if s["head"] != "(detached)" else f"detached at {s['oid'][:9]}"
    info = (f"<h5>Branch</h5><pre>{esc(head)}\nHEAD {esc(s['oid'])}\nupstream {esc(s['upstream'] or 'none')}</pre>"
            f"<h5>Folder</h5><pre>{esc(str(repo))}</pre>")
    name = popup(f"{n}:branch", f"<b class=rn>{esc(n)}</b>", info, "rname")
    # changes: staged, unstaged, untracked, conflicts, stashes
    chg = []
    if s["conflicts"]:
        chg.append(f"<span class='badge bad'>⚠ {len(s['conflicts'])} conflict{'s' * (len(s['conflicts']) > 1)}</span>")
    if s["staged"]:
        chg.append(f"<span class='badge warn'>+ {len(s['staged'])} staged</span>")
    if s["unstaged"]:
        chg.append(f"<span class='badge warn'>● {len(s['unstaged'])} modified</span>")
    if s["untracked"]:
        chg.append(f"<span class='badge warn'>? {len(s['untracked'])} untracked</span>")
    if s["stash"]:
        chg.append(f"<span class='badge dim'>≡ {s['stash']} stashed</span>")
    changes = ""
    if chg:
        body_c = "".join(section(t, s[k]) for t, k in (("Conflicts", "conflicts"), ("Staged", "staged"), ("Modified", "unstaged"),
                                                       ("Untracked", "untracked")) if s[k])
        if s["stash"]:
            _, sl = run(["git", "stash", "list", "--format=%gd %s · %cr"], repo)
            body_c += section("Stashes", sl.splitlines())
        changes = popup(f"{n}:changes", "".join(chg), body_c)
    # remote: ahead/behind, upstream, last fetch
    rem, rbody = [], f"<h5>Upstream</h5><pre>{esc(s['upstream'] or 'none: this branch tracks nothing')}</pre>"
    if behind:
        _, inc = run(["git", "log", "--format=%h %s · %an, %cr", "-n", "15", "HEAD..@{u}"], repo)
        rem.append(f"<span class='badge bad'>↓ {behind} behind</span>")
        rbody += section("Incoming", inc.splitlines())
    if ahead:
        _, out = run(["git", "log", "--format=%h %s · %an, %cr", "-n", "15", "@{u}..HEAD"], repo)
        rem.append(f"<span class='badge warn'>↑ {ahead} ahead</span>")
        rbody += section("Outgoing", out.splitlines())
    if not s["ab"]:
        rem.append(f"<span class='badge dim'>{'upstream gone' if s['upstream'] else 'no upstream'}</span>")
    if f and not f[1]:
        rem.append("<span class='badge bad'>fetch failed</span>")
        rbody += f"<h5>Fetch error</h5><pre>{esc(f[2])}</pre>"
    if not rem:
        rem.append("<span class='badge ok'>✓ up to date</span>")
    rbody += f"<p class=meta>last fetch: {ago(f[0]) if f else 'not yet'}</p>"
    remote = popup(f"{n}:remote", "".join(rem), rbody)
    # last commit
    cbody = (f"<pre>commit {esc(full)}\nAuthor: {esc(who)} &lt;{esc(mail)}&gt;\nDate:   {esc(date)} ({esc(when)})\n\n"
             f"{esc(subj)}{chr(10) * 2 + esc(body.strip()) if body.strip() else ''}</pre>")
    commit = popup(f"{n}:commit", f"<code>{esc(h)}</code> {esc(subj)} <span class=rw>· {esc(who)} · {esc(when)}</span>", cbody, "meta rc")
    lvl = ("bad" if behind or s["conflicts"] or (f and not f[1]) else "warn" if ahead or s["staged"] or s["unstaged"] or s["untracked"]
           else "dim" if not s["ab"] else "ok")
    actions = form("/pull", "<i class='i i-down'></i>Pull", primary=True, repo=n) if behind else ""
    if agent():
        actions += form("/agent", "<i class='i i-agent'></i>", kind="repo", name=n)
    if enabled("vscode"):
        actions += form("/code", "<i class='i i-code'></i>", kind="repo", name=n)
    return (
        f"<tr class=r-{lvl}><td><div class=rh><span class='rdot {lvl}'></span>{name}{branch_select(repo)}"
        f"<span class=rb>{changes}{remote}</span></div>{commit}</td>"
        f"<td class=acts>{actions}</td></tr>"
    )


def repos_html() -> str:
    """Git state of every repo under repos/."""
    with ThreadPoolExecutor() as ex:
        rows = "".join(ex.map(cached_row, repos()))
    return f"<table class=repos>{rows}</table>"


def remotes_act() -> str:
    """Panel header: when the remotes were last checked (the background fetch), or that a check runs now."""
    if _fetching["on"]:
        return "<span class='meta rstat'><span class=spin></span>checking remotes…</span>"
    times = [f[0] for f in _fetched.values()]
    return (f"<span class='meta rstat' title='git fetch runs every {FETCH_EVERY // 60} min'>↻ remotes checked {ago(min(times))}</span>"
            if times else "<span class='meta rstat'>remotes not checked yet</span>")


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


SOURCES = {"repos": Source("Repos", lambda o: {"html": repos_html(), "act": remotes_act()},
                          "html", "dash", 5, 6, every=5, order=20, about="branches, changes and remote state of the workspace repos")}
TARGETS = {"repo": repo_target}
POST = {
    "/pull": lambda q: git_pull(q.get("repo", "")),
    "/checkout": lambda q: git_checkout(q.get("repo", ""), q.get("branch", "")),
}
THREADS = [fetch_loop]

CSS = """
table.repos td{padding:9px 6px;vertical-align:middle}table.repos td:first-child{width:100%;max-width:0}
.rh{display:flex;align-items:center;gap:8px;min-width:0}.rn{font-size:13.5px;white-space:nowrap}
.rdot{flex:none;width:9px;height:9px;border-radius:50%;background:#22c55e}.rdot.warn{background:#f59e0b}.rdot.bad{background:#ef4444}.rdot.dim{background:#94a3b8}
.rb{margin-left:auto;display:flex;gap:4px;flex:none}.rb .badge{margin:0}
details.rc{margin:3px 0 0 17px}details.rc>summary{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.rc code{font:11px "JetBrainsMono NF",ui-monospace,monospace;opacity:.8}.rw{opacity:.75}
select.branch{min-width:0;max-width:220px;font-size:12px;padding:1px 4px;border:1px solid transparent;border-radius:6px;background:#f1f5f9;cursor:pointer}select.branch:hover{border-color:#cbd5e1}
details.rpop{position:relative;min-width:0}details.rpop>summary{list-style:none;cursor:pointer;display:flex;gap:4px;align-items:center}details.rpop>summary::-webkit-details-marker{display:none}
details.rc>summary{display:block}details.rname{flex:none}.rb details.rpop .badge{cursor:pointer}
.rpb{position:absolute;top:100%;left:0;z-index:3;margin-top:4px;background:#fff;border:1px solid #e2e8f0;border-radius:8px;padding:4px 10px 8px;width:max-content;max-width:min(520px,80vw);box-shadow:0 4px 14px #0f172a1f;color:inherit;font-size:12px}
.rb .rpb{left:auto;right:0}.rpb h5{margin:6px 0 2px;font-size:11.5px}.rpb pre{margin:0;font-size:11.5px;white-space:pre-wrap;word-break:break-all;max-height:240px;overflow:auto}.rpb p{margin:6px 0 0}
table.repos td.acts .act{display:inline-flex;margin:0 0 0 4px}tr.r-bad td:first-child{box-shadow:inset 3px 0 #ef4444}table.repos td:first-child{padding-left:10px}
.rstat{display:inline-flex;align-items:center;gap:6px}.rstat .spin{width:10px;height:10px;border:2px solid #94a3b8;border-top-color:transparent;border-radius:50%;animation:spin .8s linear infinite}
@media (prefers-color-scheme:dark){
select.branch{background:#202023;color:#e2e8f0}select.branch:hover{border-color:#38383b}.rpb{background:#1a1a1d;border-color:#38383b}
}"""

JS = r"""
{  // repo popups: one open at a time, closed by a click outside or Escape, and kept open when the panel redraws
  const draw = VIZ.html.render;
  VIZ.html.render = function (el, d, P) {
    const open = [...el.querySelectorAll('details.rpop[open]')].map(x => x.dataset.k);
    draw.call(this, el, d, P);
    for (const k of open) el.querySelector(`details.rpop[data-k="${CSS.escape(k)}"]`)?.setAttribute('open', '');
  };
  const shut = keep => document.querySelectorAll('details.rpop[open]').forEach(x => { if (x !== keep) x.open = false; });
  document.addEventListener('toggle', e => { if (e.target.matches?.('details.rpop') && e.target.open) shut(e.target); }, true);
  document.addEventListener('click', e => { if (!e.target.closest('details.rpop')) shut(); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') shut(); });
}
document.addEventListener('change', e => {
  const el = e.target;
  if (el.matches('select.branch')) {
    el.disabled = true;
    post('/checkout', {repo: el.dataset.repo, branch: el.value}).then(handle);
  }
});
"""
