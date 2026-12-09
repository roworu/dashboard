import re
import shutil
import subprocess
import time
import unittest
import uuid
from pathlib import Path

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


class TaskTest(PageTest):
    """Base: unique task files, removed after each test."""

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
        return self.page.locator(".kcard", has_text=title)

    def column(self, state: str):
        """A board column."""
        return self.page.locator(f".kcol[data-st={state}]")

    def load(self) -> None:
        """Reload so the board reads the files written in the test."""
        self.page.reload()
        expect(self.page.locator("#kanban .kcol")).to_have_count(4)

    def answer(self, ok: bool) -> None:
        """Click a button of the open ask popover."""
        box = self.page.locator("#tabmenu.askbox")
        expect(box).to_be_visible()
        box.locator(f"[data-a={'yes' if ok else 'no'}]").click()
        expect(box).to_be_hidden()


class BoardTest(TaskTest):
    """Cards land in the column of their status line."""

    def test_columns(self) -> None:
        _, back = self.task("- [ ] a\n", "backlog")
        _, todo = self.task("- [x] a\n- [ ] b\n")
        _, doing = self.task("text\n", "doing")
        _, done = self.task("text\n", folder=DONE)
        self.load()
        expect(self.column("backlog").locator(".kcard", has_text=back)).to_be_visible()
        expect(self.column("todo").locator(".kcard", has_text=todo)).to_contain_text(
            "1/2"
        )
        expect(self.column("doing").locator(".kcard", has_text=doing)).to_be_visible()
        expect(self.column("done").locator(".kcard", has_text=done)).to_be_visible()

    def test_search(self) -> None:
        _, a = self.task("zebra-word\n")
        _, b = self.task("other\n")
        self.load()
        self.page.locator("#tq").fill("zebra-word")
        expect(self.card(a)).to_be_visible()
        expect(self.card(b)).to_have_count(0)
        self.page.locator("#tq").fill("")
        expect(self.card(b)).to_be_visible()

    def test_slash_focuses_search(self) -> None:
        self.page.locator("body").click(position={"x": 5, "y": 300})
        self.page.keyboard.press("/")
        expect(self.page.locator("#tq")).to_be_focused()

    def test_refresh_reads_disk(self) -> None:
        expect(self.page.locator("#kanban .kcol")).to_have_count(4)
        _, title = self.task("new on disk\n")
        expect(self.card(title)).to_have_count(0)
        self.page.locator("#refbtn").click()
        expect(self.card(title)).to_be_visible()


