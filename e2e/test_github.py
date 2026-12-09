import json
import re
import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone

from e2e import TMP, WS, PageTest, expect, fake, server
from e2e.own import Dash, OwnPageTest, offline

# Fake gh: answers from files in its data folder, logs each call. A file starting with "ERR:" fails with that text.
FAKE_GH = """#!{py}
import json, pathlib, sys
D = pathlib.Path({dir!r})
a = sys.argv[1:]
with open(D / "calls.log", "a") as f:
    f.write(json.dumps(a) + "\\n")
def out(name):
    p = D / name
    if not p.exists():
        sys.stderr.write("fake gh: no " + name + "\\n"); sys.exit(1)
    t = p.read_text()
    if t.startswith("ERR:"):
        sys.stderr.write(t[4:]); sys.exit(1)
    sys.stdout.write(t)
if a[:2] == ["api", "user"]:
    out("user")
elif a[:2] == ["api", "graphql"]:
    f = dict(x.split("=", 1) for x in a[2:] if "=" in x)
    if "o" in f:
        out("one-%s-%s-%s.json" % (f["o"], f["r"], f["n"]))
    elif "involves:" in f["q"]:
        out("mine.json")
    elif "review-requested:" in f["q"]:
        out("review.json")
    else:
        out("search.json")
elif a[:2] == ["pr", "view"]:
    out("view-%s.json" % a[2])
else:
    sys.exit(1)
"""
NOW = datetime.now(timezone.utc)


def iso(minutes_ago: int) -> str:
    """An ISO time some minutes ago, as GitHub sends it."""
    return (NOW - timedelta(minutes=minutes_ago)).isoformat().replace("+00:00", "Z")


def pr(
    n: int,
    repo: str = "acme/app",
    title: str = "",
    state: str = "OPEN",
    draft: bool = False,
    review: str = "",
    mergeable: str = "MERGEABLE",
    oid: str = "c1",
    by: str = "bob",
    checks: str = "",
    comments: list | None = None,
    reviews: list | None = None,
    count: int = 0,
) -> dict:
    """One PR node as the graphql search returns it."""
    return {
        "number": n,
        "title": title or f"Change {n}",
        "url": f"https://github.com/{repo}/pull/{n}",
        "state": state,
        "isDraft": draft,
        "updatedAt": iso(30),
        "reviewDecision": review or None,
        "mergeable": mergeable,
        "additions": 10,
        "deletions": 2,
        "changedFiles": 3,
        "headRefName": f"feat-{n}",
        "baseRefName": "main",
        "totalCommentsCount": count,
        "author": {"login": "bob"},
        "repository": {"name": repo.split("/")[1], "nameWithOwner": repo},
        "commits": {
            "nodes": [
                {
                    "commit": {
                        "oid": oid,
                        "author": {"user": {"login": by}},
                        "statusCheckRollup": {"state": checks} if checks else None,
                    }
                }
            ]
        },
        "comments": {"nodes": comments or []},
        "reviews": {"nodes": reviews or []},
    }


def comment(who: str, text: str, minutes_ago: int = 5) -> dict:
    """An issue comment node."""
    return {
        "author": {"login": who},
        "bodyText": text,
        "createdAt": iso(minutes_ago),
        "url": "https://github.com/c",
    }


def search(*prs: dict) -> str:
    """A graphql search answer."""
    return json.dumps({"data": {"search": {"nodes": list(prs)}}})


def view(
    state: str = "OPEN",
    draft: bool = False,
    review: str = "",
    rollup: list | None = None,
    body: str = "Body **bold**",
    title: str = "Fix things",
) -> str:
    """`gh pr view --json` answer."""
    return json.dumps(
        {
            "title": title,
            "url": "https://github.com/acme/app/pull/1",
            "state": state,
            "isDraft": draft,
            "author": {"login": "bob"},
            "headRefName": "feat",
            "baseRefName": "main",
            "body": body,
            "reviewDecision": review,
            "additions": 5,
            "deletions": 1,
            "changedFiles": 2,
            "updatedAt": iso(60),
            "statusCheckRollup": rollup or [],
        }
    )


def prbar(page, tid: str):
    """The PR bar inside a tab's own element."""
    page.evaluate("id => terms[id].el.dataset.e2e = id", tid)
    return page.locator(f"[data-e2e='{tid}'] > .prbar")


