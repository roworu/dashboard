import json
import shutil
import subprocess
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from dash import core
from dash.ext import github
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
        self.assertIn("data-md-line=2", d["html"])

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
    """One PR and its parts."""

    def test_item(self) -> None:
        d = github.pr_item(pr(mergeable="CONFLICTING"))
        seen = d.pop("seen")
        self.assertEqual(seen, github.pr_state(pr(mergeable="CONFLICTING")))
        self.assertEqual(d, {
            "name": "acme/app#7", "title": "Fix ABC-1 <bug>", "url": "https://github.com/acme/app/pull/7", "st": "open",
            "repo": "app", "number": 7, "who": "ann", "head": "fix", "base": "main", "updated": "5 min ago",
            "review": "APPROVED", "checks": "SUCCESS", "conflict": True, "add": 10, "del": 2, "files": 3, "comments": 4,
            "last": {"url": "https://github.com/acme/app/pull/7#r1", "who": "cat", "when": "10 min ago", "text": "approved"},
        })

    def test_item_draft_and_merged(self) -> None:
        self.assertEqual(github.pr_item(pr(isDraft=True))["st"], "draft")
        d = github.pr_item(pr(state="MERGED", author=None, reviewDecision=None, commits={"nodes": []}))
        self.assertEqual((d["st"], d["who"], d["review"], d["checks"]), ("merged", "?", "", ""))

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
        c = github.pr_last_comment(p)
        self.assertEqual((c["who"], c["text"]), ("bob", "looks   good"))  # as written: spaces and new lines kept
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
        c = github.pr_last_comment(long)
        self.assertEqual((c["who"], c["text"]), ("?", "x" * 200))  # in full

    def test_last_comment_none(self) -> None:
        self.assertIsNone(github.pr_last_comment(pr(comments={"nodes": []}, reviews={"nodes": []})))

    def test_state(self) -> None:
        s = github.pr_state(pr(mergeable="CONFLICTING"))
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
            github.pr_state(p),
            {"c": "", "ca": "", "m": "", "mw": "", "k": "", "r": "", "x": False},
        )

    def test_buttons(self) -> None:
        self.assertEqual(github.buttons(), {"agent": True, "code": True})
        with (
            mock.patch.object(github, "agent", return_value=None),
            mock.patch.object(github, "enabled", return_value=False),
        ):
            self.assertEqual(github.buttons(), {"agent": False, "code": False})


