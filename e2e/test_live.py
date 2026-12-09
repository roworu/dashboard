import json
import re
import shutil
import uuid

from e2e import TMP, WS, PageTest, expect, write
from e2e.test_kb import DOCS
from e2e.test_repos import git
from e2e.test_tasks import TaskTest

LIVE = 8_000  # ms: the server looks at the folders every 2 s


class LiveBoardTest(TaskTest):
    """Files written, changed or removed on disk show on the Tasks board and in the knowledge base without a reload."""

    def test_task_appears_moves_and_goes(self) -> None:
        expect(self.page.locator("#kanban .kcol")).to_have_count(4)
        p, title = self.task("- [ ] a\n")
        expect(self.column("todo").locator(".kcard", has_text=title)).to_be_visible(
            timeout=LIVE
        )
        p.write_text(p.read_text().replace("tags: [e2e]", "tags: [e2e]\nstatus: doing"))
        expect(self.column("doing").locator(".kcard", has_text=title)).to_be_visible(
            timeout=LIVE
        )
        p.unlink()
        expect(self.card(title)).to_have_count(0, timeout=LIVE)

    def test_page_appears(self) -> None:
        self.page.locator("#tabs .tab[data-id=kb]").click()
        expect(self.page.locator("#nspaces .sp").first).to_be_visible()
        title = f"Live {uuid.uuid4().hex[:8]}"
        p = write(
            DOCS / f"{title.lower().replace(' ', '-')}.md", f"# {title}\n\nAbout it.\n"
        )
        self.addCleanup(p.unlink, missing_ok=True)
        expect(self.page.locator("#nlist .kr", has_text=title)).to_be_visible(
            timeout=LIVE
        )
        p.unlink()
        expect(self.page.locator("#nlist .kr", has_text=title)).to_have_count(
            0, timeout=LIVE
        )


