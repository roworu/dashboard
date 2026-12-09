"""GitHub: open PRs of the org that involve you, and PR tabs (the agent with the PR as context and a bar with its state)."""

import json
import re
from datetime import datetime

from dash.core import (Source, Target, agent, ago, cached, conf, enabled, forget, inline, render_md, run, set_setting,
                       setting, target)

CONF = conf(__name__)
ORG = CONF.get("org", "")  # limits the PR block to one org, and is the owner of PRs named just <repo>#<n>
PR_RE = re.compile(r"(?:([\w.-]+)/)?([\w.-]+)#(\d+)")  # [owner/]repo#n
USER = CONF.get("user", "")  # expected gh login; warn when gh uses another account
HIDDEN = "pr_hidden"  # state.json key: PRs hidden from "Involving me" (an old approval keeps a PR there for good)
PROMPT = (
    "PR {owner}/{repo}#{n}: read it with `gh pr view {n} --repo {owner}/{repo} --comments` and "
    "`gh pr diff {n} --repo {owner}/{repo}`. Summarize what it changes, its review and CI status and the open "
    "comments, then wait: I want to review or discuss it. Do not post anything to GitHub without asking."
)


def pr_info(name: str) -> dict:
    """Title, links, state and description of PR `[owner/]repo#n`, for the bar above its terminal tab."""
    m = pr_parts(name)
    if not m:
        return {}
    fields = ("title,url,state,isDraft,author,headRefName,baseRefName,body,reviewDecision,additions,deletions,"
              "changedFiles,updatedAt,statusCheckRollup")
    code, out = run(["gh", "pr", "view", m[2], "--repo", f"{m[0]}/{m[1]}", "--json", fields])
    try:
        d = json.loads(out) if code == 0 else None
    except ValueError:
        d = None
    if not d:
        return {"error": out[-300:]}
    return {
        "title": inline(d["title"]),
        "url": d["url"],
        "state": "DRAFT" if d["isDraft"] else d["state"],
        "author": d["author"]["login"],
        "head": d["headRefName"],
        "base": d["baseRefName"],
        "review": d.get("reviewDecision") or "",
        "add": d["additions"],
        "del": d["deletions"],
        "files": d["changedFiles"],
        "updated": d["updatedAt"],
        "checks": check_counts(d.get("statusCheckRollup") or []),
        "html": render_md(list(enumerate(d["body"].splitlines(), 1))),
    }


def check_counts(rollup: list[dict]) -> dict:
    """Count PR checks as passed, failed and pending (check runs and commit statuses); a rerun replaces its earlier run."""
    c = {"pass": 0, "fail": 0, "pending": 0}
    last = {}
    for x in sorted(rollup, key=lambda x: x.get("startedAt") or x.get("createdAt") or ""):
        last[(x.get("workflowName"), x.get("name") or x.get("context"))] = x
    for x in last.values():
        r = (x.get("conclusion") or x.get("state") or "").upper()
        if r in ("SUCCESS", "NEUTRAL", "SKIPPED"):
            c["pass"] += 1
        elif r in ("FAILURE", "ERROR", "TIMED_OUT", "CANCELLED", "ACTION_REQUIRED", "STARTUP_FAILURE"):
            c["fail"] += 1
        else:
            c["pending"] += 1
    return c


PR_FIELDS = """number title url state isDraft updatedAt reviewDecision mergeable additions deletions changedFiles
  headRefName baseRefName totalCommentsCount author { login } repository { name nameWithOwner }
  commits(last: 1) { nodes { commit { oid author { user { login } } statusCheckRollup { state } } } }
  comments(last: 1) { nodes { author { login } bodyText createdAt url } }
  reviews(last: 1) { nodes { author { login } bodyText submittedAt state url } }"""
