"""GitHub: open PRs of the org that involve you, and PR tabs (the agent with the PR as context and a bar with its state)."""

import json
import re
from datetime import datetime

from dash.core import (Source, Target, agent, ago, cached, conf, enabled, esc, forget, form, inline, render_md, run, set_setting,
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


def chip(cls: str, text: str, title: str = "") -> str:
    """One status badge."""
    return f"<span class='badge {cls}' title='{esc(title)}'>{text}</span>"


def pr_status(p: dict) -> str:
    """Badges for review decision, checks, merge conflict, size and comments."""
    c = p["commits"]["nodes"][0]["commit"]["statusCheckRollup"] if p["commits"]["nodes"] else None
    k = (c or {}).get("state", "")
    out = [
        {"APPROVED": chip("ok", "✓ approved", "review"), "CHANGES_REQUESTED": chip("bad", "✗ changes requested", "review"),
         "REVIEW_REQUIRED": chip("warn", "○ needs review", "review")}.get(p["reviewDecision"] or "", ""),
        chip("ok", "✓ checks", "CI passed") if k == "SUCCESS" else chip("bad", "✗ checks", "CI failed")
        if k in ("FAILURE", "ERROR") else chip("warn", "● checks", "CI running") if k else "",
        chip("bad", "⚠ conflict", "merge conflict") if p["mergeable"] == "CONFLICTING" else "",
        chip("dim", f"<b class=add>+{p['additions']}</b> <b class=del>−{p['deletions']}</b> · {p['changedFiles']} files", "diff size"),
        chip("dim", f"<i class='i i-msg'></i>{p['totalCommentsCount']}", "comments") if p["totalCommentsCount"] else "",
    ]
    return "".join(out)


def pr_last_comment(p: dict) -> str:
    """Newest issue comment or review, as 'who, when: text'."""
    c = [(x["createdAt"], x) for x in p["comments"]["nodes"]]
    c += [(x["submittedAt"], x) for x in p["reviews"]["nodes"] if x["submittedAt"]]
    if not c:
        return ""
    ts, x = max(c, key=lambda t: t[0])
    text = " ".join(x["bodyText"].split()) or x.get("state", "").lower()
    text = text if len(text) <= 160 else text[:160] + "…"
    who = (x["author"] or {}).get("login", "?")
    when = ago(datetime.fromisoformat(ts).timestamp())
    return f"<div class=cmt><a href='{esc(x['url'])}' target=_blank><b>{esc(who)}</b> · {when}</a> {esc(text)}</div>"


def pr_state(p: dict) -> str:
    """What the page compares with what you last saw: last commit (and its author), newest comment or review
    (time, author), checks, review decision, conflict."""
    c = p["commits"]["nodes"][0]["commit"] if p["commits"]["nodes"] else {}
    m = [(x["createdAt"], x) for x in p["comments"]["nodes"]] + [(x["submittedAt"], x) for x in p["reviews"]["nodes"] if x["submittedAt"]]
    mt, mx = max(m, key=lambda t: t[0]) if m else ("", {})
    return json.dumps({
        "c": c.get("oid", ""), "ca": ((c.get("author") or {}).get("user") or {}).get("login", ""),
        "m": mt, "mw": (mx.get("author") or {}).get("login", ""),
        "k": (c.get("statusCheckRollup") or {}).get("state", ""), "r": p["reviewDecision"] or "",
        "x": p["mergeable"] == "CONFLICTING",
    })


def pr_name(p: dict) -> str:
    """`owner/repo#n` of a PR."""
    return f"{p['repository']['nameWithOwner']}#{p['number']}"


def pr_row(p: dict, hide: bool = False) -> str:
    """One PR: state, title, where and who, status badges, newest comment, buttons (and Hide)."""
    name = pr_name(p)
    st = "draft" if p["isDraft"] else p["state"].lower()
    who = (p["author"] or {}).get("login", "?")
    return (
        f"<tr data-pr='{esc(name)}' data-st='{esc(pr_state(p))}'><td class=prc>"
        f"<div class=prh><span class='pst {st}' title='{st}'></span>"
        f"<span class=prt>{inline(p['title'])}</span></div>"
        f"<div class=meta><a class=ghl href='{esc(p['url'])}' target=_blank title='open on GitHub'>{GH_SVG}"
        f"{esc(p['repository']['name'])} #{p['number']}<span class=ext>↗</span></a>"
        f" · <img class=av src='https://github.com/{esc(who)}.png?size=32' alt=''>{esc(who)}"
        f" · <code>{esc(p['headRefName'])}</code> → <code>{esc(p['baseRefName'])}</code>"
        f" · {ago(datetime.fromisoformat(p['updatedAt']).timestamp())}"
        + (f" · <span class='pst-l {st}'>{st}</span>" if st != "open" else "") + "</div>"
        f"<div class=prb>{pr_status(p)}</div>{pr_last_comment(p)}</td>"
        f"<td class=acts>{pr_buttons(name)}"
        + (f"<form action=/prhide class=act><input type=hidden name=pr value='{esc(name)}'><input type=hidden name=hide value=1>"
           "<button title='hide from this list'><i class='i i-x'></i></button></form>" if hide else "")
        + "</td></tr>"
    )


def pr_hidden_html(prs: list[dict]) -> str:
    """The PRs hidden from "Involving me", folded, each with Show."""
    if not prs:
        return ""
    rows = "".join(
        f"<div class=prhr data-hid='{esc(pr_name(p))}'><b>{esc(pr_name(p))}</b><span class=meta>{inline(p['title'])}</span>"
        f"{form('/prhide', 'Show', pr=pr_name(p))}</div>"
        for p in prs
    )
    return f"<details class=prhid><summary class=btn>Show hidden ({len(prs)})</summary>{rows}</details>"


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


def prs_html() -> str:
    """Open PRs in the org that involve the gh user, and ones awaiting my review."""
    code, user = run(["gh", "api", "user", "--jq", ".login"], timeout=20)
    if code:
        return f"<p class=err>gh: {esc(user)}</p>"
    out = []
    if USER and user != USER:
        out.append(
            f"<p class=err>gh is logged in as <b>{esc(user)}</b>, not {esc(USER)}: org PRs will be missing. "
            f"Run <code>gh auth login</code> or <code>gh auth switch -u {esc(USER)}</code>.</p>"
        )
    hidden = set(setting(HIDDEN, []))
    for key, label, qual in (("mine", "Involving me", "involves"), ("review", "Awaiting my review", "review-requested")):
        try:
            prs = pr_query(f"{f'org:{ORG} ' if ORG else ''}is:pr is:open {qual}:{user} sort:updated-desc", 50)
        except RuntimeError as e:
            out.append(f"<p class=err>{esc(e)}</p>")
            continue
        mine = key == "mine"
        hid = [p for p in prs if mine and pr_name(p) in hidden]
        prs = [p for p in prs if p not in hid]
        rows = "".join(pr_row(p, mine) for p in prs)
        out.append(
            f"<details class=grp data-g=pr-{key} open><summary><h4>{label} ({len(prs)})</h4></summary>"
            f"<table class=prs data-me='{esc(user)}'>{rows or '<tr><td class=meta>none</td></tr>'}</table>"
            f"{pr_hidden_html(hid)}</details>"
        )
    return "".join(out)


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
        return {"html": f"<p class=err>{esc(e)}</p>"}
    return {"html": f"<table class=prs>{''.join(map(pr_row, prs))}</table>" if prs else "<p class=meta>No PR found.</p>"}


def pr_buttons(name: str) -> str:
    """Agent and VS Code buttons for a PR, if those extensions are on."""
    out = form("/agent", "<i class='i i-agent'></i>", kind="pr", name=name) if agent() else ""
    return out + (form("/code", "<i class='i i-code'></i>", kind="pr", name=name) if enabled("vscode") else "")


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
    "prs": Source("Pull requests", lambda o: {"html": prs_html()}, "prs", "dash", 5, 5, every=60, order=10,
                  about="open PRs of the org that involve you; changed ones stand out"),
}
TARGETS = {"pr": pr_target}
GET = {
    "/prinfo": lambda q: cached("pr:" + q.get("pr", [""])[0], lambda: pr_info(q.get("pr", [""])[0]), "fresh" in q),
    "/prsearch": lambda q: pr_search(q.get("q", [""])[0]),
}
POST = {"/prhide": lambda q: pr_hide(str(q.get("pr", "")), bool(q.get("hide")))}

