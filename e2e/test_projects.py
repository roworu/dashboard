"""Projects in the left column: each with its tabs, fold, the project menu (new tabs, close, remove), open and reopen."""

import json
import subprocess

from e2e import PICK, expect, write
from e2e.own import Dash, OwnPageTest


def old_list(d: Dash) -> None:
    """The hub's list of an earlier version: taken over as open projects on the first start."""
    write(d.home / ".config" / "dashboard" / "workspaces.json", json.dumps({"workspaces": [{"path": str(d.ws), "port": 1}]}))


class ProjectsTest(OwnPageTest):
    @classmethod
    def setUpClass(cls) -> None:
        cls.dash = Dash("projects", setup=old_list)
        cls.other = cls.dash.root / "other"
        cls.other.mkdir(parents=True, exist_ok=True)

    def proj(self, slug: str):
        return self.page.locator(f"#tabs .proj[data-proj='{slug}']")

    def pick(self, folder: str) -> None:
        """Click "Open project"; the folder picker answers folder ("" = cancelled)."""
        PICK.write_text(folder)
        self.addCleanup(PICK.unlink, missing_ok=True)
        self.page.click("#tabs [data-padd]")

    def open_other(self) -> None:
        """Open the second folder from "Open project"."""
        self.pick(str(self.other))
        expect(self.proj("other")).to_be_visible()
        self.addCleanup(lambda: self.post("/projects/remove", {"slug": "other"}))

    def test_migrated(self) -> None:
        """The old workspace list became the project list; the column scrolls."""
        expect(self.proj("ws").locator(".pn")).to_have_text("ws")
        self.assertEqual(self.page.evaluate("getComputedStyle($('#tabs')).overflowY"), "auto")
        lst = json.loads((self.dash.home / ".config" / "dashboard" / "projects.json").read_text())["projects"]
        self.assertEqual(lst, [{"path": str(self.dash.ws), "slug": "ws", "open": True}])

    def test_tabs_under_their_project(self) -> None:
        """A shell from a project's header goes under it, runs in its folder and on its tmux socket."""
        p = self.page
        self.open_other()
        self.proj("other").locator(".ph").hover()
        self.proj("other").locator("[data-term-new=shell]").click()
        expect(self.proj("other").locator("a.tab")).to_have_count(1)
        expect(self.proj("ws").locator("a.tab")).to_have_count(0)
        tid = int(self.proj("other").locator("a.tab").get_attribute("data-v")[5:])
        self.assertEqual(p.evaluate(f"terms[{tid}].cwd"), str(self.other))
        out = subprocess.run(["tmux", "-L", f"{self.dash.sock}-other", "ls"], capture_output=True, text=True).stdout
        self.assertIn(f"tab-{tid}", out)

    def test_fold(self) -> None:
        """A click on the name folds a project (its tab count shows); showing one of its tabs unfolds it."""
        p = self.page
        self.proj("ws").locator(".ph").hover()
        self.proj("ws").locator("[data-term-new=shell]").click()
        tab = self.proj("ws").locator("a.tab")
        expect(tab).to_have_count(1)
        key = tab.get_attribute("data-v")
        self.addCleanup(lambda: self.post("/term/close", {"id": int(key[5:])}))
        self.proj("ws").locator(".pn").click()
        expect(self.proj("ws")).to_have_class("proj fold")
        expect(tab).to_have_count(0)
        expect(self.proj("ws").locator(".count")).to_have_text("1")
        p.reload()  # kept in the browser
        expect(self.proj("ws")).to_have_class("proj fold")
        p.evaluate("show('repos')")
        p.evaluate(f"show('{key}')")
        expect(self.proj("ws")).to_have_class("proj")
        expect(tab).to_have_count(1)

    def test_tasks_of_all_projects(self) -> None:
        """The Tasks board shows the tasks of every open project, each with its project."""
        p = self.page
        self.open_other()
        for scope in ("ws", "other"):
            self.post("/item/new", {"title": f"task in {scope}", "scope": scope})
        p.locator("#bar a", has_text="Tasks").click()
        for scope in ("ws", "other"):
            expect(p.locator(".card", has_text=f"task in {scope}").locator(".chip")).to_have_text(scope)

    def test_close_and_reopen(self) -> None:
        """Close ends the project's tabs and hides it; "Open project" reopens it; Remove drops it from the list."""
        p = self.page
        p.on("dialog", lambda d: d.accept())
        self.open_other()
        self.proj("other").locator(".ph").hover()
        self.proj("other").locator("[data-term-new=shell]").click()
        expect(self.proj("other").locator("a.tab")).to_have_count(1)
        self.proj("other").locator(".ph").hover()
        self.proj("other").locator("[data-pmenu]").click()
        expect(p.locator("#menu button")).to_contain_text(["New Claude", "New shell", "Close", "Remove"])
        p.locator("#menu button", has_text="Close").click()
        expect(self.proj("other")).to_have_count(0)
        out = subprocess.run(["tmux", "-L", f"{self.dash.sock}-other", "ls"], capture_output=True, text=True)
        self.assertNotEqual(out.returncode, 0)  # its tmux server is gone
        self.assertEqual(p.evaluate("Object.keys(TABS).length"), 0)
        self.pick(str(self.other))  # the same folder: reopened
        expect(self.proj("other")).to_be_visible()
        expect(self.proj("other").locator("a.tab")).to_have_count(0)
        self.proj("other").locator(".ph").hover()
        self.proj("other").locator("[data-pmenu]").click()
        p.locator("#menu button", has_text="Remove").click()
        expect(self.proj("other")).to_have_count(0)
        self.assertNotIn("other", [x["slug"] for x in json.loads((self.dash.home / ".config" / "dashboard" / "projects.json").read_text())["projects"]])

    def test_open_missing_folder(self) -> None:
        """A folder that does not exist: an error, no project."""
        p = self.page
        self.pick("/no/such/folder-e2e")
        expect(p.locator("#msg")).to_contain_text("No such folder")
        expect(p.locator("#tabs .proj")).to_have_count(1)

    def test_notes(self) -> None:
        """A project's menu opens its notes for agents in Settings → Projects; saving puts them in its store folder."""
        p = self.page
        self.open_other()
        self.proj("other").locator(".ph").hover()
        self.proj("other").locator("[data-pmenu]").click()
        p.locator("#menu button", has_text="Notes for agents").click()
        form = p.locator("#view form[data-pform=notes][data-work-key=other]")
        expect(form.locator("textarea")).to_be_focused()
        expect(form.locator("textarea")).to_have_value("")
        form.locator("textarea").fill("Our facts.")
        form.locator("[data-psave]").click()
        expect(p.locator("#msg")).to_contain_text("Saved the notes of other")
        self.assertEqual((self.dash.data.parent / "other" / "agent-notes.md").read_text(), "Our facts.\n")
        self.assertEqual(sorted(x.name for x in self.other.iterdir()), [])  # nothing in the project

    def test_pick_cancelled(self) -> None:
        """The picker closed without a folder: nothing opens."""
        self.pick("")
        expect(self.page.locator("#msg")).to_be_hidden()
        expect(self.page.locator("#tabs .proj")).to_have_count(1)
