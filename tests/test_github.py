import json
import shutil
import subprocess
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from dash import core
from dash.ext import github, repos
from tests import WS

NOW = datetime.now(timezone.utc)


def iso(minutes_ago: int) -> str:
    return (NOW - timedelta(minutes=minutes_ago)).isoformat()


def pr(**over) -> dict:
    p = {
        "number": 7,
        "title": "Fix ABC-1 <bug>",
        "url": "https://github.com/acme/app/pull/7",
        "state": "OPEN",
        "isDraft": False,
        "updatedAt": iso(5),
        "reviewDecision": "APPROVED",
        "mergeable": "MERGEABLE",
        "additions": 10,
        "deletions": 2,
        "changedFiles": 3,
        "headRefName": "fix",
        "baseRefName": "main",
        "totalCommentsCount": 4,
        "author": {"login": "ann"},
        "repository": {"name": "app", "nameWithOwner": "acme/app"},
        "commits": {
            "nodes": [
                {
                    "commit": {
                        "oid": "abc123",
                        "author": {"user": {"login": "ann"}},
                        "statusCheckRollup": {"state": "SUCCESS"},
                    }
                }
            ]
        },
        "comments": {
            "nodes": [
                {
                    "author": {"login": "bob"},
                    "bodyText": "looks   good",
                    "createdAt": iso(30),
                    "url": "https://github.com/acme/app/pull/7#c1",
                }
            ]
        },
        "reviews": {
            "nodes": [
                {
                    "author": {"login": "cat"},
                    "bodyText": "",
                    "submittedAt": iso(10),
                    "state": "APPROVED",
                    "url": "https://github.com/acme/app/pull/7#r1",
                }
            ]
        },
    }
    p.update(over)
    return p


def search_json(prs: list) -> str:
    return json.dumps({"data": {"search": {"nodes": prs}}})


class Runs:
    """Fake core.run: answers by the first matching argument."""

    def __init__(self, answers: list[tuple[str, tuple[int, str]]]) -> None:
        self.answers, self.calls = answers, []

    def __call__(self, cmd: list[str], cwd=None, timeout: int = 60) -> tuple[int, str]:
        self.calls.append(cmd)
        line = " ".join(cmd)
        return next((a for k, a in self.answers if k in line), (1, "unexpected"))


class PartsTest(unittest.TestCase):
    """PR names."""

    def test_full(self) -> None:
        self.assertEqual(github.pr_parts("acme/app#12"), ("acme", "app", "12"))

    def test_org_default(self) -> None:
        with mock.patch.object(github, "ORG", "acme"):
            self.assertEqual(github.pr_parts("app#3"), ("acme", "app", "3"))

    def test_no_owner(self) -> None:
        with mock.patch.object(github, "ORG", ""):
            self.assertIsNone(github.pr_parts("app#3"))

    def test_bad(self) -> None:
        self.assertIsNone(github.pr_parts("acme/app"))
        self.assertIsNone(github.pr_parts("acme/app#x"))
        self.assertIsNone(github.pr_parts("a/b/c#1"))


class ChecksTest(unittest.TestCase):
    """Check counts."""

    def test_empty(self) -> None:
        self.assertEqual(github.check_counts([]), {"pass": 0, "fail": 0, "pending": 0})

    def test_kinds(self) -> None:
        rollup = [
            {
                "workflowName": "ci",
                "name": "test",
                "conclusion": "SUCCESS",
                "startedAt": "2026-01-01T00:00:00Z",
            },
            {
                "workflowName": "ci",
                "name": "lint",
                "conclusion": "failure",
                "startedAt": "2026-01-01T00:00:00Z",
            },
            {
                "context": "deploy",
                "state": "PENDING",
                "createdAt": "2026-01-01T00:00:00Z",
            },
            {"context": "docs", "state": "SKIPPED"},
            {
                "workflowName": "ci",
                "name": "build",
                "conclusion": None,
                "status": "IN_PROGRESS",
            },
        ]
        self.assertEqual(
            github.check_counts(rollup), {"pass": 2, "fail": 1, "pending": 2}
        )

    def test_rerun_replaces(self) -> None:
        rollup = [
            {
                "workflowName": "ci",
                "name": "test",
                "conclusion": "SUCCESS",
                "startedAt": "2026-01-02T00:00:00Z",
            },
            {
                "workflowName": "ci",
                "name": "test",
                "conclusion": "FAILURE",
                "startedAt": "2026-01-01T00:00:00Z",
            },
        ]
        self.assertEqual(
            github.check_counts(rollup), {"pass": 1, "fail": 0, "pending": 0}
        )