PR_QUERY = "query($q: String!, $n: Int!) { search(query: $q, type: ISSUE, first: $n) { nodes { ... on PullRequest { %s } } } }" % PR_FIELDS
PR_ONE = "query($o: String!, $r: String!, $n: Int!) { repository(owner: $o, name: $r) { pullRequest(number: $n) { %s } } }" % PR_FIELDS
GH_SVG = ("<svg class=gh viewBox='0 0 16 16'><path d='M8 0a8 8 0 0 0-2.5 15.6c.4 0 .5-.2.5-.4v-1.5c-2.2.5-2.7-1-2.7-1-.4-.9-.9-1.2-.9-1.2-.7-.5.1-.5.1-.5.8.1 1.2.8 1.2.8.7 1.3 1.9.9 2.4.7 0-.5.3-.9.5-1.1-1.8-.2-3.6-.9-3.6-4 0-.9.3-1.6.8-2.1-.1-.2-.4-1 .1-2.1 0 0 .7-.2 2.2.8a7.5 7.5 0 0 1 4 0c1.5-1 2.2-.8 2.2-.8.4 1.1.2 1.9.1 2.1.5.6.8 1.3.8 2.1 0 3.1-1.9 3.8-3.6 4 .3.3.6.8.6 1.5v2.2c0 .2.1.5.6.4A8 8 0 0 0 8 0z'/></svg>")
PR_URL = re.compile(r"github\.com/([\w.-]+)/([\w.-]+)/pull/(\d+)")


def pr_last_comment(p: dict) -> dict | None:
    """Newest issue comment or review: url, who, when and its text (cut at 160 characters)."""
    c = [(x["createdAt"], x) for x in p["comments"]["nodes"]]
    c += [(x["submittedAt"], x) for x in p["reviews"]["nodes"] if x["submittedAt"]]
    if not c:
        return None
    ts, x = max(c, key=lambda t: t[0])
    text = " ".join(x["bodyText"].split()) or x.get("state", "").lower()
    return {"url": x["url"], "who": (x["author"] or {}).get("login", "?"), "when": ago(datetime.fromisoformat(ts).timestamp()),
            "text": text if len(text) <= 160 else text[:160] + "…"}


def pr_state(p: dict) -> dict:
    """What the page compares with what you last saw: last commit (and its author), newest comment or review
    (time, author), checks, review decision, conflict."""
    c = p["commits"]["nodes"][0]["commit"] if p["commits"]["nodes"] else {}
    m = [(x["createdAt"], x) for x in p["comments"]["nodes"]] + [(x["submittedAt"], x) for x in p["reviews"]["nodes"] if x["submittedAt"]]
    mt, mx = max(m, key=lambda t: t[0]) if m else ("", {})
    return {
        "c": c.get("oid", ""), "ca": ((c.get("author") or {}).get("user") or {}).get("login", ""),
        "m": mt, "mw": (mx.get("author") or {}).get("login", ""),
        "k": (c.get("statusCheckRollup") or {}).get("state", ""), "r": p["reviewDecision"] or "",
        "x": p["mergeable"] == "CONFLICTING",
    }


def pr_name(p: dict) -> str:
    """`owner/repo#n` of a PR."""
    return f"{p['repository']['nameWithOwner']}#{p['number']}"


def pr_item(p: dict) -> dict:
    """One PR for the panel (web/github.js draws it): title, where and who, status, newest comment, and `seen`, its state."""
    seen = pr_state(p)
    return {
        "name": pr_name(p), "title": p["title"], "url": p["url"], "st": "draft" if p["isDraft"] else p["state"].lower(),
        "repo": p["repository"]["name"], "number": p["number"], "who": (p["author"] or {}).get("login", "?"),
        "head": p["headRefName"], "base": p["baseRefName"], "updated": ago(datetime.fromisoformat(p["updatedAt"]).timestamp()),
        "review": seen["r"], "checks": seen["k"], "conflict": seen["x"],
        "add": p["additions"], "del": p["deletions"], "files": p["changedFiles"], "comments": p["totalCommentsCount"],
        "last": pr_last_comment(p), "seen": seen,
    }


def pr_hide(name: str, hide: bool) -> dict:
    """Hide a PR from "Involving me", or show it again."""
    hidden = [k for k in setting(HIDDEN, []) if k != name]
    set_setting(HIDDEN, hidden + [name] if hide else hidden)
    forget("github.prs")
    return {"reload": True}


