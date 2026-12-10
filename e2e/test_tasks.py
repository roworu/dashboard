import re
import shutil
import subprocess
import time
import unittest
import uuid
from pathlib import Path

from playwright.sync_api import TimeoutError as PwTimeout

from e2e import WS, PageTest, expect, tmux, write

OPEN = WS / ".dashboard" / "tasks" / "open"
DONE = WS / ".dashboard" / "tasks" / "done"


def until(cond, timeout: float = 5.0):
    """Poll cond() until it is truthy (files on disk change after the page's POST); return its value."""
    end = time.time() + timeout
    while time.time() < end:
        if v := cond():
            return v
        time.sleep(0.05)
    raise AssertionError("condition not met in time")


def agent_screen(tid: int) -> str:
    """The tmux screen of an agent tab once the fake agent printed its command line."""
    return until(
        lambda: (
            (s := tmux("capture-pane", "-p", "-t", f"tab-{tid}").stdout)
            and "fake-agent" in s
            and s
        ),
        15,
    )


class TaskTest(PageTest):
    """Base: unique task files, removed after each test; the Tasks view."""

    def task(
        self, body: str, status: str = "", folder: Path = OPEN, front: bool = True
    ) -> tuple[Path, str]:
        """Write a task file; return its path and its unique title."""
        title = f"Task {uuid.uuid4().hex[:8]}"
        head = f"---\ntags: [e2e]\n{f'status: {status}' + chr(10) if status else ''}created: 2026-12-01 10:00\nedited: 2026-12-01 10:00\n---\n"
        p = write(
            folder / f"2026-12-01_{title.lower().replace(' ', '-')}.md",
            (head if front else "") + f"# {title}\n\n{body}",
        )
        for f in (p, DONE / p.name, OPEN / p.name):
            self.addCleanup(f.unlink, missing_ok=True)
        return p, title

    def card(self, title: str):
        """The board card with this title."""
        return self.page.locator("#view .kanban details.card", has_text=title)

    def column(self, state: str):
        """A board column."""
        return self.page.locator(f"#view .kanban .col.{state}")

    def load(self) -> None:
        """Show the Tasks view with the files written in the test."""
        self.page.click("#bar a[data-v=tasks]")
        self.page.evaluate("draw(true)")
        expect(self.page.locator("#view .kanban .col")).to_have_count(4)

    def open_card(self, title: str):
        """Unfold a card; return it."""
        c = self.card(title)
        if c.get_attribute("open") is None:
            c.locator("summary").click()
        expect(c).to_have_attribute("open", "")
        return c

    def once(self, route: str, act) -> None:
        """Run act until the page posts to route: a redraw (file watcher) can replace the element it acts on first."""
        for _ in range(3):
            try:
                with self.page.expect_response(route, timeout=3000):
                    act()
                return
            except PwTimeout:
                continue
        self.fail(f"no POST to {route}")

    def status(self, title: str, state: str) -> None:
        """Pick a status in a card's select (one change event: a redraw must not repeat it)."""
        self.once("**/item/status", lambda: self.open_card(title).locator("select[data-path]").evaluate(
            "(e, v) => { e.value = v; e.dispatchEvent(new Event('change', {bubbles: true})); }", state))

    def tick(self, title: str, n: int) -> None:
        """Click the nth checkbox of a card once."""
        self.once("**/item/check", lambda: self.open_card(title).locator("input[type=checkbox]").nth(n).evaluate("e => e.click()"))

    def new(self, kind: str, title: str) -> None:
        """New task or page from the view's button, with this title in the prompt."""
        self.page.once("dialog", lambda d: d.accept(title))
        self.page.click(f"#view [data-new={kind}]")

    def err(self, text: str) -> None:
        expect(self.page.locator("#msg.err")).to_contain_text(text)