class InfoTest(unittest.TestCase):
    """PR bar data."""

    def view(self, **over) -> str:
        d = {
            "title": "Do ABC-1",
            "url": "https://github.com/acme/app/pull/7",
            "state": "OPEN",
            "isDraft": False,
            "author": {"login": "ann"},
            "headRefName": "fix",
            "baseRefName": "main",
            "body": "## Why\n- [x] done",
            "reviewDecision": None,
            "additions": 1,
            "deletions": 2,
            "changedFiles": 3,
            "updatedAt": iso(1),
            "statusCheckRollup": [{"name": "t", "conclusion": "SUCCESS"}],
        }
        d.update(over)
        return json.dumps(d)

    def test_bad_name(self) -> None:
        self.assertEqual(github.pr_info("nope"), {})

    def test_ok(self) -> None:
        with mock.patch.object(github, "run", return_value=(0, self.view())) as r:
            d = github.pr_info("acme/app#7")
        self.assertEqual(r.call_args[0][0][:5], ["gh", "pr", "view", "7", "--repo"])
        self.assertEqual(r.call_args[0][0][5], "acme/app")
        self.assertEqual(d["state"], "OPEN")
        self.assertEqual(d["review"], "")
        self.assertEqual(d["author"], "ann")
        self.assertEqual((d["add"], d["del"], d["files"]), (1, 2, 3))
        self.assertEqual(d["checks"], {"pass": 1, "fail": 0, "pending": 0})
        self.assertIn("<h4>Why</h4>", d["html"])
        self.assertIn("data-line=2", d["html"])

    def test_draft_no_checks(self) -> None:
        with mock.patch.object(
            github,
            "run",
            return_value=(0, self.view(isDraft=True, statusCheckRollup=None)),
        ):
            d = github.pr_info("acme/app#7")
        self.assertEqual(d["state"], "DRAFT")
        self.assertEqual(d["checks"], {"pass": 0, "fail": 0, "pending": 0})

    def test_gh_error(self) -> None:
        with mock.patch.object(
            github, "run", return_value=(1, "x" * 400 + "not found")
        ):
            d = github.pr_info("acme/app#7")
        self.assertEqual(len(d["error"]), 300)
        self.assertTrue(d["error"].endswith("not found"))

    def test_bad_json(self) -> None:
        with mock.patch.object(github, "run", return_value=(0, "{oops")):
            self.assertEqual(github.pr_info("acme/app#7"), {"error": "{oops"})

    def test_route_cached(self) -> None:
        self.addCleanup(core._cache.pop, "pr:acme/app#7", None)
        with mock.patch.object(github, "pr_info", side_effect=[{"a": 1}, {"a": 2}]):
            self.assertEqual(github.GET["/prinfo"]({"pr": ["acme/app#7"]}), {"a": 1})
            self.assertEqual(github.GET["/prinfo"]({"pr": ["acme/app#7"]}), {"a": 1})
            self.assertEqual(
                github.GET["/prinfo"]({"pr": ["acme/app#7"], "fresh": ["1"]}), {"a": 2}
            )