class EditTest(TaskTest):
    """Creating, reading, ticking and editing tasks."""

    def test_new_task(self) -> None:
        self.load()
        title = f"New {uuid.uuid4().hex[:8]}"
        path = (
            OPEN / f"{time.strftime('%Y-%m-%d')}_{title.lower().replace(' ', '-')}.md"
        )
        self.addCleanup(path.unlink, missing_ok=True)
        self.page.locator("#newtask").click()
        self.page.locator("#tabmenu .askin").fill(title)
        self.page.keyboard.press("Enter")
        ta = self.page.locator("#tdetail textarea.ed")
        expect(ta).to_be_visible()
        expect(ta).to_be_focused()
        ta.press("Control+End")
        ta.press("Backspace")  # caret after the template's "- [ ] "
        ta.type("first step")
        ta.press("Control+s")
        expect(ta).to_be_hidden()
        self.assertIn("- [ ] first step", path.read_text())
        expect(self.column("todo").locator(".kcard", has_text=title)).to_be_visible()

    def test_new_in_column(self) -> None:
        self.load()
        title = f"Back {uuid.uuid4().hex[:8]}"
        path = (
            OPEN / f"{time.strftime('%Y-%m-%d')}_{title.lower().replace(' ', '-')}.md"
        )
        self.addCleanup(path.unlink, missing_ok=True)
        self.column("backlog").locator("[data-new]").click()
        self.page.locator("#tabmenu .askin").fill(title)
        self.page.keyboard.press("Enter")
        expect(self.page.locator("#tdetail textarea.ed")).to_be_visible()
        self.page.keyboard.press("Escape")  # no changes: closes without asking
        expect(self.column("backlog").locator(".kcard", has_text=title)).to_be_visible()
        self.assertIn("status: backlog", path.read_text())

    def test_detail_and_tick(self) -> None:
        p, title = self.task("- [ ] one\n- [x] two\n\n## Notes\n\nplain text\n")
        self.load()
        self.card(title).click()
        d = self.page.locator("#tdetail")
        expect(d.locator(".rd-t")).to_have_text(title)
        expect(d).to_contain_text("1/2 done")
        d.locator("input[type=checkbox]").first.check()
        until(lambda: "- [x] one" in p.read_text())
        self.assertRegex(p.read_text(), r"edited: (?!2026-12-01 10:00)")
        expect(self.card(title)).to_contain_text("2/2")
        d.locator("input[type=checkbox]").nth(1).uncheck()
        until(lambda: "- [ ] two" in p.read_text())
        d.locator("[data-ract=close]").click()
        expect(d).to_be_hidden()

    def test_edit_save(self) -> None:
        p, title = self.task("- [ ] a\n")
        self.load()
        self.card(title).click()
        self.page.locator("#tdetail [data-ract=edit]").click()
        ta = self.page.locator("#tdetail textarea.ed")
        ta.press("Control+End")
        ta.type("- [ ] added\n")
        self.page.locator("#tdetail [data-ed=save]").click()
        expect(self.page.locator("#tdetail")).to_contain_text("added")
        self.assertIn("- [ ] added", p.read_text())

    def test_edit_cancel_asks(self) -> None:
        p, title = self.task("- [ ] a\n")
        before = p.read_text()
        self.load()
        self.card(title).click()
        self.page.locator("#tdetail [data-ract=edit]").click()
        self.page.locator("#tdetail textarea.ed").type("junk")
        self.page.locator("#tdetail [data-ed=cancel]").click()
        self.answer(True)  # discard
        expect(self.page.locator("#tdetail textarea.ed")).to_have_count(0)
        self.assertEqual(p.read_text(), before)

    def test_edit_conflict(self) -> None:
        p, title = self.task("- [ ] a\n")
        self.load()
        self.card(title).click()
        self.page.locator("#tdetail [data-ract=edit]").click()
        self.page.locator("#tdetail textarea.ed").type("mine")
        time.sleep(0.02)  # a later mtime than the one the editor read
        p.write_text(p.read_text() + "theirs\n")
        self.page.locator("#tdetail [data-ed=save]").click()
        expect(self.page.locator(".toast.err")).to_contain_text("file changed on disk")
        self.assertIn("theirs", p.read_text())
        self.assertNotIn("mine", p.read_text())
        self.page.locator("#tdetail [data-ed=cancel]").click()
        self.answer(True)

    def test_secret_read_only(self) -> None:
        _, title = self.task("password: hunter2-long-secret\n- [ ] a\n")
        self.load()
        self.card(title).click()
        d = self.page.locator("#tdetail")
        expect(d).to_contain_text("read only")
        expect(d).to_contain_text("line hidden")
        expect(d).not_to_contain_text("hunter2")
        expect(d.locator("[data-ract=edit]")).to_have_count(0)