class BoardTest(TaskTest):
    """Cards land in the column of their status line; the status select moves them."""

    def test_columns(self) -> None:
        _, back = self.task("- [ ] a\n", "backlog")
        _, todo = self.task("- [x] a\n- [ ] b\n")
        _, doing = self.task("text\n", "doing")
        _, done = self.task("text\n", folder=DONE)
        p = write(
            OPEN / f"2026-12-01_no-heading-{uuid.uuid4().hex[:6]}.md",
            "---\nstatus: doing\nnot a pair\njust text\n",
        )
        self.addCleanup(p.unlink, missing_ok=True)
        self.load()
        expect(self.column("backlog").locator(".card", has_text=back)).to_be_visible()
        expect(self.column("todo").locator(".card", has_text=todo)).to_contain_text(
            "1/2"
        )
        expect(self.column("todo").locator(".card", has_text=todo)).to_contain_text(
            "next: b"
        )
        expect(self.column("doing").locator(".card", has_text=doing)).to_be_visible()
        expect(self.column("done").locator(".card", has_text=done)).to_be_visible()
        expect(
            self.card(p.stem.removeprefix("2026-12-01_").replace("-", " "))
        ).to_be_visible()  # title from the file name

    def test_status_moves_file(self) -> None:
        """Done moves the file to done/ and fixes links to it; back to backlog moves it back."""
        p, title = self.task("- [ ] a\n")
        rel = p.relative_to(WS).as_posix()
        q, _ = self.task(f"see [it]({rel})\n")
        self.load()
        self.status(title, "doing")
        expect(self.column("doing").locator(".card", has_text=title)).to_be_visible()
        self.assertIn("status: doing", p.read_text())
        self.status(title, "done")
        expect(self.column("done").locator(".card", has_text=title)).to_be_visible()
        until(lambda: (DONE / p.name).exists())
        self.assertFalse(p.exists())
        self.assertNotIn("status:", (DONE / p.name).read_text())
        until(lambda: rel.replace("/open/", "/done/") in q.read_text())
        self.status(title, "backlog")
        expect(self.column("backlog").locator(".card", has_text=title)).to_be_visible()
        until(lambda: p.exists())
        self.assertIn("status: backlog", p.read_text())

    def test_status_errors(self) -> None:
        """A file gone or a done name taken: the move says so."""
        p, title = self.task("- [ ] a\n")
        write(DONE / p.name, "# An older task with the same file name\n")
        q, _ = self.task("- [ ] a\n", front=False)
        self.load()
        self.status(title, "done")
        self.err("already exists")
        self.assertTrue(p.exists())
        rel = "ws/" + q.relative_to(WS).as_posix()
        q.unlink()
        self.assertEqual(self.post("/item/status", {"path": rel, "state": "doing"})["toast"]["title"], f"cannot move {rel} to doing")


class EditTest(TaskTest):
    """Creating, ticking and editing tasks."""

    def test_new_task(self) -> None:
        """New task: a prompt for the title, then the editor; Save writes the file."""
        self.load()
        title = f"New {uuid.uuid4().hex[:8]}"
        path = (
            OPEN / f"{time.strftime('%Y-%m-%d')}_{title.lower().replace(' ', '-')}.md"
        )
        self.addCleanup(path.unlink, missing_ok=True)
        self.new("task", title)
        ta = self.page.locator("#view .editor textarea")
        expect(ta).to_be_visible()
        ta.press("Control+End")
        ta.press("Backspace")  # the template ends with "- [ ] \n"
        ta.type("first step")
        self.page.click("#view [data-ed=save]")
        expect(ta).to_have_count(0)
        self.assertIn("- [ ] first step", path.read_text())
        expect(self.column("todo").locator(".card", has_text=title)).to_be_visible()
        self.new("task", title)  # the same title again
        self.err("already exists")
        n = len(list(OPEN.glob("*.md")))
        self.new("task", "   ")  # blank: nothing
        self.page.wait_for_timeout(300)
        self.assertEqual(len(list(OPEN.glob("*.md"))), n)

    def test_tick(self) -> None:
        p, title = self.task("- [ ] one\n- [x] two\n\n## Notes\n\nplain text\n")
        q, plain = self.task("- [ ] a\n", front=False)
        self.load()
        self.tick(title, 0)
        until(lambda: "- [x] one" in p.read_text())
        self.assertRegex(p.read_text(), r"edited: (?!2026-12-01 10:00)")
        expect(self.card(title)).to_contain_text("2/2")
        self.tick(title, 1)
        until(lambda: "- [ ] two" in p.read_text())
        self.tick(plain, 0)
        until(lambda: "- [x] a" in q.read_text())
        self.assertFalse(q.read_text().startswith("---"))  # no frontmatter added
        line = int(self.open_card(plain).locator("input[type=checkbox]").first.get_attribute("data-line"))
        q.write_text(q.read_text().replace("- [x] a", "a is no checkbox now"))  # the page may redraw first: post as it had it
        self.page.evaluate("b => post('/item/check', b).then(handle)", {"path": "ws/" + q.relative_to(WS).as_posix(), "line": line, "checked": False})
        self.err("File changed on disk")
        rel = "ws/" + p.relative_to(WS).as_posix()
        p.unlink()
        self.assertEqual(self.post("/item/check", {"path": rel, "line": 6, "checked": True})["toast"]["title"], f"unknown file: {rel}")

    def test_edit_save_cancel_conflict(self) -> None:
        p, title = self.task("- [ ] a\n")
        self.load()
        self.open_card(title).locator("[data-edit]").click()
        ta = self.page.locator("#view .editor textarea")
        ta.press("Control+End")
        ta.type("- [ ] added\n")
        self.page.click("#view [data-ed=save]")
        expect(self.card(title)).to_contain_text("added")
        self.assertIn("- [ ] added", p.read_text())
        before = p.read_text()
        self.card(title).locator("[data-edit]").click()
        ta.type("junk")
        self.page.once("dialog", lambda d: d.accept())  # discard
        self.page.click("#view [data-ed=cancel]")
        expect(ta).to_have_count(0)
        self.assertEqual(p.read_text(), before)
        self.card(title).locator("[data-edit]").click()
        ta.type("mine")
        time.sleep(0.02)  # a later mtime than the one the editor read
        p.write_text(p.read_text() + "theirs\n")
        self.page.click("#view [data-ed=save]")
        self.err("file changed on disk")
        self.assertNotIn("mine", p.read_text())
        expect(ta).to_be_visible()  # the text is not lost
        self.page.once("dialog", lambda d: d.accept())
        self.page.click("#view [data-ed=cancel]")
        rel = "ws/" + p.relative_to(WS).as_posix()
        p.unlink()  # a file gone meanwhile (the board drops its card on the next look at the folders)
        self.assertEqual(self.post("/item/raw", {"path": rel})["toast"]["title"], f"unknown file: {rel}")

    def test_secret_read_only(self) -> None:
        p, title = self.task("password: hunter2-long-secret\n- [ ] a\n")
        self.load()
        c = self.open_card(title)
        expect(c).to_contain_text("line hidden")
        expect(c).not_to_contain_text("hunter2")
        expect(c.locator("[data-edit]")).to_have_count(0)
        self.assertEqual(
            self.post("/item/raw", {"path": "ws/" + p.relative_to(WS).as_posix()})["toast"][
                "title"
            ],
            "Not editable here",
        )


