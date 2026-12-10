import json
import re
import shutil
import uuid

from e2e import HOME, TMP, WS, PageTest, expect, write
from e2e.test_kb import DOCS
from e2e.test_repos import git
from e2e.test_tasks import TaskTest

LIVE = 8_000  # ms: the server looks at the folders every 2 s
SHOWN = "#terms .term:not([hidden])"  # the tab on screen


class LiveTest(TaskTest):
    """Files written, changed or removed on disk show in Tasks and Pages without a reload."""

    def test_task_appears_moves_and_goes(self) -> None:
        self.load()
        p, title = self.task("- [ ] a\n")
        expect(self.column("todo").locator(".card", has_text=title)).to_be_visible(
            timeout=LIVE
        )
        p.write_text(p.read_text().replace("tags: [e2e]", "tags: [e2e]\nstatus: doing"))
        expect(self.column("doing").locator(".card", has_text=title)).to_be_visible(
            timeout=LIVE
        )
        p.unlink()
        expect(self.card(title)).to_have_count(0, timeout=LIVE)

    def test_page_appears(self) -> None:
        self.page.click("#bar a[data-v=pages]")
        expect(self.page.locator("#view nav.toc")).to_be_visible()
        title = f"Live {uuid.uuid4().hex[:8]}"
        p = write(
            DOCS / f"{title.lower().replace(' ', '-')}.md", f"# {title}\n\nAbout it.\n"
        )
        self.addCleanup(p.unlink, missing_ok=True)
        link = self.page.locator("#view nav.toc a[data-doc]", has_text=title)
        expect(link).to_be_visible(timeout=LIVE)
        p.unlink()
        expect(link).to_have_count(0, timeout=LIVE)


class SideTest(PageTest):
    """Repo agent tabs: tasks and notes buttons open a side panel with the repo's open tasks or pages (kept in state.json)."""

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
        """Write a task of the repo; return its path relative to the project."""
        p = write(
            self.meta
            / "tasks"
            / folder
            / f"2026-12-01_{title.lower().replace(' ', '-')}.md",
            f"# {title}\n\n- [ ] a\n",
        )
        return p.relative_to(WS).as_posix()

    def open_agent(self, kind: str = "repo") -> str:
        """Start an agent tab in the repo (or the project folder with "free") and show it; return its id."""
        before = set(self.page.evaluate("Object.keys(terms)"))
        body = {"kind": kind, "project": "ws"} if kind == "free" else {"kind": kind, "name": "ws/" + self.name}
        self.page.evaluate("b => post('/agent', b).then(handle)", body)
        self.page.wait_for_function(
            "n => Object.keys(terms).some(i => !n.includes(i))", arg=list(before)
        )
        tid = next(
            i for i in self.page.evaluate("Object.keys(terms)") if i not in before
        )
        self.addCleanup(lambda: self.post("/term/close", {"id": int(tid)}))
        self.page.wait_for_function("k => view === k", arg=f"term:{tid}")
        self.page.evaluate("say(null)")  # the "Started" notice covers the side buttons
        return tid

    def saved(self) -> dict:
        """The side panels in state.json."""
        return json.loads((HOME / ".local" / "state" / "dashboard" / "state.json").read_text()).get(
            "side", {}
        )

    def test_agent_tabs_only(self) -> None:
        self.open_agent("free")  # the project folder: the project's tasks
        expect(self.page.locator(f"{SHOWN} [data-side]")).to_have_count(2)
        self.page.locator(f"{SHOWN} [data-side=tasks]").click()
        expect(self.page.locator(f"{SHOWN} .side h3")).to_have_text("ws · tasks")
        self.open_agent()
        expect(self.page.locator(f"{SHOWN} [data-side]")).to_have_count(2)
        tid = self.page.evaluate("post('/shell', {project: 'ws'}).then(r => (handle(r), r.term))")
        self.addCleanup(lambda: self.post("/term/close", {"id": tid}))
        self.page.wait_for_function("k => view === k", arg=f"term:{tid}")
        expect(self.page.locator(f"{SHOWN} [data-side]")).to_have_count(0)  # a shell: none

    def test_tasks_live_and_kept(self) -> None:
        self.task("Side one")
        self.task("Side gone", "done")
        tid = self.open_agent()
        btn = self.page.locator(f"{SHOWN} [data-side=tasks]")
        btn.click()
        expect(btn).to_have_class(re.compile(r"\bon\b"))
        side = self.page.locator("#terms .term:not([hidden]) .side")
        expect(side.locator("h3")).to_have_text(f"ws/{self.name} · tasks")
        expect(side.locator("details.card .ct")).to_have_text(
            ["Side one"]
        )  # done ones are left out
        self.task("Side two")
        expect(side.locator("details.card", has_text="Side two")).to_be_visible(
            timeout=LIVE
        )
        self.assertEqual(self.saved().get(tid), "tasks")
        self.page.reload()  # the panel comes back open
        self.page.locator(f"#tabs a.tab[data-v='term:{tid}']").click()
        expect(side.locator("details.card", has_text="Side one")).to_be_visible()
        self.page.locator(f"{SHOWN} [data-side=tasks]").click()  # again: hides it
        expect(side).to_have_count(0)
        self.page.wait_for_function("id => !(id in side.open)", arg=tid)
        self.assertNotIn(tid, self.saved())

    def test_notes(self) -> None:
        write(
            self.meta / "docs" / "side-page.md",
            "# Side page\n\nAbout it, see [[other]].\n",
        )
        self.open_agent()
        self.page.locator(f"{SHOWN} [data-side=notes]").click()
        side = self.page.locator("#terms .term:not([hidden]) .side")
        expect(side.locator("h3")).to_have_text(f"ws/{self.name} · notes")
        side.locator("a.sl", has_text="Side page").click()
        expect(side.locator(".doc")).to_contain_text("About it")
        side.locator("a[data-sdoc='']").click()  # back to the list
        expect(side.locator("a.sl", has_text="Side page")).to_be_visible()

    def test_empty(self) -> None:
        self.open_agent()
        side = self.page.locator("#terms .term:not([hidden]) .side")
        self.page.locator(f"{SHOWN} [data-side=tasks]").click()
        expect(side).to_contain_text("No open tasks.")
        self.page.locator(f"{SHOWN} [data-side=notes]").click()
        expect(side).to_contain_text("No pages.")