class RowTest(unittest.TestCase):
    """One PR row and its parts."""

    def test_status_full(self) -> None:
        out = github.pr_status(pr(mergeable="CONFLICTING"))
        self.assertIn("✓ approved", out)
        self.assertIn("✓ checks", out)
        self.assertIn("⚠ conflict", out)
        self.assertIn("+10", out)
        self.assertIn("−2</b> · 3 files", out)
        self.assertIn("i-msg'></i>4", out)

    def test_status_variants(self) -> None:
        def commit(state: str | None) -> dict:
            return {
                "nodes": [
                    {
                        "commit": {
                            "statusCheckRollup": {"state": state} if state else None
                        }
                    }
                ]
            }

        self.assertIn(
            "✗ changes requested",
            github.pr_status(pr(reviewDecision="CHANGES_REQUESTED")),
        )
        self.assertIn(
            "○ needs review", github.pr_status(pr(reviewDecision="REVIEW_REQUIRED"))
        )
        self.assertIn("✗ checks", github.pr_status(pr(commits=commit("FAILURE"))))
        self.assertIn("✗ checks", github.pr_status(pr(commits=commit("ERROR"))))
        self.assertIn("● checks", github.pr_status(pr(commits=commit("PENDING"))))
        out = github.pr_status(
            pr(reviewDecision=None, commits=commit(None), totalCommentsCount=0)
        )
        self.assertNotIn("checks", out)
        self.assertNotIn("review'", out)
        self.assertNotIn("i-msg", out)
        self.assertNotIn("checks", github.pr_status(pr(commits={"nodes": []})))

    def test_last_comment_newest(self) -> None:
        out = github.pr_last_comment(pr())
        self.assertIn("<b>cat</b> · 10 min ago", out)
        self.assertIn("approved", out)  # empty review body: its state

    def test_last_comment_text(self) -> None:
        p = pr(
            reviews={
                "nodes": [
                    {
                        "author": None,
                        "bodyText": "",
                        "submittedAt": None,
                        "state": "PENDING",
                        "url": "u",
                    }
                ]
            }
        )
        out = github.pr_last_comment(p)
        self.assertIn("<b>bob</b>", out)
        self.assertIn("looks good", out)
        long = pr(
            comments={
                "nodes": [
                    {
                        "author": None,
                        "bodyText": "x" * 200,
                        "createdAt": iso(1),
                        "url": "u",
                    }
                ]
            },
            reviews={"nodes": []},
        )
        out = github.pr_last_comment(long)
        self.assertIn("<b>?</b>", out)
        self.assertIn("x" * 160 + "…", out)

    def test_last_comment_none(self) -> None:
        self.assertEqual(
            github.pr_last_comment(pr(comments={"nodes": []}, reviews={"nodes": []})),
            "",
        )

    def test_state(self) -> None:
        s = json.loads(github.pr_state(pr(mergeable="CONFLICTING")))
        self.assertEqual(
            s,
            {
                "c": "abc123",
                "ca": "ann",
                "m": pr()["reviews"]["nodes"][0]["submittedAt"],
                "mw": "cat",
                "k": "SUCCESS",
                "r": "APPROVED",
                "x": True,
            },
        )

    def test_state_empty(self) -> None:
        p = pr(
            commits={"nodes": []},
            comments={"nodes": []},
            reviews={"nodes": []},
            reviewDecision=None,
        )
        self.assertEqual(
            json.loads(github.pr_state(p)),
            {"c": "", "ca": "", "m": "", "mw": "", "k": "", "r": "", "x": False},
        )

    def test_row(self) -> None:
        out = github.pr_row(pr())
        self.assertIn("data-pr='acme/app#7'", out)
        self.assertIn("class='pst open'", out)
        self.assertIn("Fix ABC-1 &lt;bug&gt;", out)
        self.assertIn("app #7", out)
        self.assertIn("github.com/ann.png", out)
        self.assertIn("<code>fix</code> → <code>main</code>", out)
        self.assertIn("5 min ago", out)
        self.assertNotIn("pst-l", out)
        self.assertIn("action=/agent", out)
        self.assertIn("action=/code", out)

    def test_row_draft_and_merged(self) -> None:
        self.assertIn(
            "<span class='pst-l draft'>draft</span>", github.pr_row(pr(isDraft=True))
        )
        out = github.pr_row(pr(state="MERGED", author=None))
        self.assertIn("pst-l merged", out)
        self.assertIn("github.com/?.png", out)

    def test_buttons_off(self) -> None:
        with (
            mock.patch.object(github, "agent", return_value=None),
            mock.patch.object(github, "enabled", return_value=False),
        ):
            self.assertEqual(github.pr_buttons("acme/app#7"), "")


