import base64
import io
import json
import os
import shutil
import unittest
import urllib.parse
from unittest import mock

from dash import core
from dash.ext import jira
from tests import WS

SITE = "https://acme.atlassian.net"


def issue(
    key: str,
    summary: str = "Fix it",
    status: str = "In Progress",
    cat: str = "indeterminate",
    who: str | None = "Ann Lee",
) -> dict:
    return {
        "key": key,
        "fields": {
            "summary": summary,
            "status": {"name": status, "statusCategory": {"key": cat}},
            "assignee": {"displayName": who} if who else None,
            "updated": "2026-12-01T10:00:00.000+0000",
        },
    }


class LinkifyTest(unittest.TestCase):
    """Issue keys in text become Jira links."""

    def test_no_site(self) -> None:
        with mock.patch.object(jira, "JIRA", ""):
            self.assertEqual(jira.linkify("see ABC-12"), "see ABC-12")

    def test_links_keys(self) -> None:
        with (
            mock.patch.object(jira, "JIRA", SITE),
            mock.patch.object(jira, "KEY", "ABC"),
        ):
            out = jira.linkify("see ABC-12 and XYZ-3")
        self.assertIn(f'<a href="{SITE}/browse/ABC-12" target=_blank>ABC-12</a>', out)
        self.assertNotIn("XYZ-3<", out)

    def test_skips_inside_paths(self) -> None:
        with (
            mock.patch.object(jira, "JIRA", SITE),
            mock.patch.object(jira, "KEY", "ABC"),
        ):
            self.assertEqual(jira.linkify("/browse/ABC-12"), "/browse/ABC-12")
            self.assertEqual(jira.linkify("xABC-12"), "xABC-12")

    def test_any_project_pattern(self) -> None:
        with (
            mock.patch.object(jira, "JIRA", SITE),
            mock.patch.object(jira, "KEY", "[A-Z][A-Z0-9]+"),
        ):
            self.assertIn("browse/QA2-7", jira.linkify("QA2-7"))

    @unittest.expectedFailure
    def test_default_config_key(self) -> None:
        # BUG: defaults.toml sets project = "", so KEY is "" (not the any-project pattern) and "-12" alone is linked.
        with mock.patch.object(jira, "JIRA", SITE):
            self.assertEqual(jira.linkify("range 1 -12"), "range 1 -12")


class AuthTest(unittest.TestCase):
    """Basic auth from the env or the env file."""

    def setUp(self) -> None:
        self.dir = WS / "jira-auth"
        self.dir.mkdir()
        self.addCleanup(shutil.rmtree, self.dir)
        self.file = self.dir / "jira.env"
        p = mock.patch.object(jira, "JIRA_CONF", self.file)
        p.start()
        self.addCleanup(p.stop)
        env = {k: v for k, v in os.environ.items() if not k.startswith("JIRA_")}
        e = mock.patch.dict(os.environ, env, clear=True)
        e.start()
        self.addCleanup(e.stop)

    def test_none(self) -> None:
        self.assertIsNone(jira.jira_auth())

    def test_env(self) -> None:
        os.environ.update(JIRA_EMAIL="a@b.c", JIRA_API_TOKEN="tok")
        self.assertEqual(base64.b64decode(jira.jira_auth()).decode(), "a@b.c:tok")

    def test_file_quotes(self) -> None:
        self.file.write_text("JIRA_EMAIL = 'a@b.c'\nJIRA_API_TOKEN=\"tok\"\n\njunk\n")
        self.assertEqual(base64.b64decode(jira.jira_auth()).decode(), "a@b.c:tok")

    def test_env_wins(self) -> None:
        os.environ["JIRA_EMAIL"] = "env@b.c"
        self.file.write_text("JIRA_EMAIL=file@b.c\nJIRA_API_TOKEN=tok\n")
        self.assertEqual(base64.b64decode(jira.jira_auth()).decode(), "env@b.c:tok")

    def test_half(self) -> None:
        self.file.write_text("JIRA_EMAIL=a@b.c\n")
        self.assertIsNone(jira.jira_auth())


class SearchTest(unittest.TestCase):
    """REST search request."""

    def test_request(self) -> None:
        body = io.BytesIO(json.dumps({"issues": [issue("ABC-1")]}).encode())
        with (
            mock.patch.object(jira, "JIRA", SITE),
            mock.patch.object(jira.urllib.request, "urlopen", return_value=body) as op,
        ):
            out = jira.jira_search("AUTH", "key = ABC-1")
        self.assertEqual(out[0]["key"], "ABC-1")
        req = op.call_args[0][0]
        self.assertEqual(op.call_args[1]["timeout"], 20)
        self.assertTrue(req.full_url.startswith(f"{SITE}/rest/api/3/search/jql?"))
        q = urllib.parse.parse_qs(req.full_url.split("?", 1)[1])
        self.assertEqual(q["jql"], ["key = ABC-1"])
        self.assertEqual(req.get_header("Authorization"), "Basic AUTH")