class MoveTest(TaskTest):
    """Dragging cards and the status picker change the file."""

    def test_drag_to_doing(self) -> None:
        p, title = self.task("- [ ] a\n")
        self.load()
        self.card(title).drag_to(self.column("doing"))
        self.answer(False)  # no agent session
        expect(self.column("doing").locator(".kcard", has_text=title)).to_be_visible()
        self.assertIn("status: doing", p.read_text())

    def test_drag_to_done_and_back(self) -> None:
        p, title = self.task("- [ ] a\n", "doing")
        self.load()
        self.card(title).drag_to(self.column("done"))
        self.answer(False)
        expect(self.column("done").locator(".kcard", has_text=title)).to_be_visible()
        until(lambda: (DONE / p.name).exists())
        self.assertFalse(p.exists())
        self.assertNotIn("status:", (DONE / p.name).read_text())
        self.card(title).drag_to(self.column("backlog"))
        self.answer(False)
        expect(self.column("backlog").locator(".kcard", has_text=title)).to_be_visible()
        until(lambda: p.exists())
        self.assertIn("status: backlog", p.read_text())

    def test_move_fixes_links(self) -> None:
        p, title = self.task("- [ ] a\n")
        rel = p.relative_to(WS).as_posix()
        q, _ = self.task(f"see [it]({rel})\n")
        self.load()
        self.card(title).click()
        self.page.locator("#tdetail select[data-ract=state]").select_option("done")
        self.answer(False)
        until(lambda: rel.replace("/open/", "/done/") in q.read_text())
        expect(self.page.locator("#tdetail .rd-p")).to_have_text(
            rel.replace("/open/", "/done/")
        )

    def test_drop_starts_session(self) -> None:
        _, title = self.task("- [ ] a\n")
        self.load()
        self.card(title).drag_to(self.column("doing"))
        with self.page.expect_response("**/agent") as r:
            self.answer(True)
        tid = r.value.json()["term"]
        self.addCleanup(self.post, "/term/close", {"id": tid})
        screen = until(
            lambda: (
                (s := tmux("capture-pane", "-p", "-t", f"tab-{tid}").stdout)
                and "fake-agent" in s
                and s
            )
        )
        self.assertIn("To do", screen.replace("\n", ""))

    @unittest.expectedFailure
    def test_drag_no_frontmatter(self) -> None:
        # BUG: dash/ext/work.py:470 set_meta on text without frontmatter appends `status: doing` after the body,
        # so the task stays in To do after the drop.
        _, title = self.task("- [ ] a\n", front=False)
        self.load()
        self.card(title).drag_to(self.column("doing"))
        self.answer(False)
        expect(self.column("doing").locator(".kcard", has_text=title)).to_be_visible(
            timeout=3000
        )


class ScopeTest(TaskTest):
    """Repo tasks: their own scope in the picker and on the cards."""

    def setUp(self) -> None:
        self.repo = f"repo{uuid.uuid4().hex[:6]}"
        subprocess.run(["git", "init", "-q", str(WS / self.repo)], check=True)
        self.addCleanup(shutil.rmtree, WS / self.repo, ignore_errors=True)
        self.addCleanup(
            shutil.rmtree, WS / ".dashboard" / "repos" / self.repo, ignore_errors=True
        )
        super().setUp()

    def test_repo_scope(self) -> None:
        _, mine = self.task(
            "- [ ] r\n",
            folder=WS / ".dashboard" / "repos" / self.repo / "tasks" / "open",
        )
        _, ws = self.task("- [ ] w\n")
        self.load()
        expect(self.card(mine).locator(".kscope")).to_have_text(self.repo)
        self.page.locator("#tscope").select_option(self.repo)
        expect(self.card(mine)).to_be_visible()
        expect(self.card(mine).locator(".kscope")).to_have_count(0)
        expect(self.card(ws)).to_have_count(0)
        expect(self.page.locator("#tcount")).to_have_text("1 task")

    def test_new_in_repo(self) -> None:
        self.load()
        self.page.locator("#tscope").select_option(self.repo)
        title = f"Repo {uuid.uuid4().hex[:8]}"
        self.page.locator("#newtask").click()
        self.page.locator("#tabmenu .askin").fill(title)
        self.page.keyboard.press("Enter")
        expect(self.page.locator("#tdetail textarea.ed")).to_be_visible()
        self.page.keyboard.press("Escape")
        folder = WS / ".dashboard" / "repos" / self.repo / "tasks" / "open"
        self.assertTrue(
            any(title.lower().replace(" ", "-") in f.name for f in folder.glob("*.md"))
        )
        expect(self.card(title)).to_be_visible()

    def test_agent_in_repo(self) -> None:
        _, title = self.task(
            "- [ ] r\n",
            folder=WS / ".dashboard" / "repos" / self.repo / "tasks" / "open",
        )
        self.load()
        self.card(title).click()
        with self.page.expect_response("**/agent") as r:
            self.page.locator("#tdetail [data-ract=agent]").click()
        tid = r.value.json()["term"]
        self.addCleanup(self.post, "/term/close", {"id": tid})
        expect(self.page.locator(f"#tabs .tab[data-id='{tid}']")).to_be_visible()
        screen = until(
            lambda: (
                (s := tmux("capture-pane", "-p", "-t", f"tab-{tid}").stdout)
                and "fake-agent" in s
                and s
            )
        )
        self.assertIn("Continue the task", screen.replace("\n", ""))
        path = tmux(
            "display", "-p", "-t", f"tab-{tid}", "#{pane_current_path}"
        ).stdout.strip()
        self.assertTrue(re.search(f"/{self.repo}$", path), path)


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