class ListTest(unittest.TestCase):
    """The PR block."""

    def test_query(self) -> None:
        with mock.patch.object(
            github, "run", return_value=(0, search_json([pr(), {}, None]))
        ) as r:
            out = github.pr_query("is:pr", 5)
        self.assertEqual(len(out), 1)
        self.assertIn("q=is:pr", r.call_args[0][0])
        self.assertIn("n=5", r.call_args[0][0])

    def test_query_error(self) -> None:
        with (
            mock.patch.object(github, "run", return_value=(1, "HTTP 401")),
            self.assertRaisesRegex(RuntimeError, "401"),
        ):
            github.pr_query("is:pr", 5)

    def test_not_logged_in(self) -> None:
        with mock.patch.object(
            github, "run", return_value=(1, "gh auth login <required>")
        ):
            self.assertEqual(
                github.prs_html(), "<p class=err>gh: gh auth login &lt;required&gt;</p>"
            )

    def test_html(self) -> None:
        fake = Runs(
            [
                ("api user", (0, "ann")),
                ("involves:ann", (0, search_json([pr()]))),
                ("review-requested:ann", (0, search_json([]))),
            ]
        )
        with (
            mock.patch.object(github, "run", fake),
            mock.patch.object(github, "ORG", "acme"),
            mock.patch.object(github, "USER", "ann"),
        ):
            out = github.prs_html()
        self.assertIn("Involving me (1)", out)
        self.assertIn("Awaiting my review (0)", out)
        self.assertIn("<tr><td class=meta>none</td></tr>", out)
        self.assertIn("data-me='ann'", out)
        self.assertNotIn("class=err", out)
        self.assertIn(
            "q=org:acme is:pr is:open involves:ann sort:updated-desc", fake.calls[1]
        )

    def test_html_wrong_user_and_error(self) -> None:
        fake = Runs(
            [
                ("api user", (0, "bob")),
                ("involves:bob", (1, "rate limited")),
                ("review-requested:bob", (0, search_json([]))),
            ]
        )
        with (
            mock.patch.object(github, "run", fake),
            mock.patch.object(github, "ORG", ""),
            mock.patch.object(github, "USER", "ann"),
        ):
            out = github.prs_html()
        self.assertIn("logged in as <b>bob</b>, not ann", out)
        self.assertIn("<p class=err>rate limited</p>", out)
        self.assertNotIn("Involving me", out)
        self.assertIn("q=is:pr is:open involves:bob", " ".join(fake.calls[1]))

    def test_html_hidden(self) -> None:
        other = pr(number=8, title="Other <x>")
        fake = Runs(
            [
                ("api user", (0, "ann")),
                ("involves:ann", (0, search_json([pr(), other]))),
                ("review-requested:ann", (0, search_json([pr()]))),
            ]
        )
        with (
            mock.patch.object(github, "run", fake),
            mock.patch.object(github, "USER", ""),
            mock.patch.object(github, "setting", return_value=["acme/app#7"]),
        ):
            out = github.prs_html()
        mine, review = out.split("data-g=pr-review")
        self.assertIn("Involving me (1)", mine)
        self.assertIn("data-pr='acme/app#8'", mine)
        self.assertNotIn("data-pr='acme/app#7'", mine)
        self.assertIn("<summary class=btn>Show hidden (1)</summary>", mine)
        self.assertIn("<div class=prhr data-hid='acme/app#7'><b>acme/app#7</b>", mine)
        self.assertIn("<span class=meta>Fix ABC-1 &lt;bug&gt;</span>", mine)
        self.assertIn("<form action=/prhide class=act><input type=hidden name=pr value='acme/app#7'><button>Show</button>", mine)
        self.assertEqual(mine.count("title='hide from this list'"), 1)
        # "Awaiting my review" keeps the PR and has no Hide button
        self.assertIn("Awaiting my review (1)", review)
        self.assertIn("data-pr='acme/app#7'", review)
        self.assertNotIn("prhid", review)
        self.assertNotIn("/prhide", review)

    def test_hidden_html_empty(self) -> None:
        self.assertEqual(github.pr_hidden_html([]), "")

    def test_row_hide(self) -> None:
        self.assertNotIn("/prhide", github.pr_row(pr()))
        out = github.pr_row(pr(), True)
        self.assertIn(
            "<form action=/prhide class=act><input type=hidden name=pr value='acme/app#7'>"
            "<input type=hidden name=hide value=1><button title='hide from this list'>",
            out,
        )

    def test_hide_and_show(self) -> None:
        state = WS / "hide-state.json"
        self.addCleanup(state.unlink, missing_ok=True)
        core._data_cache["github.prs{}"] = (0, {})
        with mock.patch.object(core, "STATE_FILE", state):
            post = github.POST["/prhide"]
            self.assertEqual(post({"pr": "a/b#1", "hide": "1"}), {"reload": True})
            self.assertNotIn("github.prs{}", core._data_cache)
            post({"pr": "a/b#2", "hide": "1"})
            post({"pr": "a/b#1", "hide": "1"})  # twice: listed once, last
            self.assertEqual(core.setting(github.HIDDEN), ["a/b#2", "a/b#1"])
            post({"pr": "a/b#2"})
            self.assertEqual(core.setting(github.HIDDEN), ["a/b#1"])
            post({"pr": "a/b#9"})  # not hidden: nothing to do
            self.assertEqual(core.setting(github.HIDDEN), ["a/b#1"])

    def test_source(self) -> None:
        with mock.patch.object(github, "prs_html", return_value="X"):
            self.assertEqual(github.SOURCES["prs"].fn({}), {"html": "X"})