CSS = """
.prbar{flex:none;max-height:50vh;overflow:auto;background:#fff;border-bottom:1px solid #e2e8f0;font-size:13px;--pc:#22c55e;box-shadow:inset 3px 0 var(--pc)}
.prbar.draft{--pc:#94a3b8}.prbar.merged{--pc:#8b5cf6}.prbar.closed{--pc:#ef4444}
.prbar summary{cursor:pointer;list-style:none;padding:10px 16px 10px 18px;position:sticky;top:0;background:inherit;z-index:1}.prbar summary::-webkit-details-marker{display:none}
.pr-top{display:flex;align-items:center;gap:10px;min-width:0}.pr-title{font-size:15px;font-weight:650;letter-spacing:-.01em;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0;flex:1}
.pr-state{flex:none;font-size:11.5px;font-weight:600;padding:2px 9px;border-radius:999px;color:#fff;background:var(--pc)}
.pr-links{flex:none;display:flex;gap:6px}.pr-links .btn{font-size:12px;padding:4px 10px;text-decoration:none;color:inherit}
.pr-links .btn.primary{color:#fff}.pr-links .gh{width:14px;height:14px;fill:currentColor}
.pr-meta{display:flex;flex-wrap:wrap;align-items:center;gap:6px 6px;margin-top:8px;color:#64748b;font-size:12px}.pr-meta .badge{margin:0}
.pr-meta .sep{color:#cbd5e1}.pr-meta .av{margin-right:2px}.pr-meta a.badge{text-decoration:none;cursor:pointer}
.pr-meta code{font:11.5px "JetBrainsMono NF",ui-monospace,monospace;background:#f1f5f9;padding:1px 6px;border-radius:5px;color:#334155;max-width:260px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.pr-more{margin-left:auto;font-size:12px;white-space:nowrap;display:inline-flex;align-items:center;gap:4px;color:#64748b}.pr-more .i{width:12px;height:12px;transition:transform .15s}
.prbar[open] .pr-more .i{transform:rotate(90deg)}.add{color:#15803d}.del{color:#b91c1c}
.prbar .body{padding:6px 18px 14px;border-top:1px solid #f1f5f9;max-width:1100px;line-height:1.55}.prbar .body h4{margin:14px 0 4px;font-size:13px}
.prbar .body code{font:12px "JetBrainsMono NF",ui-monospace,monospace;background:#f1f5f9;padding:1px 4px;border-radius:4px}
a.ghl{display:inline-flex;align-items:center;gap:4px;color:#2563eb!important;font-weight:600;text-decoration:none;padding:0 6px 0 4px;border-radius:5px;background:#eff6ff}
a.ghl:hover{background:#dbeafe}a.ghl .gh{width:12px;height:12px;fill:currentColor}a.ghl .ext{font-size:10px;opacity:.7}
table.prs td.acts .act{display:inline-flex;margin:0 0 0 4px}
table.prs tr.chg td:first-child{box-shadow:inset 3px 0 #f59e0b;padding-left:10px}table.prs tr.chg{background:#fffbeb}
.prchg{display:flex;align-items:center;gap:6px;margin-top:3px;color:#92400e;font-size:12px;font-weight:500}
.prchg .i{width:12px;height:12px}.prchg button{margin-left:auto;font-size:11px;padding:1px 8px}
@media (prefers-color-scheme:dark){table.prs tr.chg{background:#2a2112}.prchg{color:#fcd34d}}
table.prs td{padding:9px 6px}.prh{display:flex;align-items:baseline;gap:8px}.prt{font-weight:600;font-size:13.5px;line-height:1.35}
.pst{flex:none;width:9px;height:9px;border-radius:50%;background:#22c55e;position:relative;top:-1px}.pst.draft{background:#94a3b8}.pst.merged{background:#8b5cf6}.pst.closed{background:#ef4444}
.pst-l{font-weight:600;text-transform:capitalize}.pst-l.merged{color:#7c3aed}.pst-l.closed{color:#dc2626}
table.prs .meta{margin:3px 0 0 17px;display:flex;flex-wrap:wrap;align-items:center;gap:0 5px}table.prs .meta a{color:inherit}
table.prs .meta code{font:11px "JetBrainsMono NF",ui-monospace,monospace;background:#f1f5f9;padding:0 5px;border-radius:4px;max-width:180px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.av{width:16px;height:16px;border-radius:50%;vertical-align:-3px;margin-right:4px}
.prb{margin:6px 0 0 17px}.prb .badge{cursor:default}.prb .badge .i{width:11px;height:11px;vertical-align:-1px}
.cmt{margin:4px 0 0 17px;padding:4px 8px;border-left:2px solid #e2e8f0;color:#475569;font-size:12px;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.cmt a{color:inherit}.prsearch{display:flex;flex-direction:column;gap:6px;margin-bottom:8px}
.prsearch input{font:inherit;font-size:13px;padding:6px 10px;border:1px solid #e2e8f0;border-radius:8px;background:inherit;color:inherit}
.prres:not(:empty){border:1px solid #e2e8f0;border-radius:8px;padding:2px 6px}
.prhid summary{display:inline-block;list-style:none;cursor:pointer;font-size:12px;margin:6px 0 4px}.prhid summary::-webkit-details-marker{display:none}
.prhr{display:flex;align-items:center;gap:8px;font-size:12px;padding:2px 0}.prhr .meta{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.prhr .act{margin:0 0 0 auto}
@media (prefers-color-scheme:dark){table.prs .meta code{background:#29292c;color:#cbd5e1}.cmt{border-color:#38383b;color:#94a3b8}
.prsearch input,.prres:not(:empty){border-color:#38383b}.pst-l.merged{color:#c4b5fd}.pst-l.closed{color:#fca5a5}}
@media (prefers-color-scheme:dark){
.prbar{background:#1a1a1d;border-color:#2f2f32;color:#e2e8f0}
.pr-meta,.pr-more{color:#94a3b8}.pr-meta .sep{color:#334155}
.prbar .body{border-color:#29292c}
.del{color:#f87171}.add{color:#4ade80}
.pr-meta code,.prbar .body code{background:#29292c;color:#cbd5e1}
a.ghl{color:#60a5fa!important;background:#172554}a.ghl:hover{background:#1e3a8a}
}"""