class FakeGh:
    """A data folder for the fake gh, and the script pointing at it."""

    def __init__(self, user: str = "me") -> None:
        self.dir = TMP / f"gh-{uuid.uuid4().hex[:8]}"
        self.dir.mkdir()
        self.set("user", user)
        self.set("mine.json", search())
        self.set("review.json", search())
        self.script = FAKE_GH.format(py=sys.executable, dir=str(self.dir))

    def set(self, name: str, text: str) -> None:
        (self.dir / name).write_text(text)

    def calls(self) -> list[list[str]]:
        p = self.dir / "calls.log"
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


class GhTest(PageTest):
    """Base: the shared server with a fake gh whose answers each test sets."""

    def setUp(self) -> None:
        server()  # its start writes the default fakes
        self.gh = FakeGh()
        self.fake("gh", self.gh.script)
        self.n = int(uuid.uuid4().int % 90000) + 1000  # PR numbers unique per test (/prinfo caches by name)
        super().setUp()
        offline(self.ctx)

    def fresh_page(self) -> None:
        """Reload with nothing seen yet: the first PR load records what is there (the reload gets the cached data)."""
        self.refresh()
        self.page.evaluate("localStorage.removeItem('prSeen')")
        self.page.reload()
        self.page.wait_for_function("() => localStorage.getItem('prSeen') !== null")

    def panel(self):
        return self.page.locator(".grid-stack-item[gs-id=github-prs]")

    def refresh(self) -> None:
        self.page.click("#refbtn")
        expect(self.page.locator("#refbtn")).not_to_have_class(
            re.compile(r"\bloading\b")
        )

    def row(self, name: str):
        return self.panel().locator(f"tr[data-pr='{name}']")

    def seen(self) -> dict:
        return json.loads(self.page.evaluate("localStorage.getItem('prSeen') || '{}'"))


class PrPanelTest(GhTest):
    """PR panel rows: groups, badges, newest comment, states."""

    def test_rows_and_badges(self) -> None:
        n = self.n
        self.gh.set(
            "mine.json",
            search(
                pr(
                    n,
                    title="Fix ABC",
                    review="APPROVED",
                    checks="SUCCESS",
                    mergeable="CONFLICTING",
                    count=4,
                    comments=[comment("carol", "Looks good, one nit " + "x" * 200)],
                ),
                pr(n + 1, draft=True, review="CHANGES_REQUESTED", checks="FAILURE"),
                pr(
                    n + 2,
                    state="MERGED",
                    review="REVIEW_REQUIRED",
                    checks="PENDING",
                    reviews=[
                        {
                            "author": None,
                            "bodyText": "",
                            "submittedAt": iso(2),
                            "state": "COMMENTED",
                            "url": "https://github.com/r",
                        }
                    ],
                ),
            ),
        )
        self.gh.set("review.json", search())
        self.refresh()
        p = self.panel()
        expect(p.locator("summary h4").first).to_have_text("Involving me (3)")
        expect(p.locator("summary h4").nth(1)).to_have_text("Awaiting my review (0)")
        expect(p.locator("[data-g=pr-review] td.meta")).to_have_text("none")
        a = self.row(f"acme/app#{n}")
        expect(a.locator(".prt")).to_have_text("Fix ABC")
        expect(a.locator(".prb")).to_contain_text("✓ approved")
        expect(a.locator(".prb")).to_contain_text("✓ checks")
        expect(a.locator(".prb")).to_contain_text("⚠ conflict")
        expect(a.locator(".prb")).to_contain_text("+10 −2 · 3 files")
        expect(a.locator(".prb")).to_contain_text("4")
        expect(a.locator(".cmt")).to_contain_text("carol")
        expect(a.locator(".cmt")).to_contain_text("…")  # long comments are cut
        expect(a.locator(".meta")).to_contain_text(f"feat-{n}")
        b = self.row(f"acme/app#{n + 1}")
        expect(b.locator(".pst")).to_have_class("pst draft")
        expect(b.locator(".pst-l")).to_have_text("draft")
        expect(b.locator(".prb")).to_contain_text("✗ changes requested")
        expect(b.locator(".prb")).to_contain_text("✗ checks")
        c = self.row(f"acme/app#{n + 2}")
        expect(c.locator(".pst-l")).to_have_text("merged")
        expect(c.locator(".prb")).to_contain_text("○ needs review")
        expect(c.locator(".prb")).to_contain_text("● checks")
        expect(c.locator(".cmt")).to_contain_text(
            "? · "
        )  # a review by a deleted user, no text: its state
        expect(c.locator(".cmt")).to_contain_text("commented")

    def test_query_error_per_group(self) -> None:
        self.gh.set("mine.json", search(pr(self.n)))
        self.gh.set("review.json", "ERR:GraphQL: rate limit")
        self.refresh()
        expect(self.panel().locator("p.err")).to_contain_text("GraphQL: rate limit")
        expect(self.row(f"acme/app#{self.n}")).to_be_visible()

    def test_title_escaped(self) -> None:
        self.gh.set("mine.json", search(pr(self.n, title="PROJ-7 <b>bold</b>")))
        self.refresh()
        expect(self.row(f"acme/app#{self.n}").locator(".prt")).to_have_text(
            "PROJ-7 <b>bold</b>"
        )


