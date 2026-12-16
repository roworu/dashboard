import json
import time
import re
import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone

from e2e import TMP, WS, PageTest, expect, fake, server, tmux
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
    elif "author:" in f["q"]:
        out("author.json")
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
    return page.locator(f"[data-e2e='{tid}'] .prbar")


class FakeGh:
    """A data folder for the fake gh, and the script pointing at it."""

    def __init__(self, user: str = "me") -> None:
        self.dir = TMP / f"gh-{uuid.uuid4().hex[:8]}"
        self.dir.mkdir()
        self.set("user", user)
        self.set("mine.json", search())
        self.set("author.json", search())
        self.set("review.json", search())
        self.script = FAKE_GH.format(py=sys.executable, dir=str(self.dir))

    def set(self, name: str, text: str) -> None:
        (self.dir / name).write_text(text)

    def calls(self) -> list[list[str]]:
        p = self.dir / "calls.log"
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


class GhTest(PageTest):
    """Base: the shared server with a fake gh whose answers each test sets; the PRs view."""

    def setUp(self) -> None:
        server()  # its start writes the default fakes
        self.gh = FakeGh()
        self.fake("gh", self.gh.script)
        self.n = int(uuid.uuid4().int % 90000) + 1000  # PR numbers unique per test (/prinfo caches by name)
        super().setUp()
        offline(self.ctx)
        self.page.click("#bar a[data-v=prs]")

    def refresh(self) -> None:
        """Draw the view from fresh gh answers."""
        with self.page.expect_response(lambda r: "/data?src=github.prs" in r.url and "fresh=1" in r.url):
            self.page.evaluate("draw(true)")

    def fresh_page(self) -> None:
        """Reload with nothing seen yet: the first PR load records what is there."""
        self.refresh()
        self.page.evaluate("localStorage.removeItem('prSeen')")
        self.page.reload()
        self.page.wait_for_function("() => localStorage.getItem('prSeen') !== null")

    def row(self, name: str):
        return self.page.locator(f"#view .row[data-pr='{name}']")

    def seen(self) -> dict:
        return json.loads(self.page.evaluate("localStorage.getItem('prSeen') || '{}'"))


class PrViewTest(GhTest):
    """PR rows: groups, badges, newest comment, states, errors."""

    def test_rows_and_badges(self) -> None:
        n = self.n
        self.gh.set("mine.json", search(
            pr(n, title="Fix <b>ABC</b>", review="APPROVED", checks="SUCCESS", mergeable="CONFLICTING", count=4,
               comments=[comment("carol", "Looks good, one nit " + "x" * 200)]),
            pr(n + 1, draft=True, review="CHANGES_REQUESTED", checks="FAILURE"),
            pr(n + 2, state="MERGED", review="REVIEW_REQUIRED", checks="PENDING",
               reviews=[{"author": None, "bodyText": "", "submittedAt": iso(2), "state": "COMMENTED", "url": "https://github.com/r"}])))
        self.refresh()
        h = self.page.locator("#view h3")
        expect(h.first).to_have_text("Opened by me 0")
        expect(h.nth(1)).to_have_text("Involving me 3")
        expect(h.nth(2)).to_have_text("Awaiting my review 0")
        a = self.row(f"acme/app#{n}")
        expect(a.locator("a.name")).to_have_text("Fix <b>ABC</b>")  # escaped
        for t in ("✓ approved", "✓ checks", "⚠ conflict", "+10 −2 · 3 files"):
            expect(a.locator(".top")).to_contain_text(t)
        expect(a.locator(".cmt")).to_contain_text("carol")
        expect(a.locator(".cmt")).to_contain_text("…")  # long comments are cut
        expect(a.locator(".sub")).to_contain_text(f"feat-{n}")
        b = self.row(f"acme/app#{n + 1}")
        for t in ("draft", "✗ changes requested", "✗ checks"):
            expect(b.locator(".top")).to_contain_text(t)
        c = self.row(f"acme/app#{n + 2}")
        for t in ("merged", "○ needs review", "● checks running"):
            expect(c.locator(".top")).to_contain_text(t)
        expect(c.locator(".cmt")).to_contain_text("commented")  # a review by a deleted user, no text: its state

    def test_query_error_per_group(self) -> None:
        self.gh.set("mine.json", search(pr(self.n)))
        self.gh.set("review.json", "ERR:GraphQL: rate limit")
        self.refresh()
        expect(self.page.locator("#view p.err")).to_contain_text("GraphQL: rate limit")
        expect(self.row(f"acme/app#{self.n}")).to_be_visible()