class TableTest(unittest.TestCase):
    """Issue table."""

    def test_empty(self) -> None:
        self.assertEqual(jira.jira_table([]), "<table><tr><td>none</td></tr></table>")

    def test_rows(self) -> None:
        with mock.patch.object(jira, "JIRA", SITE):
            out = jira.jira_table(
                [
                    issue("ABC-1", "a <b>"),
                    issue("ABC-2", who=None, cat="done", status="Done"),
                ]
            )
        self.assertIn(f"href='{SITE}/browse/ABC-1'", out)
        self.assertIn("a &lt;b&gt;", out)
        self.assertIn("s-indeterminate", out)
        self.assertIn("Ann Lee<br>2026-12-01", out)
        self.assertIn("—<br>", out)
        self.assertIn("s-done'>Done", out)


class HtmlTest(unittest.TestCase):
    """The Jira block."""

    def setUp(self) -> None:
        self.dir = WS / "jira-html"
        (self.dir / "open").mkdir(parents=True)
        self.addCleanup(shutil.rmtree, self.dir)
        (self.dir / "open" / "a.md").write_text(
            "Work on ABC-10, ABC-2 and ABC-10 again.\ntoken: supersecretvalue ABC-99\n"
        )
        (self.dir / "open" / "b.txt").write_text("ABC-50")
        for name, val in (
            ("JIRA", SITE),
            ("KEY", "ABC"),
            ("SCAN_DIRS", ["jira-html/open"]),
        ):
            p = mock.patch.object(jira, name, val)
            p.start()
            self.addCleanup(p.stop)

    def test_no_site(self) -> None:
        with mock.patch.object(jira, "JIRA", ""):
            self.assertIn("Set <code>site</code>", jira.jira_html())

    def test_no_auth_pills(self) -> None:
        with mock.patch.object(jira, "jira_auth", return_value=None):
            out = jira.jira_html()
        self.assertLess(out.index(">ABC-2<"), out.index(">ABC-10<"))  # numeric order
        self.assertEqual(out.count(">ABC-10<"), 1)
        self.assertNotIn("ABC-99", out)  # secret line dropped
        self.assertNotIn("ABC-50", out)  # only .md files
        self.assertIn("JIRA_API_TOKEN", out)

    def test_with_auth(self) -> None:
        calls = []

        def search(auth: str, jql: str) -> list[dict]:
            calls.append(jql)
            return (
                [issue("ABC-7")]
                if "currentUser" in jql
                else [issue("ABC-2"), issue("ABC-10")]
            )

        with (
            mock.patch.object(jira, "jira_auth", return_value="X"),
            mock.patch.object(jira, "jira_search", search),
        ):
            out = jira.jira_html()
        self.assertIn("Assigned to me, not done (1)", out)
        self.assertIn("Mentioned in open notes and tasks (2)", out)
        self.assertIn("key in (ABC-2,ABC-10)", calls[1])

    def test_with_auth_no_keys(self) -> None:
        shutil.rmtree(self.dir / "open")
        with (
            mock.patch.object(jira, "jira_auth", return_value="X"),
            mock.patch.object(jira, "jira_search", return_value=[]) as s,
        ):
            out = jira.jira_html()
        self.assertEqual(s.call_count, 1)
        self.assertIn("Mentioned in open notes and tasks (0)", out)

    def test_error(self) -> None:
        with (
            mock.patch.object(jira, "jira_auth", return_value="X"),
            mock.patch.object(jira, "jira_search", side_effect=OSError("down <now>")),
        ):
            self.assertEqual(
                jira.jira_html(), "<p class=err>Jira: down &lt;now&gt;</p>"
            )

    def test_source_cached(self) -> None:
        self.addCleanup(core._cache.pop, "jira", None)
        with mock.patch.object(jira, "jira_html", side_effect=["one", "two", "three"]):
            self.assertEqual(jira.SOURCES["jira"].fn({"fresh": False})["html"], "one")
            self.assertEqual(jira.SOURCES["jira"].fn({"fresh": False})["html"], "one")
            self.assertEqual(jira.SOURCES["jira"].fn({"fresh": True})["html"], "two")
