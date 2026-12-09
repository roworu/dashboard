import shutil
import subprocess
import uuid
from pathlib import Path

from e2e import TMP, WS, PageTest, expect

GIT_ID = ["-c", "user.name=E2E", "-c", "user.email=e2e@example.com"]


def git(cwd: Path, *args: str) -> str:
    """Run git in cwd; raise on failure."""
    return subprocess.run(
        ["git", *GIT_ID, *args], cwd=cwd, capture_output=True, text=True, check=True
    ).stdout


def commit(repo: Path, name: str, text: str = "x") -> None:
    """Add a file and commit it."""
    (repo / name).write_text(text)
    git(repo, "add", name)
    git(repo, "commit", "-q", "-m", f"add {name}")


class RepoTest(PageTest):
    """Repos panel on real git repos in the workspace (it lists the workspace folders): state, pull, branch switch."""

    def setUp(self) -> None:
        # made before the page loads: a row is cached until git's own files change, so later edits to the work tree
        # would not show at once
        self.name = "e2e-repo-" + uuid.uuid4().hex[:6]
        self.origin = TMP / f"{self.name}.git"
        self.other = TMP / f"{self.name}-other"
        self.repo = WS / self.name
        self.addCleanup(
            lambda: [
                shutil.rmtree(p, ignore_errors=True)
                for p in (self.origin, self.other, self.repo)
            ]
        )
        git(TMP, "init", "-q", "--bare", "-b", "main", str(self.origin))
        git(TMP, "clone", "-q", str(self.origin), str(self.other))
        git(self.other, "switch", "-q", "-c", "main")
        commit(self.other, "README.md")
        git(self.other, "push", "-q", "-u", "origin", "main")
        git(TMP, "clone", "-q", str(self.origin), str(self.repo))
        self.prepare()
        super().setUp()
        self.refresh()  # skip the server's few-second panel cache, which may predate this repo

    def prepare(self) -> None:
        pass

    def row(self):
        return self.page.locator(
            "main#dash table.repos tr",
            has=self.page.locator(f"b.rn:text-is('{self.name}')"),
        )

    def refresh(self) -> None:
        self.page.click("#refbtn")


class UpToDateTest(RepoTest):
    """A clean clone in step with its origin."""

    def test_row(self) -> None:
        row = self.row()
        expect(row.locator(".badge.ok")).to_have_text("✓ up to date")
        expect(row.locator(".rdot")).to_have_class("rdot ok")
        expect(row.locator("select.branch")).to_have_value("main")
        expect(row.locator(".rc")).to_contain_text("add README.md")
        expect(row.locator("form[action='/pull']")).to_have_count(0)

    def test_panel_header(self) -> None:
        expect(
            self.page.locator(
                "main#dash .grid-stack-item[gs-id=repos-repos] .sact .rstat"
            )
        ).to_contain_text("remotes")


class BehindTest(RepoTest):
    """New commits on the origin: shown as behind after a fetch; Pull brings them in."""

    def test_pull(self) -> None:
        commit(self.other, "new.txt")
        git(self.other, "push", "-q")
        git(
            self.repo, "fetch", "-q"
        )  # what the background fetch does every few minutes
        self.refresh()
        row = self.row()
        expect(row.locator(".badge.bad")).to_have_text("↓ 1 behind")
        expect(row.locator(".rdot")).to_have_class("rdot bad")
        row.locator(".badge.bad").click()
        pop = row.locator(f"details.rpop[data-k='{self.name}:remote'] .rpb")
        expect(pop).to_be_visible()
        expect(pop).to_contain_text("Incoming (1)")
        expect(pop).to_contain_text("add new.txt")
        row.locator("form[action='/pull'] button").click()
        expect(self.page.locator("#toasts .toast.ok")).to_contain_text(
            f"{self.name}: pulled 1 new commit(s)"
        )
        expect(self.row().locator(".badge.ok")).to_have_text("✓ up to date")
        self.assertTrue((self.repo / "new.txt").exists())