class ChangeMarkTest(GhTest):
    """Rows that changed since you last looked stand out, with what changed; seen, mark all seen, hide."""

    def setUp(self) -> None:
        super().setUp()
        self.k = f"acme/app#{self.n}"
        self.base = {"oid": "c1", "by": "bob", "checks": "PENDING", "review": "REVIEW_REQUIRED", "mergeable": "MERGEABLE"}
        self.gh.set("mine.json", search(pr(self.n, **self.base), pr(self.n + 1)))
        self.fresh_page()
        expect(self.row(self.k)).to_be_visible()
        self.assertIn(self.k, self.seen())  # the first load only records what is there
        expect(self.row(self.k)).not_to_have_class(re.compile(r"\bchg\b"))

    def change(self, *more: dict, **kw) -> None:
        self.gh.set("mine.json", search(pr(self.n, **{**self.base, **kw}), pr(self.n + 1), *more))
        self.refresh()

    def test_every_kind_of_change(self) -> None:
        self.change(oid="c2", checks="FAILURE", review="CHANGES_REQUESTED", mergeable="CONFLICTING", comments=[comment("carol", "please fix")])
        r = self.row(self.k)
        expect(r).to_have_class(re.compile(r"\bchg\b"))
        expect(r.locator(".prchg")).to_contain_text("new commits · comment by carol · checks failure · changes requested · merge conflict")
        expect(self.page.locator("#view .vh")).to_contain_text("1 changed")
        r.locator("[data-seen]").click()
        expect(r).not_to_have_class(re.compile(r"\bchg\b"))
        expect(self.page.locator("#view .vh")).not_to_contain_text("changed")
        self.change(oid="c2", checks="FAILURE", review="", mergeable="MERGEABLE", comments=[comment("carol", "please fix")])
        expect(r.locator(".prchg")).to_contain_text("review reset · conflict resolved")

    def test_own_changes_and_cleared_checks(self) -> None:
        self.change(oid="c9", by="me", checks="", comments=[comment("me", "my note")])
        expect(self.row(self.k)).not_to_have_class(re.compile(r"\bchg\b"))
        self.assertEqual(self.seen()[self.k]["c"], "c9")  # taken as seen

    def test_new_pr_mark_all_and_closed(self) -> None:
        self.change(pr(self.n + 2), oid="c5")
        expect(self.row(f"acme/app#{self.n + 2}").locator(".prchg")).to_contain_text("new PR")
        expect(self.page.locator("#view .vh")).to_contain_text("2 changed")
        self.page.click("#view [data-seen='*']")
        expect(self.page.locator("#view .row.chg")).to_have_count(0)
        self.gh.set("mine.json", search(pr(self.n + 1)))
        self.refresh()
        expect(self.row(self.k)).to_have_count(0)
        self.page.wait_for_function("k => !(k in JSON.parse(localStorage.getItem('prSeen')))", arg=self.k)

    def test_link_click_marks_seen(self) -> None:
        self.change(oid="c3")
        r = self.row(self.k)
        expect(r).to_have_class(re.compile(r"\bchg\b"))
        with self.ctx.expect_page() as new:
            r.locator("a.name").click()
        new.value.close()
        expect(r).not_to_have_class(re.compile(r"\bchg\b"))

    def test_hide_and_show(self) -> None:
        self.gh.set("review.json", search(pr(self.n, **self.base)))
        self.refresh()
        expect(self.page.locator(f"#view .row[data-pr='{self.k}'] button[data-post='/prhide']")).to_have_count(1)  # only in "Involving me"
        self.row(self.k).locator("button[data-post='/prhide']").click()
        expect(self.row(self.k)).to_have_count(1)  # still awaiting review
        expect(self.page.locator("#view h3").nth(1)).to_have_text("Involving me 1")
        hid = self.page.locator("#view details[data-k=prhid]")
        expect(hid.locator("summary")).to_have_text("1 hidden")
        hid.locator("summary").click()
        expect(hid).to_contain_text(f"Change {self.n}")
        self.assertIn(self.k, self.seen())  # hidden is not closed: what you saw stays
        self.change(oid="c7")
        expect(self.page.locator("#view .vh")).not_to_contain_text("changed")  # a hidden PR never asks for attention
        hid.locator("button", has_text="show").click()
        r = self.page.locator(f"#view .row.chg[data-pr='{self.k}']")
        expect(r.locator(".prchg")).to_contain_text("new commits")
        expect(hid).to_have_count(0)

    def test_seen_kept_when_gh_fails(self) -> None:
        self.gh.set("mine.json", "ERR:network down")
        self.refresh()
        expect(self.page.locator("#view .err")).to_contain_text("network down")
        self.assertIn(self.k, self.seen())  # an error does not count as "closed"


