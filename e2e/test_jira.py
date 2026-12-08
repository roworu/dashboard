import base64
import json
import re
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar

from e2e import expect, write
from e2e.own import Dash, OwnPageTest

AUTH = "Basic " + base64.b64encode(b"me@x.io:tok").decode()


def issue(
    key: str,
    summary: str,
    status: str = "In Progress",
    cat: str = "indeterminate",
    who: str | None = "Ann",
) -> dict:
    """One issue as Jira's search returns it."""
    return {
        "key": key,
        "fields": {
            "summary": summary,
            "updated": "2026-12-01T10:00:00.000+0000",
            "status": {"name": status, "statusCategory": {"key": cat}},
            "assignee": {"displayName": who} if who else None,
        },
    }


class FakeJira(BaseHTTPRequestHandler):
    """Jira Cloud search: assigned issues, or the ones a `key in (...)` query names; 500 when FAIL is set."""

    MINE: ClassVar[list] = []
    FAIL = False
    SEEN: ClassVar[list] = []

    def do_GET(self) -> None:
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        jql = q.get("jql", [""])[0]
        FakeJira.SEEN.append((self.headers.get("Authorization"), jql))
        if FakeJira.FAIL or self.headers.get("Authorization") != AUTH:
            self.send_response(500)
            self.end_headers()
            return
        keys = re.findall(r"[A-Z]+-\d+", jql)
        issues = (
            [issue(k, f"Noted {k}", "Done", "done", None) for k in keys]
            if "key in" in jql
            else FakeJira.MINE
        )
        body = json.dumps({"issues": issues}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a) -> None:
        pass


class JiraTest(OwnPageTest):
    """Jira panel with a site set: keys from notes and tasks, titles once logged in, errors, keys as links."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.jira = ThreadingHTTPServer(("127.0.0.1", 0), FakeJira)
        threading.Thread(target=cls.jira.serve_forever, daemon=True).start()
        site = f"http://127.0.0.1:{cls.jira.server_port}"
        cls.site = site

        def files(d: Dash) -> None:
            write(
                d.ws / ".dashboard" / "tasks" / "open" / "2026-12-01_t.md",
                "# Task\n\n- [ ] fix PROJ-12 and PROJ-3\n",
            )
            write(
                d.ws / ".dashboard" / "docs" / "page-a.md",
                "---\ntags: [a]\n---\n# Page A\n\nAbout PROJ-3; not OTHER-1 or xPROJ-4.\n\nsecret: token = abcdefghijkl PROJ-99\n",
            )

        cls.dash = Dash(
            "jira", f'[jira]\nsite = "{site}/"\nproject = "PROJ"\n', setup=files
        )
        cls.env = cls.dash.ws / ".secrets" / "jira.env"

    @classmethod
    def tearDownClass(cls) -> None:
        super().tearDownClass()
        cls.jira.shutdown()

    def setUp(self) -> None:
        FakeJira.MINE, FakeJira.FAIL = [], False
        self.env.unlink(missing_ok=True)
        super().setUp()

    def panel(self):
        return self.page.locator(".grid-stack-item[gs-id=jira-jira]")

    def refresh(self) -> None:
        self.page.click("#refbtn")
        expect(self.page.locator("#refbtn")).not_to_have_class(
            re.compile(r"\bloading\b")
        )

    def login(self) -> None:
        write(self.env, "JIRA_EMAIL=me@x.io\nJIRA_API_TOKEN='tok'\n# comment\n")

    def test_keys_without_login(self) -> None:
        self.refresh()
        p = self.panel()
        expect(p.locator("a.pill")).to_have_text(
            ["PROJ-3", "PROJ-12"]
        )  # sorted by number; secret lines skipped
        expect(p.locator("a.pill").first).to_have_attribute(
            "href", f"{self.site}/browse/PROJ-3"
        )
        expect(p).to_contain_text("JIRA_API_TOKEN")

    def test_titles_when_logged_in(self) -> None:
        self.login()
        FakeJira.MINE = [
            issue("PROJ-1", "Mine <b>one</b>"),
            issue("PROJ-2", "Unassigned", "To Do", "new", None),
        ]
        self.refresh()
        p = self.panel()
        expect(p.locator("h4").first).to_have_text("Assigned to me, not done (2)")
        expect(p.locator("h4").nth(1)).to_have_text(
            "Mentioned in open notes and tasks (2)"
        )
        expect(p.locator("table").first).to_contain_text("Mine <b>one</b>")
        expect(p.locator("table").first.locator(".badge.s-new")).to_have_text("To Do")
        expect(p.locator("table").first).to_contain_text("—")  # no assignee
        expect(p.locator("table").nth(1)).to_contain_text("Noted PROJ-12")
        expect(p.locator("table").nth(1).locator(".badge.s-done").first).to_have_text(
            "Done"
        )
        self.assertEqual(FakeJira.SEEN[-1][0], AUTH)

    def test_none_assigned(self) -> None:
        self.login()
        self.refresh()
        expect(self.panel().locator("h4").first).to_have_text(
            "Assigned to me, not done (0)"
        )
        expect(self.panel().locator("table").first).to_have_text("none")

    def test_error(self) -> None:
        self.login()
        FakeJira.FAIL = True
        self.refresh()
        expect(self.panel().locator("p.err")).to_contain_text("Jira: HTTP Error 500")

    def test_keys_become_links(self) -> None:
        self.page.click(".tab.fixed[data-id=kb]")
        self.page.locator("#nlist .kr", has_text="Page A").click()
        read = self.page.locator("#nread")
        expect(read.locator(f"a[href='{self.site}/browse/PROJ-3']")).to_have_text(
            "PROJ-3"
        )
        expect(read.locator("a", has_text="OTHER-1")).to_have_count(
            0
        )  # another project
        expect(read.locator("a", has_text="PROJ-4")).to_have_count(0)  # inside a word