class ChangeMarkTest(GhTest):
    """Rows that changed since you last looked stand out, with what changed; ✓ Seen and Mark all seen."""

    def setUp(self) -> None:
        super().setUp()
        self.k = f"acme/app#{self.n}"
        self.base = {"oid": "c1", "by": "bob", "checks": "PENDING", "review": "REVIEW_REQUIRED", "mergeable": "MERGEABLE"}
        self.gh.set("mine.json", search(pr(self.n, **self.base), pr(self.n + 1)))
        self.fresh_page()
        expect(self.row(self.k)).to_be_visible()
        self.assertIn(self.k, self.seen())  # the first load only records what is there
        expect(self.row(self.k)).not_to_have_class(re.compile(r"\bchg\b"))

    def change(self, **kw) -> None:
        self.gh.set(
            "mine.json", search(pr(self.n, **{**self.base, **kw}), pr(self.n + 1))
        )
        self.refresh()

    def test_every_kind_of_change(self) -> None:
        self.change(
            oid="c2",
            checks="FAILURE",
            review="CHANGES_REQUESTED",
            mergeable="CONFLICTING",
            comments=[comment("carol", "please fix")],
        )
        r = self.row(self.k)
        expect(r).to_have_class(re.compile(r"\bchg\b"))
        expect(r.locator(".prchg")).to_have_text(
            re.compile(
                "new commits · comment by carol · checks failure · changes requested · merge conflict"
            )
        )
        sact = self.panel().locator(".sact")
        expect(sact).to_contain_text("1 changed")
        h = self.page.locator("#health")
        expect(h).to_have_attribute(
            "title", re.compile(f"PR {re.escape(self.k)}: new commits")
        )
        r.locator("[data-prseen]").click()
        expect(r).not_to_have_class(re.compile(r"\bchg\b"))
        expect(sact).to_be_empty()
        self.change(
            oid="c2",
            checks="FAILURE",
            review="",
            mergeable="MERGEABLE",
            comments=[comment("carol", "please fix")],
        )
        expect(r.locator(".prchg")).to_have_text(
            re.compile("review reset · conflict resolved")
        )

    def test_own_changes_are_seen(self) -> None:
        self.change(oid="c9", by="me", comments=[comment("me", "my note")])
        expect(self.row(self.k)).not_to_have_class(re.compile(r"\bchg\b"))
        self.assertEqual(self.seen()[self.k]["c"], "c9")  # taken as seen

    def test_checks_cleared_is_not_a_change(self) -> None:
        self.change(checks="")
        expect(self.row(self.k)).not_to_have_class(re.compile(r"\bchg\b"))

    def test_new_pr_and_mark_all(self) -> None:
        self.gh.set(
            "mine.json",
            search(pr(self.n, **{**self.base, "oid": "c5"}), pr(self.n + 1), pr(self.n + 2)),
        )
        self.refresh()
        expect(self.row(f"acme/app#{self.n + 2}").locator(".prchg")).to_contain_text(
            "new PR"
        )
        sact = self.panel().locator(".sact")
        expect(sact).to_contain_text("2 changed")
        sact.locator("[data-prseen='*']").click()
        expect(self.panel().locator("tr.chg")).to_have_count(0)
        expect(sact).to_be_empty()

    def test_link_click_marks_seen(self) -> None:
        self.change(oid="c3")
        r = self.row(self.k)
        expect(r).to_have_class(re.compile(r"\bchg\b"))
        with self.ctx.expect_page() as new:
            r.locator("a.ghl").click()
        new.value.close()
        expect(r).not_to_have_class(re.compile(r"\bchg\b"))

    def test_closed_pr_leaves_seen(self) -> None:
        self.gh.set("mine.json", search(pr(self.n + 1)))
        self.refresh()
        expect(self.row(self.k)).to_have_count(0)
        self.page.wait_for_function(
            "k => !(k in JSON.parse(localStorage.getItem('prSeen')))", arg=self.k
        )

    def test_hide_and_show(self) -> None:
        self.gh.set("review.json", search(pr(self.n, **self.base)))
        self.refresh()
        mine = self.panel().locator("[data-g=pr-mine]")
        review = self.panel().locator("[data-g=pr-review]")
        expect(review.locator("form[action='/prhide']")).to_have_count(0)  # only "Involving me" rows hide
        self.row(self.k).first.locator("button[title='hide from this list']").click()
        expect(mine.locator(f"tr[data-pr='{self.k}']")).to_have_count(0)
        expect(mine.locator("h4")).to_have_text("Involving me (1)")
        expect(review.locator(f"tr[data-pr='{self.k}']")).to_have_count(1)
        hid = mine.locator("details.prhid")
        expect(hid.locator("summary")).to_have_text("Show hidden (1)")
        hid.locator("summary").click()
        item = hid.locator(f".prhr[data-hid='{self.k}']")
        expect(item).to_contain_text(f"Change {self.n}")
        self.assertIn(self.k, self.seen())  # hidden is not closed: what you saw stays
        self.gh.set(
            "mine.json", search(pr(self.n, **{**self.base, "oid": "c7"}), pr(self.n + 1))
        )
        self.refresh()
        expect(self.panel().locator(".sact")).to_be_empty()  # a hidden PR never asks for attention
        item.locator("button", has_text="Show").click()
        r = mine.locator(f"tr[data-pr='{self.k}']")
        expect(r).to_be_visible()
        expect(r.locator(".prchg")).to_have_text(re.compile("new commits"))
        expect(mine.locator("details.prhid")).to_have_count(0)

    def test_seen_kept_when_gh_fails(self) -> None:
        self.gh.set("mine.json", "ERR:network down")
        self.refresh()
        expect(self.panel().locator("p.err")).to_contain_text("network down")
        self.assertIn(self.k, self.seen())  # an error does not count as "closed"