class PrSearchTest(GhTest):
    """The search box: repo#n, URL, words; only the last of fast typing is asked; kept across a refresh."""

    def test_search(self) -> None:
        n = self.n
        box, res = self.page.locator("#view input[data-prq]"), self.page.locator("#view .prres")
        self.gh.set(f"one-acme-app-{n}.json", json.dumps({"data": {"repository": {"pullRequest": pr(n, title="Found it")}}}))
        self.refresh()
        box.fill("x")
        expect(res).to_be_empty()  # under 2 letters
        box.fill(f"acme/app#{n}")
        expect(res.locator("a.name")).to_have_text("Found it")
        box.fill(f"https://github.com/acme/app/pull/{n}")
        expect(res.locator("a.name")).to_have_text("Found it")
        self.gh.set(f"one-acme-app-{n + 1}.json", "ERR:Could not resolve: NOT_FOUND")
        box.fill(f"acme/app#{n + 1}")
        expect(res).to_have_text("No PR found.")
        self.gh.set(f"one-acme-app-{n + 2}.json", "ERR:HTTP 502")
        box.fill(f"acme/app#{n + 2}")
        expect(res.locator(".err")).to_contain_text("HTTP 502")
        self.gh.set("search.json", search(pr(n + 5, title="By words")))
        box.fill("")
        box.press_sequentially("abcdef", delay=40)  # faster than the 400 ms wait
        expect(res.locator("a.name")).to_have_text("By words")
        qs = [c for c in self.gh.calls() if c[:2] == ["api", "graphql"] and any(x.startswith("q=is:pr ") and "is:open" not in x for x in c)]
        self.assertEqual(len(qs), 1, qs)
        self.assertIn("q=is:pr abcdef sort:updated-desc", qs[0])
        self.refresh()
        expect(box).to_have_value("abcdef")
        expect(res.locator("a.name")).to_have_text("By words")