class StaleTest(TaskTest):
    """The file changed or went away while the board showed it: every action says so instead of failing."""

    def open_card(self, body: str = "- [ ] a\n", **kw) -> tuple[Path, str]:  # noqa: ANN003
        p, title = self.task(body, **kw)
        self.load()
        self.card(title).click()
        expect(self.page.locator("#tdetail .reader")).to_be_visible()
        return p, title

    def err(self, text: str) -> None:
        expect(self.page.locator("#toasts .toast.err").first).to_contain_text(text)

    def test_tick_deleted(self) -> None:
        p, _ = self.open_card()
        p.unlink()
        self.page.locator("#tdetail input[type=checkbox]").first.check()
        self.err("unknown file")

    def test_tick_changed_on_disk(self) -> None:
        p, _ = self.open_card()
        p.write_text(p.read_text().replace("- [ ] a", "a is no checkbox now"))
        self.page.locator("#tdetail input[type=checkbox]").first.check()
        self.err("File changed on disk")
        self.assertIn("a is no checkbox now", p.read_text())

    def test_tick_without_frontmatter(self) -> None:
        p, _ = self.open_card(front=False)
        self.page.locator("#tdetail input[type=checkbox]").first.check()
        until(lambda: "- [x] a" in p.read_text())
        self.assertFalse(p.read_text().startswith("---"))  # no frontmatter added, so no edited: line

    def test_edit_deleted(self) -> None:
        p, _ = self.open_card()
        p.unlink()
        self.page.locator("#tdetail [data-ract=edit]").click()
        self.err("unknown file")
        expect(self.page.locator("#tdetail textarea.ed")).to_have_count(0)

    def test_edit_after_secret_added(self) -> None:
        p, _ = self.open_card()
        p.write_text(p.read_text() + "api_key = sk-verysecretvalue123\n")
        self.page.locator("#tdetail [data-ract=edit]").click()
        self.err("Not editable here")

    def test_save_deleted(self) -> None:
        p, _ = self.open_card()
        self.page.locator("#tdetail [data-ract=edit]").click()
        self.page.locator("#tdetail textarea.ed").type("more")
        p.unlink()
        self.page.locator("#tdetail textarea.ed").press("Control+s")
        self.err("unknown file")
        expect(self.page.locator("#tdetail textarea.ed")).to_be_visible()  # the text is not lost

    def test_drag_deleted(self) -> None:
        p, title = self.task("- [ ] a\n")
        self.load()
        p.unlink()
        self.card(title).drag_to(self.column("doing"))
        self.err("cannot move")

    def test_done_name_taken(self) -> None:
        p, title = self.task("- [ ] a\n")
        write(DONE / p.name, "# An older task with the same file name\n")
        self.load()
        self.card(title).drag_to(self.column("done"))
        self.err("already exists")
        self.assertTrue(p.exists())
        expect(self.column("todo").locator(".kcard", has_text=title)).to_be_visible()

    def test_agent_deleted(self) -> None:
        p, _ = self.open_card()
        p.unlink()
        self.page.locator("#tdetail [data-ract=agent]").click()
        self.err("unknown task")