class PrSearchTest(GhTest):
    """The search box on the PR panel: repo#n, URL, words; debounced; Escape clears."""

    def box(self):
        return self.panel().locator(".prsearch input[type=search]")

    def test_by_name_url_and_words(self) -> None:
        n = self.n
        self.gh.set(
            f"one-acme-app-{n}.json",
            json.dumps(
                {"data": {"repository": {"pullRequest": pr(n, title="Found it")}}}
            ),
        )
        res = self.panel().locator(".prres")
        self.refresh()
        self.box().fill("x")
        expect(res).to_be_empty()  # under 2 letters
        self.box().fill(f"acme/app#{n}")
        expect(res.locator(".prt")).to_have_text("Found it")
        self.box().fill(f"https://github.com/acme/app/pull/{n}")
        expect(res.locator(".prt")).to_have_text("Found it")
        self.gh.set("search.json", search(pr(n + 5, title="By words")))
        self.box().fill("some words")
        expect(res.locator(".prt")).to_have_text("By words")
        self.box().press("Escape")
        expect(self.box()).to_have_value("")
        expect(res).to_be_empty()

    def test_not_found_and_errors(self) -> None:
        res = self.panel().locator(".prres")
        self.refresh()
        self.gh.set(f"one-acme-app-{self.n}.json", "ERR:Could not resolve: NOT_FOUND")
        self.box().fill(f"acme/app#{self.n}")
        expect(res).to_have_text("No PR found.")
        self.gh.set(f"one-acme-app-{self.n + 1}.json", "ERR:HTTP 502")
        self.box().fill(f"acme/app#{self.n + 1}")
        expect(res.locator(".err")).to_contain_text("HTTP 502")
        self.gh.set(
            f"one-acme-app-{self.n + 2}.json",
            json.dumps({"data": {"repository": None}}),
        )
        self.box().fill(f"acme/app#{self.n + 2}")
        expect(res).to_have_text("No PR found.")
        self.gh.set("search.json", "not json")
        self.box().fill("broken answer")
        expect(res.locator(".err")).to_be_visible()

    def test_debounced(self) -> None:
        self.gh.set("search.json", search(pr(self.n, title="Last only")))
        self.refresh()
        self.box().press_sequentially("abcdef", delay=40)  # faster than the 400 ms wait
        expect(self.panel().locator(".prres .prt")).to_have_text("Last only")
        qs = [
            c
            for c in self.gh.calls()
            if c[:2] == ["api", "graphql"] and any(x.startswith("q=is:pr ") and "is:open" not in x for x in c)
        ]
        self.assertEqual(len(qs), 1, qs)
        self.assertIn("q=is:pr abcdef sort:updated-desc", qs[0])

    def test_kept_across_refresh(self) -> None:
        self.gh.set("search.json", search(pr(self.n, title="Stay")))
        self.refresh()
        self.box().fill("stay here")
        expect(self.panel().locator(".prres .prt")).to_have_text("Stay")
        self.refresh()
        expect(self.box()).to_have_value("stay here")