class LocalChangesTest(RepoTest):
    """A local commit not pushed and an uncommitted file."""

    def prepare(self) -> None:
        commit(self.repo, "mine.txt")
        (self.repo / "draft.txt").write_text("wip")
        (self.repo / "notes").mkdir()  # an untracked folder counts each file in it
        for n in ("a.md", "b.md"):
            (self.repo / "notes" / n).write_text("n")
        (self.repo / "README.md").write_text("edited")
        (self.repo / "staged.txt").write_text("s")
        git(self.repo, "add", "staged.txt")

    def test_badges(self) -> None:
        row = self.row()
        expect(row.locator(".badge.warn", has_text="ahead")).to_have_text("↑ 1 ahead")
        expect(row.locator(".badge.warn", has_text="untracked")).to_have_text(
            "? 3 untracked"
        )
        expect(row.locator(".badge.warn", has_text="staged")).to_have_text("+ 1 staged")
        expect(row.locator(".badge.warn", has_text="modified")).to_have_text(
            "● 1 modified"
        )
        expect(row.locator(".rdot")).to_have_class("rdot warn")

    def pop(self, area: str):
        return self.row().locator(f"details.rpop[data-k='{self.name}:{area}']")

    def test_popups(self) -> None:
        changes, remote = self.pop("changes"), self.pop("remote")
        changes.locator("summary").click()
        body = changes.locator(".rpb")
        expect(body).to_be_visible()
        expect(body.locator("h5")).to_have_text(["Staged (1)", "Modified (1)", "Untracked (3)"])
        expect(body.locator("pre").nth(0)).to_have_text("A staged.txt")
        expect(body.locator("pre").nth(1)).to_have_text("M README.md")
        expect(body.locator("pre").nth(2)).to_have_text("draft.txt\nnotes/a.md\nnotes/b.md")
        remote.locator("summary").click()  # one popup at a time
        expect(remote.locator(".rpb")).to_contain_text("Outgoing (1)")
        expect(remote.locator(".rpb")).to_contain_text("add mine.txt")
        expect(remote.locator(".rpb")).to_contain_text("last fetch: not yet")
        expect(body).to_be_hidden()
        self.page.keyboard.press("Escape")
        expect(remote.locator(".rpb")).to_be_hidden()
        self.pop("commit").locator("summary").click()
        expect(self.pop("commit").locator(".rpb")).to_contain_text("Author: E2E <e2e@example.com>")
        expect(self.pop("commit").locator(".rpb")).to_contain_text("add mine.txt")
        self.page.locator("header").click(position={"x": 5, "y": 5})  # a click outside closes it
        expect(self.pop("commit").locator(".rpb")).to_be_hidden()
        self.pop("branch").locator("summary").click()
        expect(self.pop("branch").locator(".rpb")).to_contain_text("main")
        expect(self.pop("branch").locator(".rpb")).to_contain_text("upstream origin/main")
        expect(self.pop("branch").locator(".rpb")).to_contain_text(str(self.repo))
        self.pop("branch").locator("summary").click()
        expect(self.pop("branch").locator(".rpb")).to_be_hidden()

    def test_stays_open_on_redraw(self) -> None:
        self.pop("changes").locator("summary").click()
        commit(self.repo, "more.txt")  # git's files change: the next poll (5 s) draws the row again
        expect(self.row().locator(".badge.warn", has_text="ahead")).to_have_text("↑ 2 ahead", timeout=12000)
        expect(self.pop("changes").locator(".rpb")).to_be_visible()
        expect(self.pop("remote").locator(".rpb")).to_be_hidden()


class NoUpstreamTest(RepoTest):
    """A branch that tracks nothing."""

    def prepare(self) -> None:
        git(self.repo, "switch", "-q", "-c", "solo")

    def test_badge(self) -> None:
        row = self.row()
        expect(row.locator(".badge.dim")).to_have_text("no upstream")
        expect(row.locator("select.branch")).to_have_value("solo")


class BranchTest(RepoTest):
    """The branch dropdown: switch to a remote-only branch, then back; uncommitted changes block a switch."""

    def prepare(self) -> None:
        git(self.other, "switch", "-q", "-c", "feature")
        commit(self.other, "feature.txt")
        git(self.other, "push", "-q", "-u", "origin", "feature")
        git(self.repo, "fetch", "-q")

    def test_switch(self) -> None:
        sel = self.row().locator("select.branch")
        expect(sel.locator("optgroup[label='remote only'] option")).to_have_text(
            ["origin/feature"]
        )
        sel.select_option("origin/feature")
        expect(self.page.locator("#toasts .toast.ok")).to_contain_text(
            f"{self.name}: now on feature"
        )
        expect(self.row().locator("select.branch")).to_have_value("feature")
        self.assertEqual(git(self.repo, "branch", "--show-current").strip(), "feature")
        self.row().locator("select.branch").select_option("main")
        expect(
            self.page.locator("#toasts .toast.ok", has_text="now on main")
        ).to_have_count(1)
        expect(self.row().locator("select.branch")).to_have_value("main")

    def test_blocked_by_changes(self) -> None:
        (self.repo / "README.md").write_text("edited")
        self.row().locator("select.branch").select_option("origin/feature")
        expect(self.page.locator("#toasts .toast.err")).to_contain_text(
            f"{self.name}: 1 uncommitted change(s)"
        )
        # the error does not drop the panel cache: the dropdown shows main again on the next refresh (5 s)
        expect(self.row().locator("select.branch")).to_have_value("main", timeout=12000)
        self.assertEqual(git(self.repo, "branch", "--show-current").strip(), "main")


class CodeButtonTest(RepoTest):
    """The repo's VS Code button without a container engine: an error, no editor tab."""

    def test_no_engine(self) -> None:
        self.row().locator("form[action='/code'] button").click()
        expect(self.page.locator("#toasts .toast.err")).to_contain_text(
            "VS Code: no container engine"
        )
        expect(self.page.locator(".tab[data-kind=code]")).to_have_count(0)