JS = f"const GH_SVG = {json.dumps(GH_SVG)};\n" + r"""
// PR tabs: title, links and a folded description above the terminal.
async function prBar(el, name) {
  const bar = document.createElement('details'); bar.className = 'prbar'; el.prepend(bar);
  bar.innerHTML = `<summary><div class=pr-top><span class=pr-title>${esc(name)}</span><span class=meta>loading…</span></div></summary>`;
  const d = await (await fetch('/prinfo?pr=' + encodeURIComponent(name))).json();
  if (d.error || !d.url) { bar.querySelector('.meta').textContent = d.error || 'no PR info'; return; }
  const st = d.state.toLowerCase(), c = d.checks, [repo, num] = name.split('#');
  const review = {APPROVED: ['ok', '✓ approved'], CHANGES_REQUESTED: ['bad', '✗ changes requested'], REVIEW_REQUIRED: ['warn', '○ needs review']}[d.review];
  const checks = c.fail ? ['bad', `✗ ${c.fail} failed`] : c.pending ? ['warn', `● ${c.pending} running`] : c.pass ? ['ok', `✓ ${c.pass} passed`] : null;
  const sep = '<span class=sep>·</span>';
  bar.classList.add(st);
  bar.innerHTML = `<summary>
    <div class=pr-top><span class=pr-state>${esc(d.state[0] + st.slice(1))}</span><span class=pr-title>${d.title}</span>
      <span class=pr-links><a class="btn primary" href="${esc(d.url)}" target=_blank>${GH_SVG}GitHub ↗</a>
      <a class=btn href="${esc(d.url)}/files" target=_blank>Files</a><a class=btn href="${esc(d.url)}/checks" target=_blank>Checks</a></span></div>
    <div class=pr-meta><a class=ghl href="${esc(d.url)}" target=_blank>${GH_SVG}${esc(repo)} #${esc(num)}</a>${sep}
      <span><img class=av src="https://github.com/${esc(d.author)}.png?size=32" alt="">${esc(d.author)}</span>${sep}
      <span><code>${esc(d.head)}</code> → <code>${esc(d.base)}</code></span>${sep}
      ${review ? `<span class="badge ${review[0]}">${review[1]}</span>` : ''}
      ${checks ? `<a class="badge ${checks[0]}" href="${esc(d.url)}/checks" target=_blank title="${c.pass} passed · ${c.fail} failed · ${c.pending} pending">${checks[1]}</a>` : ''}
      <span class=badge><b class=add>+${d.add}</b> <b class=del>−${d.del}</b> · ${d.files} files</span>${sep}
      <span>updated ${when(d.updated)}</span><span class=pr-more><i class="i i-chev"></i>Description</span></div></summary>
    <div class=body>${d.html || '<span class=meta>No description.</span>'}</div>`;
  bar.addEventListener('toggle', () => { const t = Object.values(terms).find(t => t.el === el); if (t && !el.hidden) t.fit.fit(); });
  const t = Object.values(terms).find(t => t.el === el); if (t && !el.hidden) t.fit.fit();
}
// PR panel: "Involving me" rows whose commits, comments, checks, review or conflict changed since you last looked stand out (amber),
// with what changed; the panel header counts them and the health light lists them. What you saw is kept in
// localStorage 'prSeen' ({"owner/repo#n": state}); a click on the row's ✓, a link or a button in it marks it seen.
// Your own commits and comments never count. The first load only records what is there.
let prChanged = [];
const prLoad = () => JSON.parse(localStorage.getItem('prSeen') || 'null');
function prWhat(a, b, me) {  // what differs between seen state a and current state b, in words
  if (!a) return ['new PR'];
  const w = [];
  if (a.c !== b.c && b.ca !== me) w.push('new commits');
  if (a.m !== b.m && b.mw !== me) w.push('comment by ' + b.mw);
  if (a.k !== b.k && b.k) w.push('checks ' + b.k.toLowerCase());
  if (a.r !== b.r) w.push(b.r ? b.r.toLowerCase().replace('_', ' ') : 'review reset');
  if (a.x !== b.x) w.push(b.x ? 'merge conflict' : 'conflict resolved');
  return w;
}
function prMark(P) {
  let seen = prLoad(); const first = !seen; seen = seen || {};
  const live = {}; prChanged = prChanged.filter(c => c.P !== P);
  // only "Involving me"; "Awaiting my review" never asks for attention
  P.body.querySelectorAll('[data-g=pr-mine] tr[data-pr]').forEach(tr => {
    const k = tr.dataset.pr, st = JSON.parse(tr.dataset.st), me = tr.closest('table').dataset.me;
    live[k] = 1;
    if (first) seen[k] = st;
    const w = prWhat(seen[k], st, me);
    if (!w.length) seen[k] = st;  // only your own changes (or nothing): take them as seen
    tr.classList.toggle('chg', !!w.length); tr.querySelector('.prchg')?.remove();
    if (!w.length) return;
    if (!prChanged.some(c => c.k === k)) prChanged.push({k, P, w});
    tr.cells[0].insertAdjacentHTML('beforeend', `<div class=prchg><i class="i i-spark"></i>${esc(w.join(' · '))}`
      + `<button class=btn data-prseen="${esc(k)}" title="mark as seen">✓ Seen</button></div>`);
  });
  P.body.querySelectorAll('[data-hid]').forEach(x => live[x.dataset.hid] = 1);  // hidden PRs keep what you saw
  if (!P.body.querySelector('.err')) for (const k of Object.keys(seen)) if (!live[k]) delete seen[k];  // closed PRs
  localStorage.setItem('prSeen', JSON.stringify(seen));
  const n = prChanged.filter(c => c.P === P).length;
  P.el.querySelector('.sact').innerHTML = n ? `<span class="badge warn">${n} changed</span><button class=btn data-prseen="*">Mark all seen</button>` : '';
  updateHealth();
}
function prSeenNow(k, P) {  // take the current state of one PR (or all with '*') as seen
  const seen = prLoad() || {};
  P.body.querySelectorAll('tr[data-pr]').forEach(tr => { if (k === '*' || tr.dataset.pr === k) seen[tr.dataset.pr] = JSON.parse(tr.dataset.st); });
  localStorage.setItem('prSeen', JSON.stringify(seen));
  for (const Q of Object.values(PANELS)) if (Q.p.src === 'github.prs' && Q.data) prMark(Q);
}
// Search box on top of the panel (kept across refreshes): find any PR and start an agent on it.
function prSearchBox(P) {
  if (P.prSearch) return P.prSearch;
  const box = P.prSearch = document.createElement('div'); box.className = 'prsearch';
  box.innerHTML = '<input type=search placeholder="Find any PR: repo#12, URL or words"><div class=prres></div>';
  const inp = box.querySelector('input'), res = box.querySelector('.prres'); let timer, n = 0;
  inp.addEventListener('input', () => {
    clearTimeout(timer); const q = inp.value.trim(), k = ++n;
    if (q.length < 2) { res.innerHTML = ''; return; }
    res.innerHTML = '<p class=meta>searching…</p>';
    timer = setTimeout(async () => {
      const d = await (await fetch('/prsearch?q=' + encodeURIComponent(q))).json();
      if (k === n) res.innerHTML = d.html;  // only the newest search
    }, 400);
  });
  inp.addEventListener('keydown', e => { if (e.key === 'Escape') { inp.value = ''; res.innerHTML = ''; } });
  return box;
}
hooks.viz.prs = {label: 'Pull requests', render(el, d, P) { VIZ.html.render(el, d, P); el.prepend(prSearchBox(P)); prMark(P); }};
hooks.health.push(() => prChanged.map(c => ({lvl: 'warn', text: `PR ${c.k}: ${c.w.join(', ')}`, tab: c.P.b.id})));
document.addEventListener('click', e => {
  const P = Object.values(PANELS).find(Q => Q.el.contains(e.target)); if (!P || P.p.src !== 'github.prs') return;
  const b = e.target.closest('[data-prseen]'), tr = e.target.closest('tr[data-pr]');
  if (b) prSeenNow(b.dataset.prseen, P);
  else if (tr && e.target.closest('a, button')) prSeenNow(tr.dataset.pr, P);
});
hooks.termAdd.push((t, m) => {  // agent tabs started from a PR's ▶ (title set by pr_target)
  const pr = /^pr-(.+)-(\d+)$/.exec(m.title);
  if (pr) { t.badge = 'PR'; t.title = pr[1] + ' #' + pr[2]; prBar(t.el, pr[1] + '#' + pr[2]); }
});
"""