class PrTabTest(GhTest):
    """A PR's agent button opens an agent tab with the PR bar: state, review, checks, description."""

    def open_tab(self, n: int, click: bool = False) -> str:
        before = set(self.page.evaluate("Object.keys(terms)"))
        if click:
            self.row(f"acme/app#{n}").locator("form[action='/agent'] button").click()
        else:
            self.post("/agent", {"kind": "pr", "name": f"acme/app#{n}"})
        self.page.wait_for_function(
            "n => Object.keys(terms).length > n", arg=len(before)
        )
        tid = next(
            i for i in self.page.evaluate("Object.keys(terms)") if i not in before
        )
        self.addCleanup(lambda: self.post("/term/close", {"id": int(tid)}))
        self.page.click(f"#tabs .tab[data-id='{tid}']")
        return tid


    def test_row_button_opens_tab(self) -> None:
        n = self.n
        self.gh.set("mine.json", search(pr(n)))
        self.gh.set(
            f"view-{n}.json",
            view(
                review="APPROVED",
                rollup=[
                    {
                        "name": "ci",
                        "workflowName": "w",
                        "conclusion": "FAILURE",
                        "startedAt": "2026-01-01T00:00:00Z",
                    },
                    {
                        "name": "ci",
                        "workflowName": "w",
                        "conclusion": "SUCCESS",
                        "startedAt": "2026-01-02T00:00:00Z",
                    },
                    {"context": "lint", "state": "SUCCESS"},
                ],
            ),
        )
        self.refresh()
        tid = self.open_tab(n, click=True)
        tab = self.page.locator(f"#tabs .tab[data-id='{tid}']")
        expect(tab.locator(".tbadge")).to_have_text("PR")
        expect(tab.locator(".tl")).to_have_text(f"acme/app #{n}")
        bar = prbar(self.page, tid)
        expect(bar).to_have_class(re.compile(r"\bopen\b"))
        expect(bar.locator(".pr-state")).to_have_text("Open")
        expect(bar.locator(".pr-title")).to_have_text("Fix things")
        expect(bar.locator(".pr-meta")).to_contain_text("✓ approved")
        expect(bar.locator(".pr-meta")).to_contain_text(
            "✓ 2 passed"
        )  # the rerun replaced the failed run
        expect(bar.locator(".pr-meta")).to_contain_text("+5 −1 · 2 files")
        expect(bar.locator(".pr-meta")).to_contain_text("feat")
        bar.locator("summary").click()
        expect(bar.locator(".body b")).to_have_text("bold")
        # the agent got the PR prompt
        self.page.wait_for_function(
            "id => { const b = terms[id].term.buffer.active; let s = ''; for (let i = 0; i < b.length; i++) s += b.getLine(i).translateToString(true); return s.includes('gh pr view'); }",
            arg=tid,
            timeout=15000,
        )

    def test_draft_changes_failed(self) -> None:
        self.gh.set(
            f"view-{self.n}.json",
            view(
                draft=True,
                review="CHANGES_REQUESTED",
                rollup=[
                    {"name": "a", "conclusion": "FAILURE"},
                    {"name": "b", "status": "IN_PROGRESS"},
                ],
            ),
        )
        tid = self.open_tab(self.n)
        bar = prbar(self.page, tid)
        expect(bar).to_have_class(re.compile(r"\bdraft\b"))
        expect(bar.locator(".pr-state")).to_have_text("Draft")
        expect(bar.locator(".pr-meta")).to_contain_text("✗ changes requested")
        expect(bar.locator(".pr-meta")).to_contain_text("✗ 1 failed")

    def test_merged_review_required_pending(self) -> None:
        self.gh.set(
            f"view-{self.n}.json",
            view(
                state="MERGED",
                review="REVIEW_REQUIRED",
                rollup=[{"name": "a", "status": "QUEUED"}],
            ),
        )
        tid = self.open_tab(self.n)
        bar = prbar(self.page, tid)
        expect(bar).to_have_class(re.compile(r"\bmerged\b"))
        expect(bar.locator(".pr-meta")).to_contain_text("○ needs review")
        expect(bar.locator(".pr-meta")).to_contain_text("● 1 running")

    def test_closed_no_checks_no_body(self) -> None:
        self.gh.set(f"view-{self.n}.json", view(state="CLOSED", body=""))
        tid = self.open_tab(self.n)
        bar = prbar(self.page, tid)
        expect(bar).to_have_class(re.compile(r"\bclosed\b"))
        expect(bar.locator(".pr-meta .badge")).to_have_count(1)  # only the size
        bar.locator("summary").click()
        expect(bar.locator(".body")).to_have_text("No description.")

    def test_error(self) -> None:
        self.gh.set(f"view-{self.n}.json", "ERR:no pull requests found")
        tid = self.open_tab(self.n)
        expect(prbar(self.page, tid).locator(".meta")).to_contain_text(
            "no pull requests found"
        )

    def test_bad_json(self) -> None:
        self.gh.set(f"view-{self.n}.json", "{oops")
        tid = self.open_tab(self.n)
        expect(prbar(self.page, tid).locator(".meta")).to_have_text("{oops")

    def test_cloned_repo_is_cwd(self) -> None:
        name = f"gh{uuid.uuid4().hex[:6]}"
        repo = WS / name
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        self.addCleanup(subprocess.run, ["rm", "-rf", str(repo)], check=False)
        self.gh.set(f"view-{self.n}.json", view())
        before = set(self.page.evaluate("Object.keys(terms)"))
        self.post("/agent", {"kind": "pr", "name": f"acme/{name}#{self.n}"})
        self.page.wait_for_function(
            "n => Object.keys(terms).length > n", arg=len(before)
        )
        tid = next(
            i for i in self.page.evaluate("Object.keys(terms)") if i not in before
        )
        self.addCleanup(lambda: self.post("/term/close", {"id": int(tid)}))
        self.assertEqual(self.page.evaluate("id => terms[id].cwd", tid), str(repo))

    def test_bad_name(self) -> None:
        r = self.post(
            "/agent", {"kind": "pr", "name": "no-owner#1"}
        )  # no org set: the owner is needed
        self.assertEqual(r["toast"]["kind"], "err")
        self.assertIn("bad PR", r["toast"]["title"])
        info = self.page.evaluate("fetch('/prinfo?pr=' + encodeURIComponent('not a pr')).then(r => r.json())")
        self.assertEqual(info, {})  # a PR bar for it would say "no PR info"