class PrTabTest(GhTest):
    """A PR's agent button opens an agent tab with the PR bar: state, review, checks, description."""

    def open_tab(self, name: str, click: bool = False) -> str:
        before = set(self.page.evaluate("Object.keys(terms)"))
        if click:
            self.row(name).locator("button[data-post='/agent']").click()
        else:
            self.page.evaluate("n => post('/agent', {kind: 'pr', name: n}).then(handle)", name)
        self.page.wait_for_function("n => Object.keys(terms).some(i => !n.includes(i))", arg=list(before))
        tid = next(i for i in self.page.evaluate("Object.keys(terms)") if i not in before)
        self.addCleanup(lambda: self.post("/term/close", {"id": int(tid)}))
        return tid

    def test_row_button_opens_tab(self) -> None:
        n = self.n
        self.gh.set("mine.json", search(pr(n)))
        self.gh.set(f"view-{n}.json", view(review="APPROVED", rollup=[
            {"name": "ci", "workflowName": "w", "conclusion": "FAILURE", "startedAt": "2026-01-01T00:00:00Z"},
            {"name": "ci", "workflowName": "w", "conclusion": "SUCCESS", "startedAt": "2026-01-02T00:00:00Z"},
            {"context": "lint", "state": "SUCCESS"}]))
        self.refresh()
        tid = self.open_tab(f"acme/app#{n}", click=True)
        expect(self.page.locator(f"#tabs a.tab[data-v='term:{tid}']")).to_contain_text(f"app #{n}")
        bar = prbar(self.page, tid)
        s = bar.locator("summary")
        expect(s.locator("b").first).to_have_text("Fix things")
        for t in ("open", "✓ approved", "✓ 2 passed", "+5 −1 · 2 files", "feat"):  # the rerun replaced the failed run
            expect(s).to_contain_text(t)
        s.click()
        expect(bar.locator(".doc b")).to_have_text("bold")
        end = time.time() + 15  # the agent got the PR prompt: tmux's copy of the pane (the browser's may show a redraw at a wrap)
        while "gh pr view" not in tmux("capture-pane", "-p", "-J", "-S", "-", "-t", f"tab-{tid}").stdout.replace("\n", ""):
            self.assertLess(time.time(), end)
            time.sleep(0.2)

    def test_states(self) -> None:
        """Draft, merged and closed PRs; failed and running checks; no description; errors."""
        cases = [
            (view(draft=True, review="CHANGES_REQUESTED", rollup=[{"name": "a", "conclusion": "FAILURE"}, {"name": "b", "status": "IN_PROGRESS"}]),
             ["draft", "✗ changes requested", "✗ 1 failed"]),
            (view(state="MERGED", review="REVIEW_REQUIRED", rollup=[{"name": "a", "status": "QUEUED"}]), ["merged", "○ needs review", "● 1 running"]),
            (view(state="CLOSED", body=""), ["closed"]),
            ("ERR:no pull requests found", ["no pull requests found"]),
            ("{oops", ["{oops"]),
        ]
        for i, (answer, want) in enumerate(cases):
            self.gh.set(f"view-{self.n + i}.json", answer)
            bar = prbar(self.page, self.open_tab(f"acme/app#{self.n + i}"))
            for t in want:
                expect(bar.locator("summary")).to_contain_text(t)
        expect(bar.locator(".badge")).to_have_count(0)
        bar = prbar(self.page, self.open_tab(f"acme/app#{self.n + 2}"))  # the closed one
        expect(bar.locator("summary .badge")).to_have_count(2)  # state and size
        bar.locator("summary").click()
        expect(bar.locator(".doc")).to_have_text("No description.")

    def test_cwd_and_bad_name(self) -> None:
        name = f"gh{uuid.uuid4().hex[:6]}"
        repo = WS / name
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        self.addCleanup(subprocess.run, ["rm", "-rf", str(repo)], check=False)
        self.gh.set(f"view-{self.n}.json", view())
        tid = self.open_tab(f"acme/{name}#{self.n}")
        self.assertEqual(self.page.evaluate("id => terms[id].cwd", tid), str(repo))  # a cloned repo is the folder
        r = self.post("/agent", {"kind": "pr", "name": "no-owner#1"})  # no org set: the owner is needed
        self.assertEqual(r["toast"]["kind"], "err")
        self.assertIn("bad PR", r["toast"]["title"])
        self.assertEqual(self.page.evaluate("fetch('/prinfo?pr=' + encodeURIComponent('not a pr')).then(r => r.json())"), {})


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

    def test_wrong_account_org_and_short_name(self) -> None:
        self.page.click("#bar a[data-v=prs]")
        expect(self.page.locator("#view p.err")).to_contain_text("gh is logged in as someone, not me")
        expect(self.page.locator("#view .row[data-pr='acme/app#7']")).to_be_visible()
        qs = [x for c in self.gh.calls() for x in c if x.startswith("q=")]
        self.assertTrue(all(q.startswith("q=org:acme ") for q in qs), qs)
        before = set(self.page.evaluate("Object.keys(terms)"))
        self.page.evaluate("post('/agent', {kind: 'pr', name: 'app#7'}).then(handle)")
        self.page.wait_for_function("n => Object.keys(terms).some(i => !n.includes(i))", arg=list(before))
        tid = next(i for i in self.page.evaluate("Object.keys(terms)") if i not in before)
        self.addCleanup(lambda: self.post("/term/close", {"id": int(tid)}))
        expect(self.page.locator(f"#tabs a.tab[data-v='term:{tid}']")).to_contain_text("app #7")
        expect(prbar(self.page, tid).locator("summary b").first).to_have_text("Fix things")
