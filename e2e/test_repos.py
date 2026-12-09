import json
import re
import shutil
import subprocess
import uuid
from pathlib import Path

from e2e import TMP, WS, PageTest, expect, write
from e2e.own import Dash, OwnPageTest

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
    """Repos view on real git repos in the workspace (it lists the workspace folders): state, pull, VS Code button."""

    def setUp(self) -> None:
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
        super().setUp()

    def show(self):
        """The Repos view, fresh; return this repo's row."""
        self.page.click("#bar a[data-v=repos]")
        self.page.click(
            "#bar [data-refresh]"
        )  # skip the server's cache, which may predate this repo
        return self.page.locator(
            "#view .row", has=self.page.locator(f"b.name:text-is('{self.name}')")
        )

    def test_clean_then_pull(self) -> None:
        """A clean clone is up to date; new commits on the origin show as behind and Pull brings them in."""
        row = self.show()
        expect(row.locator(".badge.ok")).to_have_text("✓ clean, up to date")
        expect(row.locator(".dot")).to_have_class("dot ok")
        expect(row.locator(".chip")).to_have_text("main")
        expect(row.locator(".sub")).to_contain_text("add README.md")
        expect(row.locator("button[data-post='/pull']")).to_have_count(0)
        commit(self.other, "new.txt")
        git(self.other, "push", "-q")
        git(
            self.repo, "fetch", "-q"
        )  # what the background fetch does every few minutes
        row = self.show()
        expect(row.locator(".badge.bad")).to_have_text("↓ 1 behind")
        expect(row.locator(".badge.bad")).to_have_attribute("title", re.compile(r"\badd new\.txt\b"))
        row.locator("button[data-post='/pull']").click()
        expect(self.page.locator("#msg")).to_contain_text(
            f"{self.name}: pulled 1 new commit(s)"
        )
        expect(row.locator(".badge.ok")).to_have_text("✓ clean, up to date")
        self.assertTrue((self.repo / "new.txt").exists())

    def test_local_changes(self) -> None:
        commit(self.repo, "mine.txt")
        (self.repo / "draft.txt").write_text("wip")
        (self.repo / "notes").mkdir()  # an untracked folder counts each file in it
        for n in ("a.md", "b.md"):
            (self.repo / "notes" / n).write_text("n")
        (self.repo / "README.md").write_text("edited")
        (self.repo / "staged.txt").write_text("s")
        git(self.repo, "add", "staged.txt")
        row = self.show()
        expect(row.locator(".badge", has_text="ahead")).to_have_text("↑ 1 ahead")
        expect(row.locator(".badge", has_text="untracked")).to_have_text(
            "? 3 untracked"
        )
        expect(row.locator(".badge", has_text="untracked")).to_have_attribute(
            "title", "draft.txt\nnotes/a.md\nnotes/b.md"
        )
        expect(row.locator(".badge", has_text="staged")).to_have_text("+ 1 staged")
        expect(row.locator(".badge", has_text="modified")).to_have_text("● 1 modified")
        expect(row.locator(".dot")).to_have_class("dot warn")

    def test_no_upstream(self) -> None:
        git(self.repo, "switch", "-q", "-c", "solo")
        row = self.show()
        expect(row.locator(".badge.dim")).to_have_text("no upstream")
        expect(row.locator(".chip")).to_have_text("solo")

    def test_code_button_no_engine(self) -> None:
        self.show().locator("button[data-post='/code']").click()
        expect(self.page.locator("#msg.err")).to_contain_text(
            "VS Code: no container engine"
        )
        expect(self.page.locator("#tabs a.tab[data-v^='code:']")).to_have_count(0)


class RemoteRepoTest(OwnPageTest):
    """Repos under repos/ with the background fetch every second: fetch failed, a pull that fails; no agent or VS Code buttons."""

    @classmethod
    def setUpClass(cls) -> None:
        def repos(d: Dash) -> None:
            r = d.ws / "repos"
            g = ["git", *GIT_ID, "-c", "init.defaultBranch=main"]
            run = lambda *a: subprocess.run([*g, *a], check=True, capture_output=True)
            origin, seed = d.root / "origin.git", d.root / "seed"
            run("init", "-q", "--bare", str(origin))
            run("clone", "-q", str(origin), str(seed))
            write(seed / "a.txt", "1\n")
            run("-C", str(seed), "add", ".")
            run("-C", str(seed), "commit", "-qm", "one")
            run("-C", str(seed), "push", "-q", "origin", "main")
            for name in ("gone", "split", "fresh"):
                run("clone", "-q", str(origin), str(r / name))
            run(
                "-C",
                str(r / "gone"),
                "remote",
                "set-url",
                "origin",
                str(d.root / "missing.git"),
            )
            # split: a local commit and a new remote one: behind, but a fast-forward pull fails
            write(r / "split" / "a.txt", "local\n")
            run("-C", str(r / "split"), "commit", "-qam", "local")
            write(seed / "a.txt", "remote\n")
            run("-C", str(seed), "commit", "-qam", "two")
            run("-C", str(seed), "push", "-q")

        cls.dash = Dash(
            "repos",
            f"extensions = {json.dumps(['work', 'repos', 'links'])}\n[repos]\nfetch_every = 1\n",
            setup=repos,
        )

    def row(self, name: str):
        return self.page.locator(
            "#view .row", has=self.page.locator(f"b.name:text-is('{name}')")
        )

    def test_fetch_and_pull(self) -> None:
        expect(self.row("gone").locator(".badge.bad")).to_have_text(
            "fetch failed", timeout=15000
        )
        expect(self.row("gone").locator(".dot")).to_have_class("dot bad")
        expect(self.page.locator("#view .vh")).to_contain_text("remotes checked")
        expect(
            self.row("fresh").locator("button[data-post='/agent'], button[data-post='/code']")
        ).to_have_count(0)  # no agent, no VS Code
        row = self.row("split")
        expect(row.locator(".badge.bad")).to_have_text("↓ 1 behind", timeout=15000)
        expect(row.locator(".badge.warn", has_text="ahead")).to_have_text("↑ 1 ahead")
        row.locator("button[data-post='/pull']").click()
        expect(self.page.locator("#msg.err")).to_contain_text("split: pull failed")
        self.assertEqual(
            self.post("/pull", {"repo": "nope"})["toast"]["title"], "unknown repo: nope"
        )
        self.assertEqual(
            self.post("/pull", {"repo": "fresh"})["toast"]["title"],
            "fresh: pulled 1 new commit(s)",
        )  # cloned before the origin's second commit
        self.assertEqual(
            self.post("/pull", {"repo": "fresh"})["toast"]["title"],
            "fresh: already up to date",
        )