class OrgUserTest(OwnPageTest):
    """With [github] org and user set: the wrong-account warning, org-only queries, short PR names."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.gh = FakeGh(user="someone")
        cls.gh.set("mine.json", search(pr(7)))
        cls.gh.set("view-7.json", view())
        server()  # its start writes the default fakes (BIN is shared)
        cls.restore = fake("gh", cls.gh.script)
        cls.dash = Dash("gh", '[github]\norg = "acme"\nuser = "me"\n')

    @classmethod
    def tearDownClass(cls) -> None:
        super().tearDownClass()
        cls.restore()

    def test_wrong_account_and_org(self) -> None:
        p = self.page.locator(".grid-stack-item[gs-id=github-prs]")
        expect(p.locator("p.err")).to_contain_text("gh is logged in as someone, not me")
        expect(p.locator("tr[data-pr='acme/app#7']")).to_be_visible()
        qs = [x for c in self.gh.calls() for x in c if x.startswith("q=")]
        self.assertTrue(all(q.startswith("q=org:acme ") for q in qs), qs)

    def test_short_name_tab(self) -> None:
        before = set(self.page.evaluate("Object.keys(terms)"))
        self.post("/agent", {"kind": "pr", "name": "app#7"})
        self.page.wait_for_function(
            "n => Object.keys(terms).length > n", arg=len(before)
        )
        tid = next(
            i for i in self.page.evaluate("Object.keys(terms)") if i not in before
        )
        self.addCleanup(lambda: self.post("/term/close", {"id": int(tid)}))
        expect(self.page.locator(f"#tabs .tab[data-id='{tid}'] .tl")).to_have_text(
            "app #7"
        )
        expect(prbar(self.page, tid).locator(".pr-title")).to_have_text(
            "Fix things"
        )