class SearchTest(unittest.TestCase):
    """The PR search box."""

    def one(self, p: dict | None) -> str:
        return json.dumps({"data": {"repository": {"pullRequest": p}}})

    def test_url(self) -> None:
        with mock.patch.object(github, "run", return_value=(0, self.one(pr()))) as r:
            out = github.GET["/prsearch"](
                {"q": [" https://github.com/acme/app/pull/7/files "]}
            )
        args = r.call_args[0][0]
        self.assertIn("o=acme", args)
        self.assertIn("r=app", args)
        self.assertIn("n=7", args)
        self.assertIn("data-pr='acme/app#7'", out["html"])

    def test_name(self) -> None:
        with mock.patch.object(github, "run", return_value=(0, self.one(None))):
            self.assertEqual(
                github.pr_search("acme/app#9"),
                {"html": "<p class=meta>No PR found.</p>"},
            )

    def test_repo_missing(self) -> None:
        with mock.patch.object(
            github, "run", return_value=(0, json.dumps({"data": None}))
        ):
            self.assertEqual(
                github.pr_search("acme/app#9")["html"], "<p class=meta>No PR found.</p>"
            )

    def test_not_found(self) -> None:
        with mock.patch.object(
            github, "run", return_value=(1, "GraphQL: Could not resolve (NOT_FOUND)")
        ):
            self.assertEqual(
                github.pr_search("acme/app#9")["html"], "<p class=meta>No PR found.</p>"
            )

    def test_error(self) -> None:
        with mock.patch.object(github, "run", return_value=(1, "HTTP 500")):
            self.assertEqual(
                github.pr_search("acme/app#9"), {"html": "<p class=err>HTTP 500</p>"}
            )

    def test_bad_json(self) -> None:
        with mock.patch.object(github, "run", return_value=(0, "nope")):
            self.assertIn("class=err", github.pr_search("acme/app#9")["html"])

    def test_words(self) -> None:
        with (
            mock.patch.object(
                github, "run", return_value=(0, search_json([pr()]))
            ) as r,
            mock.patch.object(github, "ORG", "acme"),
        ):
            out = github.pr_search("fix login")
        self.assertIn("q=org:acme is:pr fix login sort:updated-desc", r.call_args[0][0])
        self.assertIn("n=10", r.call_args[0][0])
        self.assertTrue(out["html"].startswith("<table class=prs>"))


class TargetTest(unittest.TestCase):
    """PR agent tab target."""

    def setUp(self) -> None:
        self.dir = WS / "gh-repos"
        self.dir.mkdir()
        self.addCleanup(shutil.rmtree, self.dir)
        subprocess.run(["git", "init", "-q", str(self.dir / "app")], check=True)
        p = mock.patch.object(repos, "REPOS", self.dir)
        p.start()
        self.addCleanup(p.stop)

    def test_cloned_org(self) -> None:
        with mock.patch.object(github, "ORG", "acme"):
            t = core.target("pr", "app#7")
        self.assertEqual(t.cwd, self.dir / "app")
        self.assertEqual(t.title, "app#7")
        self.assertEqual(t.name, "pr-app-7")
        self.assertIn("gh pr view 7 --repo acme/app --comments", t.prompt)

    def test_other_owner_not_cloned(self) -> None:
        with mock.patch.object(github, "ORG", "acme"):
            t = github.pr_target("other/lib#3")
        self.assertIsNone(t.cwd)
        self.assertEqual(t.title, "other/lib#3")
        self.assertEqual(t.name, "pr-other/lib-3")

    def test_bad(self) -> None:
        with self.assertRaisesRegex(ValueError, "bad PR"):
            github.pr_target("nope")