class SideTest(PageTest):
    """Repo agent tabs: Tasks and Notes buttons open a side panel with the repo's open tasks or pages (kept in state.json)."""

    def setUp(self) -> None:
        self.name = (
            "e2e-side-" + uuid.uuid4().hex[:6]
        )  # before the page loads: it asks for the repo folders once
        self.repo = WS / self.name
        self.meta = WS / ".dashboard" / "repos" / self.name
        self.addCleanup(
            lambda: [
                shutil.rmtree(p, ignore_errors=True) for p in (self.repo, self.meta)
            ]
        )
        git(TMP, "init", "-q", "-b", "main", str(self.repo))
        super().setUp()

    def task(self, title: str, folder: str = "open") -> str:
        """Write a task of the repo; return its path relative to the workspace."""
        p = write(
            self.meta
            / "tasks"
            / folder
            / f"2026-12-01_{title.lower().replace(' ', '-')}.md",
            f"# {title}\n\n- [ ] a\n",
        )
        return p.relative_to(WS).as_posix()

    def open_agent(self, kind: str = "repo") -> str:
        """Start an agent tab in the repo (or the workspace root); return its id."""
        before = set(self.page.evaluate("Object.keys(terms)"))
        self.page.evaluate(
            "b => post('/agent', b).then(handle)", {"kind": kind, "name": self.name}
        )
        self.page.wait_for_function(
            "n => Object.keys(terms).length > n", arg=len(before)
        )
        tid = next(
            i for i in self.page.evaluate("Object.keys(terms)") if i not in before
        )
        self.addCleanup(lambda: self.post("/term/close", {"id": int(tid)}))
        return tid

    def pane(self, tid: str):
        """Show the tab; return its pane."""
        self.page.wait_for_function("id => id in terms", arg=tid)
        self.page.evaluate("id => show(id)", tid)
        return self.page.locator("#terms .term:not([hidden])")

    def saved(self) -> dict:
        """The side panels in state.json."""
        return json.loads((WS / ".dashboard" / "state.json").read_text()).get(
            "side", {}
        )

    def test_only_repo_agent_tabs(self) -> None:
        tid = self.open_agent("free")
        expect(self.pane(tid).locator(".tx")).to_be_visible()
        expect(self.pane(tid).locator(".srail")).to_have_count(0)
        rid = self.open_agent()
        expect(self.pane(rid).locator(".srail button")).to_have_text(["Tasks", "Notes"])
        expect(self.pane(rid).locator(".sidep")).to_be_hidden()

    def test_tasks_live_open_and_kept(self) -> None:
        self.task("Side one")
        self.task("Side gone", "done")
        tid = self.open_agent()
        pane = self.pane(tid)
        pane.locator(".srail [data-side=tasks]").click()
        expect(pane.locator(".srail [data-side=tasks]")).to_have_class(
            re.compile(r"\bon\b")
        )
        side = pane.locator(".sidep")
        expect(side.locator(".sh")).to_have_text(f"{self.name} · Tasks")
        expect(side.locator("a[data-task] .s1")).to_have_text(["Side one"])
        self.task("Side two")
        expect(side.locator("a[data-task]", has_text="Side two")).to_be_visible(
            timeout=LIVE
        )
        self.assertEqual(self.saved().get(tid), "tasks")
        self.page.reload()  # the panel comes back open
        expect(
            self.pane(tid).locator(".sidep a[data-task]", has_text="Side one")
        ).to_be_visible()
        self.pane(tid).locator(".sidep a[data-task]", has_text="Side one").click()
        expect(self.page.locator("#tpop #tdetail .rd-t")).to_have_text("Side one")  # a popup over the terminal
        expect(self.pane(tid)).to_be_visible()
        self.page.mouse.click(5, 300)  # outside the box closes it
        expect(self.page.locator("#tpop")).to_be_hidden()
        self.page.wait_for_function("() => detail === ''")

    def test_notes_and_hide(self) -> None:
        p = write(self.meta / "docs" / "side-page.md", "# Side page\n\nAbout it.\n")
        tid = self.open_agent()
        pane = self.pane(tid)
        pane.locator(".srail [data-side=notes]").click()
        expect(pane.locator(".sidep .sh")).to_have_text(f"{self.name} · Notes")
        pane.locator(".sidep a[data-kb]", has_text="Side page").click()
        expect(self.page.locator("#kb")).to_be_visible()
        expect(self.page.locator("#nread .rd-t")).to_have_text("Side page")
        pane = self.pane(tid)
        pane.locator(".srail [data-side=notes]").click()  # again: hides it
        expect(pane.locator(".sidep")).to_be_hidden()
        expect(pane.locator(".srail button.on")).to_have_count(0)
        self.page.wait_for_function("id => !(id in side.open)", arg=tid)
        self.assertNotIn(tid, self.saved())
        p.unlink()

    def test_search_and_status(self) -> None:
        for title, st in (("Find alpha", "doing"), ("Find beta", "backlog"), ("Find gamma", "")):
            p = WS / self.task(title)
            if st:
                p.write_text(f"---\nstatus: {st}\ntags: [t{st}]\n---\n" + p.read_text())
        self.task("Find delta", "done")
        tid = self.open_agent()
        pane = self.pane(tid)
        pane.locator(".srail [data-side=tasks]").click()
        names = pane.locator(".sidep a[data-task] .s1")
        expect(names).to_have_text(["Find alpha", "Find gamma", "Find beta"])  # open ones: doing, to do, backlog
        st, q = pane.locator(".sidep .sst"), pane.locator(".sidep .sq")
        for value, want in (("backlog", ["Find beta"]), ("todo", ["Find gamma"]), ("done", ["Find delta"]),
                            ("all", ["Find alpha", "Find gamma", "Find beta", "Find delta"])):
            st.select_option(value)
            expect(names).to_have_text(want)
        q.fill("al")
        expect(names).to_have_text(["Find alpha"])
        q.fill("tbacklog")  # tags match too
        expect(names).to_have_text(["Find beta"])
        q.fill("nothing here")
        expect(pane.locator(".sidep .sl")).to_have_text("No tasks.")
        q.fill("find")
        self.task("Find epsilon")  # a live update keeps the search box and its focus
        expect(names.filter(has_text="Find epsilon")).to_be_visible(timeout=LIVE)
        expect(q).to_be_focused()
        expect(q).to_have_value("find")
        pane.locator(".srail [data-side=notes]").click()
        pane.locator(".srail [data-side=tasks]").click()  # the filter stays for this tab
        expect(st).to_have_value("all")
        expect(q).to_have_value("find")

    def test_rows_say_more(self) -> None:
        write(
            self.meta / "tasks" / "open" / "2026-12-01_side-busy.md",
            "---\nstatus: doing\ntags: [ui]\n---\n# Side busy\n\n- [x] first\n- [ ] second step\n",
        )
        self.task("Side idle")
        write(self.meta / "docs" / "side-info.md", "---\ntags: [how]\n---\n# Side info\n\nWhat it covers.\n")
        tid = self.open_agent()
        pane = self.pane(tid)
        pane.locator(".srail [data-side=tasks]").click()
        rows = pane.locator(".sidep a[data-task]")
        expect(rows.locator(".s1")).to_have_text(["Side busy", "Side idle"])  # doing first
        expect(rows.first.locator(".s2")).to_have_text(["Doing · 1/2 done · today · #ui", "next: second step"])
        expect(rows.nth(1).locator(".s2")).to_have_text(["To do · 0/1 done · today", "next: a"])
        pane.locator(".srail [data-side=notes]").click()
        page = pane.locator(".sidep a[data-kb]", has_text="Side info")
        expect(page.locator(".s2")).to_have_text(["What it covers.", "today · #how"])

    def test_resize(self) -> None:
        tid = self.open_agent()
        self.pane(tid).locator(".srail [data-side=tasks]").click()
        self.addCleanup(self.page.evaluate, "localStorage.removeItem('sideW')")
        self.page.evaluate("localStorage.setItem('sideW', '333')")
        self.page.reload()  # the width is kept (reload first: JS coverage drops what ran before one)
        pane = self.pane(tid)
        side = pane.locator(".sidep")
        expect(side).to_be_visible()
        self.assertAlmostEqual(side.bounding_box()["width"], 333, delta=1)
        cols = self.page.evaluate("id => terms[id].term.cols", tid)

        def drag(dx: float) -> None:
            g = side.locator(".sgrip").bounding_box()
            x, y = g["x"] + g["width"] / 2, g["y"] + 40
            self.page.mouse.move(x, y)
            self.page.mouse.down()
            self.page.mouse.move(x + dx, y, steps=4)
            self.page.mouse.up()

        drag(-100)  # wider
        self.assertAlmostEqual(side.bounding_box()["width"], 433, delta=1)
        self.assertEqual(self.page.evaluate("localStorage.getItem('sideW')"), "433")
        self.page.wait_for_function("([id, c]) => terms[id].term.cols < c", arg=[tid, cols])  # the terminal fits the rest
        drag(500)  # no narrower than 200 px
        self.assertAlmostEqual(side.bounding_box()["width"], 200, delta=3)
        drag(-5000)  # no wider than 70% of the tab
        self.assertLessEqual(side.bounding_box()["width"], pane.bounding_box()["width"] * 0.7 + 1)
        w = side.bounding_box()["width"]
        side.locator(".sh").dispatch_event("pointerdown")  # only the edge drags
        self.page.mouse.move(10, 10)
        self.assertEqual(side.bounding_box()["width"], w)

    def test_empty(self) -> None:
        tid = self.open_agent()
        pane = self.pane(tid)
        pane.locator(".srail [data-side=tasks]").click()
        expect(pane.locator(".sidep")).to_contain_text("No tasks.")
        pane.locator(".srail [data-side=notes]").click()
        expect(pane.locator(".sidep")).to_contain_text("No pages.")

    def test_unsaved_edit_asks_first(self) -> None:
        a, b = self.task("Side edit a"), self.task("Side edit b")
        tid = self.open_agent()
        pane = self.pane(tid)
        pane.locator(".srail [data-side=tasks]").click()
        expect(pane.locator(".sidep a[data-task]")).to_have_count(2)
        self.page.evaluate("p => startEdit(p).then(() => { ed.text = 'changed'; })", a)
        self.page.wait_for_function("() => ed && ed.text === 'changed'")
        box = self.page.locator("#tabmenu.askbox")
        for ok, want in ((False, ""), (True, b)):
            pane.locator(".sidep a[data-task]", has_text="Side edit b").click()
            expect(box).to_be_visible()
            box.locator(f"[data-a={'yes' if ok else 'no'}]").click()
            expect(box).to_be_hidden()
            self.page.wait_for_function("w => detail === w", arg=want)
        self.assertIsNone(self.page.evaluate("ed"))