class MoreBoardTest(TaskTest):
    """Edge cases of task files and of creating tasks."""

    def test_same_title_twice(self) -> None:
        self.load()
        title = f"Twice {uuid.uuid4().hex[:8]}"
        path = OPEN / f"{time.strftime('%Y-%m-%d')}_{title.lower().replace(' ', '-')}.md"
        self.addCleanup(path.unlink, missing_ok=True)
        for _ in range(2):
            self.page.locator("#newtask").click()
            self.page.locator("#tabmenu .askin").fill(title)
            self.page.keyboard.press("Enter")
            if not path.exists():
                until(path.exists)
                expect(self.page.locator("#tdetail textarea.ed")).to_be_visible()
                self.page.keyboard.press("Escape")  # cancels the edit
                expect(self.page.locator("#tdetail textarea.ed")).to_have_count(0)
                expect(self.page.locator("#tpop")).to_be_visible()
                self.page.keyboard.press("Escape")  # closes the popup
                expect(self.page.locator("#tpop")).to_be_hidden()
        expect(self.page.locator("#toasts .toast.err").first).to_contain_text("already exists")

    def test_blank_title_does_nothing(self) -> None:
        self.load()
        n = len(list(OPEN.glob("*.md")))
        self.page.locator("#newtask").click()
        self.page.locator("#tabmenu .askin").fill("   ")
        self.page.keyboard.press("Enter")
        expect(self.page.locator("#tabmenu.askbox")).to_be_hidden()
        self.assertEqual(len(list(OPEN.glob("*.md"))), n)

    def test_unclosed_frontmatter(self) -> None:
        title = f"Unclosed {uuid.uuid4().hex[:8]}"
        p = write(OPEN / f"2026-12-01_{title.lower().replace(' ', '-')}.md", f"---\nstatus: doing\nnot a pair\n# {title}\n\n- [ ] a\n")
        self.addCleanup(p.unlink, missing_ok=True)
        self.load()
        expect(self.card(title)).to_contain_text("0/1")

    def test_title_from_file_name(self) -> None:
        p = write(OPEN / f"2026-12-01_no-heading-{uuid.uuid4().hex[:6]}.md", "just text\n")
        self.addCleanup(p.unlink, missing_ok=True)
        self.load()
        expect(self.card(p.stem.removeprefix("2026-12-01_").replace("-", " "))).to_be_visible()

    def test_next_steps(self) -> None:
        p, title = self.task("- [ ] a\n\n## Next steps\n\n- call **Bob**\n\n## Notes\n\nlater\n")
        self.load()
        html = self.page.evaluate("p => items.find(i => i.path.endsWith(p)).next_html", p.name)
        self.assertIn("<b>Bob</b>", html)
        self.assertNotIn("later", html)

    def test_tag_filters(self) -> None:
        _, a = self.task("- [ ] a\n")
        self.load()
        self.card(a).locator(".tag", has_text="e2e").click()
        expect(self.page.locator("#tq")).to_have_value("e2e")
        expect(self.card(a)).to_be_visible()


class GoneRepoTest(ScopeTest):
    """A repo removed while its scope is picked: new tasks are refused."""

    test_repo_scope = test_new_in_repo = test_agent_in_repo = None

    def test_new_in_gone_repo(self) -> None:
        self.load()
        self.page.locator("#tscope").select_option(self.repo)
        shutil.rmtree(WS / self.repo)
        self.page.locator("#newtask").click()
        self.page.locator("#tabmenu .askin").fill("Lost task")
        self.page.keyboard.press("Enter")
        expect(self.page.locator("#toasts .toast.err").first).to_contain_text("unknown repo")
