import time

from dash import notes
from tests.test_work import D, T, Base


class Notes(Base):
    """The task and page actions, on a fresh project (test_work.Base)."""

    def test_task_new_list_status(self) -> None:
        self.assertEqual(notes.task_list(), "no tasks")
        out = notes.task_new("Do it", status="doing", tags="a , b", body="Why.\n\n- [ ] one\n")
        rel = f"{T}/open/{time.strftime('%Y-%m-%d')}_do-it.md"
        self.assertEqual(out, f"#1 {rel}")
        text = (self.root / rel).read_text()
        self.assertIn("id: 1\ntags: [a, b]\nstatus: doing\n", text)
        self.assertTrue(text.endswith("# Do it\n\nWhy.\n\n- [ ] one\n"))
        self.assertIn("#1    doing   0/1   ", notes.task_list())
        self.assertEqual(notes.task_new("Two"), f"#2 {T}/open/{time.strftime('%Y-%m-%d')}_two.md")
        self.assertTrue((self.root / f"{T}/open/{time.strftime('%Y-%m-%d')}_two.md").read_text().endswith("- [ ] \n"))
        self.assertEqual(notes.task_status("#1", "done"), rel.replace("/open/", "/done/"))
        self.assertNotIn("Do it", notes.task_list())
        self.assertIn("Do it", notes.task_list(all=True))
        self.assertEqual(notes.task_status(f"{T}/open/{time.strftime('%Y-%m-%d')}_two.md", "backlog")[-7:], "_two.md")

    def test_task_errors(self) -> None:
        with self.assertRaisesRegex(notes.Fail, "no task #9"):
            notes.task_status("9", "done")
        with self.assertRaisesRegex(notes.Fail, "unknown repo: x"):
            notes.task_new("T", repo="x")
        notes.task_new("T")
        with self.assertRaisesRegex(notes.Fail, "already exists"):
            notes.task_new("T")
        for p in (self.root / T / "open").glob("*.md"):
            p.write_text(p.read_text().replace("id: 1", "id: 3"))
        self.write(f"{T}/open/2026-01-01_b.md", "---\nid: 3\n---\n# B\n- [ ] x\n")
        with self.assertRaisesRegex(notes.Fail, "#3 is on 2 tasks"):
            notes.task_status("#3", "done")

    def test_note_new_and_list(self) -> None:
        self.assertEqual(notes.note_list(), "no pages")
        self.assertEqual(notes.note_new("How it works", tags="x", body="Says how.\n\n## Part\n"), f"{D}/how-it-works.md")
        notes.note_new("Other")
        page = (self.root / D / "how-it-works.md").read_text()
        self.assertIn("tags: [x]\n", page)
        self.assertIn("# How it works\n\nSays how.\n\n## Part\n", page)
        self.assertTrue((self.root / D / "home.md").read_text().endswith(
            "Index of all pages.\n\n- [[how-it-works]]: Says how.\n- [[other]]: One line: what this page is about.\n"))
        self.assertIn(f"{D}/how-it-works.md  Says how.", notes.note_list())
        self.assertEqual(notes.note_list(repo="r"), "no pages")

    def test_search(self) -> None:
        notes.task_new("Fix it", body="- [ ] check the login Token flow\n")
        notes.note_new("Login", body="How login works.\n\nToken lives in a cookie.\n")
        out = notes.search("token LOGIN")
        self.assertTrue(out.startswith(f"page {D}/login.md  Login\n    How login works.\n    Token lives in a cookie."), out)  # title hit ranks first
        self.assertIn("task #1 todo", out)
        self.assertNotIn("page", notes.search("token", kind="task"))
        self.assertEqual(notes.search("token cookie", kind="task"), "nothing found")
        self.assertEqual(notes.search("token", repo="r"), "nothing found")
        with self.assertRaisesRegex(notes.Fail, "empty query"):
            notes.search(" ")

    def test_check_home_link_any_spelling(self) -> None:
        """A home link in other words ([[Release Process]]) counts: fix adds no second one."""
        meta = "---\ntags: []\ncreated: 2020-01-01 00:00\nedited: 2020-01-01 00:00\n---\n"
        self.write(f"{D}/home.md", meta + "# Home\n\nIndex.\n\n- [[Release Process]]: how we ship\n")
        self.write(f"{D}/release-process.md", meta + "# Release process\n\nHow we ship.\n")
        self.assertNotIn("not linked from home", notes.check())

    def test_check(self) -> None:
        self.write(f"{T}/open/old.md", "# Old\n\n- [ ] x\n")
        self.write(f"{T}/open/2026-01-01_t.md", "---\nid: 4\nstatus: weird\n---\n# T\n\nno steps\n")
        self.write(f"{D}/page.md", "---\ntags: []\ncreated: 2020-01-01 00:00\nedited: 2020-01-01 00:00\n---\n# Page\n\nAbout [[nope]].\n")
        self.write(f"{D}/Source.md", "# Source\n")
        out = notes.check()
        for line in (f"{T}/open/old.md: name is not YYYY-MM-DD_topic-words.md", f"{T}/open/old.md: no frontmatter",
                     f"{T}/open/old.md: no id: (task number)", f"{T}/open/2026-01-01_t.md: bad status: weird",
                     f"{T}/open/2026-01-01_t.md: no - [ ] steps", f"{D}/page.md: broken link: [[nope]]",
                     f"{D}/page.md: not linked from home", f"{D}/Source.md: no frontmatter"):
            self.assertIn(line, out)
        fixed = notes.check(fix=True)
        self.assertIn(f"{T}/open/old.md: no id: (task number) (fixed)", fixed)
        self.assertIn("id: 5", (self.root / T / "open/old.md").read_text())  # after the highest number
        self.assertIn("- [[page]]: About [[nope]].", (self.root / D / "home.md").read_text())
        left = notes.check()
        self.assertNotIn("(fixed)", left)
        self.assertNotIn("bad status", left)
        self.assertIn("broken link", left)

    def test_check_ok(self) -> None:
        notes.task_new("T", body="- [ ] x")
        notes.note_new("P", body="About.")
        self.assertEqual(notes.check(), "ok")

    def test_project_rel(self) -> None:
        p = self.write(f"{T}/open/a.md", "x")
        self.assertEqual(notes.project_rel(str(p)), f"{T}/open/a.md")
        self.assertEqual(notes.project_rel("no/such.md"), "no/such.md")
        self.assertEqual(notes.project_rel("/etc/hostname"), "/etc/hostname")