def pr_query(q: str, n: int) -> list[dict]:
    """PRs from a GitHub search query; raises RuntimeError with gh's message."""
    code, raw = run(["gh", "api", "graphql", "-f", f"query={PR_QUERY}", "-f", f"q={q}", "-F", f"n={n}"], timeout=30)
    if code:
        raise RuntimeError(raw)
    return [p for p in json.loads(raw)["data"]["search"]["nodes"] if p]


def prs_data() -> dict:
    """Open PRs in the org that involve the gh user, and ones awaiting my review; `want` is the expected login when gh uses another."""
    code, user = run(["gh", "api", "user", "--jq", ".login"], timeout=20)
    if code:
        return {"gh_error": user}
    out = {"user": user, "want": USER if USER and user != USER else "", "groups": [], **buttons()}
    hidden = set(setting(HIDDEN, []))
    for key, label, qual in (("mine", "Involving me", "involves"), ("review", "Awaiting my review", "review-requested")):
        try:
            prs = pr_query(f"{f'org:{ORG} ' if ORG else ''}is:pr is:open {qual}:{user} sort:updated-desc", 50)
        except RuntimeError as e:
            out["groups"].append({"key": key, "error": str(e)})
            continue
        hid = [p for p in prs if key == "mine" and pr_name(p) in hidden]
        out["groups"].append({"key": key, "label": label, "prs": [pr_item(p) for p in prs if p not in hid],
                              "hidden": [{"name": pr_name(p), "title": p["title"]} for p in hid]})
    return out


def pr_search(q: str) -> dict:
    """Any PR by URL, `[owner/]repo#n` or search words (in the config org); for the panel's search box."""
    q = q.strip()
    m = PR_URL.search(q)
    parts = (m[1], m[2], m[3]) if m else pr_parts(q)
    try:
        if parts:
            code, raw = run(["gh", "api", "graphql", "-f", f"query={PR_ONE}", "-f", f"o={parts[0]}",
                             "-f", f"r={parts[1]}", "-F", f"n={parts[2]}"], timeout=30)
            if code and "NOT_FOUND" not in raw:
                raise RuntimeError(raw)
            prs = [] if code else [p for p in [((json.loads(raw)["data"] or {}).get("repository") or {}).get("pullRequest")] if p]
        else:
            prs = pr_query(f"{f'org:{ORG} ' if ORG else ''}is:pr {q} sort:updated-desc", 10)
    except (RuntimeError, ValueError) as e:
        return {"error": str(e)}
    return {"prs": [pr_item(p) for p in prs], **buttons()}


def buttons() -> dict:
    """Which PR buttons to show: the agent and VS Code, if those extensions are on."""
    return {"agent": bool(agent()), "code": enabled("vscode")}


def pr_target(name: str) -> Target:
    """PR `[owner/]repo#n`: its repo folder if cloned; the agent reads the PR first."""
    m = pr_parts(name)
    if not m:
        raise ValueError(f"bad PR: {name}")
    owner, repo, n = m
    try:
        cwd = target("repo", repo).cwd
    except ValueError:
        cwd = None
    full = repo if owner == ORG else f"{owner}/{repo}"  # tab title; the PR bar reads it back (pr-<full>-<n>)
    return Target(cwd, f"{full}#{n}", PROMPT.format(owner=owner, repo=repo, n=n), name=f"pr-{full}-{n}")


def pr_parts(name: str) -> tuple[str, str, str] | None:
    """(owner, repo, number) of `[owner/]repo#n`; the owner defaults to the config org."""
    m = PR_RE.fullmatch(name)
    return (m[1] or ORG, m[2], m[3]) if m and (m[1] or ORG) else None


SOURCES = {
    "prs": Source("Pull requests", lambda o: prs_data(), "prs", "dash", 5, 5, every=60, order=10,
                  about="open PRs of the org that involve you; changed ones stand out"),
}
TARGETS = {"pr": pr_target}
GET = {
    "/prinfo": lambda q: cached("pr:" + q.get("pr", [""])[0], lambda: pr_info(q.get("pr", [""])[0]), "fresh" in q),
    "/prsearch": lambda q: pr_search(q.get("q", [""])[0]),
}
POST = {"/prhide": lambda q: pr_hide(str(q.get("pr", "")), bool(q.get("hide")))}

JS = f"const GH_SVG = {json.dumps(GH_SVG)};\n"