class ListTest(unittest.TestCase):
    """The PR block."""

    def setUp(self) -> None:
        github._login = ""  # each test has its own gh user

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
        with mock.patch.object(github, "run", return_value=(1, "gh auth login <required>")):
            self.assertEqual(github.prs_data(), {"gh_error": "gh auth login <required>"})

    def test_data(self) -> None:
        fake = Runs(
            [
                ("api user", (0, "ann")),
                ("involves:ann", (0, search_json([pr()]))),
                ("author:ann", (0, search_json([]))),
                ("review-requested:ann", (0, search_json([]))),
            ]
        )
        with (
            mock.patch.object(github, "run", fake),
            mock.patch.object(github, "ORG", "acme"),
            mock.patch.object(github, "USER", "ann"),
        ):
            d = github.prs_data()
        self.assertEqual((d["user"], d["want"], d["agent"], d["code"]), ("ann", "", True, True))
        author, mine, review = d["groups"]
        self.assertEqual((mine["key"], mine["label"], [p["name"] for p in mine["prs"]], mine["hidden"]),
                         ("mine", "Involving me", ["acme/app#7"], []))
        self.assertEqual((author["key"], author["label"], author["prs"]), ("author", "Opened by me", []))
        self.assertEqual((review["key"], review["label"], review["prs"]), ("review", "Awaiting my review", []))
        self.assertIn(
            "q=org:acme is:pr is:open involves:ann sort:updated-desc", [a for c in fake.calls for a in c]
        )

    def test_data_wrong_user_and_error(self) -> None:
        fake = Runs(
            [
                ("api user", (0, "bob")),
                ("involves:bob", (1, "rate limited")),
                ("author:bob", (0, search_json([]))),
                ("review-requested:bob", (0, search_json([]))),
            ]
        )
        with (
            mock.patch.object(github, "run", fake),
            mock.patch.object(github, "ORG", ""),
            mock.patch.object(github, "USER", "ann"),
        ):
            d = github.prs_data()
        self.assertEqual((d["user"], d["want"]), ("bob", "ann"))
        self.assertEqual(d["groups"][1], {"key": "mine", "error": "rate limited"})
        self.assertIn("q=is:pr is:open involves:bob", " ".join(a for c in fake.calls for a in c))

    def test_data_hidden(self) -> None:
        other = pr(number=8, title="Other <x>")
        fake = Runs(
            [
                ("api user", (0, "ann")),
                ("involves:ann", (0, search_json([pr(), other]))),
                ("author:ann", (0, search_json([]))),
                ("review-requested:ann", (0, search_json([pr()]))),
            ]
        )
        with (
            mock.patch.object(github, "run", fake),
            mock.patch.object(github, "USER", ""),
            mock.patch.object(github, "setting", return_value=["acme/app#7"]),
        ):
            _, mine, review = github.prs_data()["groups"]
        self.assertEqual([p["name"] for p in mine["prs"]], ["acme/app#8"])
        self.assertEqual(mine["hidden"], [{"name": "acme/app#7", "title": "Fix ABC-1 <bug>"}])
        # "Awaiting my review" keeps the PR
        self.assertEqual(([p["name"] for p in review["prs"]], review["hidden"]), (["acme/app#7"], []))

    def test_hide_and_show(self) -> None:
        state = WS / "hide-state.json"
        self.addCleanup(state.unlink, missing_ok=True)
        core._data_cache["github.prs"] = (0, {})
        with mock.patch.object(core, "STATE_FILE", state):
            post = github.POST["/prhide"]
            self.assertEqual(post({"pr": "a/b#1", "hide": "1"}), {"reload": True})
            self.assertNotIn("github.prs", core._data_cache)
            post({"pr": "a/b#2", "hide": "1"})
            post({"pr": "a/b#1", "hide": "1"})  # twice: listed once, last
            self.assertEqual(core.setting(github.HIDDEN), ["a/b#2", "a/b#1"])
            post({"pr": "a/b#2"})
            self.assertEqual(core.setting(github.HIDDEN), ["a/b#1"])
            post({"pr": "a/b#9"})  # not hidden: nothing to do
            self.assertEqual(core.setting(github.HIDDEN), ["a/b#1"])

    def test_source(self) -> None:
        with mock.patch.object(github, "prs_data", return_value={"groups": []}):
            self.assertEqual(github.SOURCES["prs"].fn({}), {"groups": []})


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
        self.assertEqual([p["name"] for p in out["prs"]], ["acme/app#7"])
        self.assertEqual((out["agent"], out["code"]), (True, True))

    def test_name(self) -> None:
        with mock.patch.object(github, "run", return_value=(0, self.one(None))):
            self.assertEqual(
                github.pr_search("acme/app#9"),
                {"prs": [], "agent": True, "code": True},
            )

    def test_repo_missing(self) -> None:
        with mock.patch.object(
            github, "run", return_value=(0, json.dumps({"data": None}))
        ):
            self.assertEqual(
                github.pr_search("acme/app#9")["prs"], []
            )

    def test_not_found(self) -> None:
        with mock.patch.object(
            github, "run", return_value=(1, "GraphQL: Could not resolve (NOT_FOUND)")
        ):
            self.assertEqual(
                github.pr_search("acme/app#9")["prs"], []
            )

    def test_error(self) -> None:
        with mock.patch.object(github, "run", return_value=(1, "HTTP 500")):
            self.assertEqual(
                github.pr_search("acme/app#9"), {"error": "HTTP 500"}
            )

    def test_bad_json(self) -> None:
        with mock.patch.object(github, "run", return_value=(0, "nope")):
            self.assertIn("error", github.pr_search("acme/app#9"))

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
        self.assertEqual(out["prs"][0]["name"], "acme/app#7")


class TargetTest(unittest.TestCase):
    """PR agent tab target."""

    def setUp(self) -> None:
        self.dir = WS / "gh-repos"
        self.dir.mkdir()
        self.addCleanup(shutil.rmtree, self.dir)
        subprocess.run(["git", "init", "-q", str(self.dir / "app")], check=True)
        p = mock.patch.dict(core.PROJECTS, {"p": self.dir}, clear=True)  # a project of repos: the PR finds its clone by name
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