class ScopeTest(TaskTest):
    """Repo tasks: their scope on the cards, new tasks in the repo, an agent tab in the repo."""

    def setUp(self) -> None:
        self.repo = f"repo{uuid.uuid4().hex[:6]}"
        subprocess.run(["git", "init", "-q", str(WS / self.repo)], check=True)
        self.addCleanup(shutil.rmtree, WS / self.repo, ignore_errors=True)
        self.addCleanup(
            shutil.rmtree, WS / ".dashboard" / "repos" / self.repo, ignore_errors=True
        )
        super().setUp()
        self.addCleanup(
            lambda: self.page.evaluate("localStorage.removeItem('liteWork')")
        )

    def test_new_in_repo_and_agent(self) -> None:
        self.load()
        self.page.select_option("#view [data-scope]", "ws/" + self.repo)
        title = f"Repo {uuid.uuid4().hex[:8]}"
        self.new("task", title)
        expect(self.page.locator("#view .editor textarea")).to_be_visible()
        self.page.click("#view [data-ed=cancel]")
        folder = WS / ".dashboard" / "repos" / self.repo / "tasks" / "open"
        self.assertTrue(
            any(title.lower().replace(" ", "-") in f.name for f in folder.glob("*.md"))
        )
        c = self.card(title)
        expect(c.locator(".chip")).to_have_text("ws/" + self.repo)
        with self.page.expect_response("**/agent") as r:
            self.open_card(title).locator("[data-agent]").click()
        tid = r.value.json()["term"]
        self.addCleanup(self.post, "/term/close", {"id": tid})
        self.page.wait_for_function("k => view === k", arg=f"term:{tid}")
        self.assertIn("Continue the task", agent_screen(tid).replace("\n", ""))
        path = tmux(
            "display", "-p", "-t", f"tab-{tid}", "#{pane_current_path}"
        ).stdout.strip()
        self.assertTrue(re.search(f"/{self.repo}$", path), path)

    def test_gone_repo(self) -> None:
        self.load()
        shutil.rmtree(WS / self.repo)  # the page may drop it from its picker first: post as the picker had it
        self.page.evaluate("b => post('/item/new', b).then(handle)", {"title": "Lost task", "scope": "ws/" + self.repo, "state": "todo"})
        self.err("unknown repo")


class StoreTest(unittest.TestCase):
    """The workspace's task and doc folders link into the shared store under HOME."""

    def test_links(self) -> None:
        from e2e import HOME, server

        server()
        for d in ("tasks", "docs", "repos"):
            link = WS / ".dashboard" / d
            self.assertTrue(link.is_symlink(), d)
            self.assertEqual(
                link.resolve(), (HOME / "Notes" / "dashboard" / "ws" / d).resolve()
            )
