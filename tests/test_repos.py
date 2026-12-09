import shutil
import subprocess
import time
import unittest
from pathlib import Path
from unittest import mock

from dash import core
from dash.ext import repos
from tests import WS


def git(cwd: Path, *args: str) -> str:
    cmd = [
        "git",
        "-c",
        "user.name=Ann",
        "-c",
        "user.email=ann@x.test",
        "-c",
        "init.defaultBranch=main",
        *args,
    ]
    return subprocess.run(
        cmd, cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


def commit(cwd: Path, name: str, text: str = "x") -> None:
    (cwd / name).write_text(text)
    git(cwd, "add", name)
    git(cwd, "commit", "-qm", f"add {name}")


class GitCase(unittest.TestCase):
    """Base: a repos folder with an origin and a clone named app."""

    def setUp(self) -> None:
        self.dir = WS / f"repos-{self.id().rsplit('.', 1)[-1]}"
        self.dir.mkdir()
        self.addCleanup(shutil.rmtree, self.dir)
        self.origin = self.dir / "origin.git"
        git(self.dir, "init", "-q", "--bare", str(self.origin))
        self.seed = self.dir / "seed"
        git(self.dir, "init", "-q", str(self.seed))
        commit(self.seed, "a.txt")
        git(self.seed, "remote", "add", "origin", str(self.origin))
        git(self.seed, "push", "-q", "origin", "main")
        self.home = self.dir / "repos"
        self.home.mkdir()
        git(self.home, "clone", "-q", str(self.origin), "app")
        self.app = self.home / "app"
        for name, val in (
            ("REPOS", self.home),
            ("_fetched", {}),
            ("_rows", {}),
            ("_fetching", {"on": False}),
        ):
            p = mock.patch.object(repos, name, val)
            p.start()
            self.addCleanup(p.stop)

    def push_new(self, name: str) -> None:
        commit(self.seed, name)
        git(self.seed, "push", "-q", "origin", "main")


class ListTest(GitCase):
    """Finding repos."""

    def test_repos(self) -> None:
        (self.home / "plain").mkdir()
        git(self.home, "init", "-q", "b")
        self.assertEqual([p.name for p in repos.repos()], ["app", "b"])

    def test_no_dir(self) -> None:
        with mock.patch.object(repos, "REPOS", self.dir / "none"):
            self.assertEqual(repos.repos(), [])

    def test_repo_dir(self) -> None:
        self.assertEqual(repos.repo_dir("app"), self.app)
        self.assertIsNone(repos.repo_dir(""))
        self.assertIsNone(repos.repo_dir("nope"))
        self.assertIsNone(repos.repo_dir("../repos/app"))

    def test_target(self) -> None:
        t = core.target("repo", "app")
        self.assertEqual((t.cwd, t.title), (self.app, "app"))
        with self.assertRaisesRegex(ValueError, "unknown repo"):
            repos.repo_target("nope")


class BranchTest(GitCase):
    """Branches and the branch dropdown."""

    def setUp(self) -> None:
        super().setUp()
        git(self.seed, "switch", "-qc", "feature")
        commit(self.seed, "f.txt")
        git(self.seed, "push", "-q", "origin", "feature")
        git(self.app, "fetch", "-q")
        git(self.app, "branch", "local-only")

    def test_branches(self) -> None:
        cur, local, remote = repos.branches(self.app)
        self.assertEqual(cur, "main")
        self.assertEqual(sorted(local), ["local-only", "main"])
        self.assertEqual(remote, ["origin/feature"])

    def test_select(self) -> None:
        out = repos.branch_select(self.app)
        self.assertIn("data-repo='app'", out)
        self.assertIn("<option selected>main</option>", out)
        self.assertIn(
            "<optgroup label='remote only'><option>origin/feature</option>", out
        )
        self.assertNotIn("detached", out)

    def test_select_detached_no_remote(self) -> None:
        git(self.app, "checkout", "-q", "--detach")
        with mock.patch.object(repos, "branches", return_value=("", ["main"], [])):
            out = repos.branch_select(self.app)
        self.assertIn("(detached)", out)
        self.assertNotIn("remote only", out)

    def test_checkout_local(self) -> None:
        r = repos.POST["/checkout"]({"repo": "app", "branch": "local-only"})
        self.assertEqual(r["toast"]["kind"], "ok")
        self.assertIn("now on local-only", r["toast"]["title"])
        self.assertEqual(git(self.app, "branch", "--show-current"), "local-only")

    def test_checkout_remote(self) -> None:
        r = repos.git_checkout("app", "origin/feature")
        self.assertEqual(r["toast"]["kind"], "ok")
        self.assertEqual(git(self.app, "branch", "--show-current"), "feature")
        self.assertEqual(
            git(self.app, "rev-parse", "--abbrev-ref", "@{u}"), "origin/feature"
        )

    def test_checkout_same(self) -> None:
        self.assertEqual(
            repos.git_checkout("app", "main")["toast"]["title"], "app: already on main"
        )

    def test_checkout_unknown(self) -> None:
        self.assertIn(
            "unknown branch", repos.git_checkout("app", "zzz")["toast"]["title"]
        )
        self.assertEqual(
            repos.git_checkout("nope", "main")["toast"]["title"], "unknown repo: nope"
        )

    def test_checkout_dirty(self) -> None:
        (self.app / "a.txt").write_text("changed")
        r = repos.git_checkout("app", "local-only")
        self.assertEqual(r["toast"]["title"], "app: 1 uncommitted change(s)")
        self.assertEqual(git(self.app, "branch", "--show-current"), "main")

    def test_checkout_untracked_ok(self) -> None:
        (self.app / "new.txt").write_text("x")
        self.assertEqual(repos.git_checkout("app", "local-only")["toast"]["kind"], "ok")

    def test_checkout_fails(self) -> None:
        real = repos.run

        def run(cmd: list[str], cwd=None, timeout: int = 60) -> tuple[int, str]:
            return (
                (1, "fatal: boom")
                if cmd[:2] == ["git", "switch"]
                else real(cmd, cwd, timeout)
            )

        with mock.patch.object(repos, "run", run):
            r = repos.git_checkout("app", "local-only")
        self.assertEqual(r["toast"]["title"], "app: switch failed")
        self.assertEqual(r["toast"]["body"], "fatal: boom")


class RowTest(GitCase):
    """One repo row."""

    def test_up_to_date(self) -> None:
        out = repos.repo_row(self.app)
        self.assertIn("class=r-ok", out)
        self.assertIn("✓ up to date", out)
        self.assertIn("add a.txt", out)
        self.assertIn("data-k='app:branch'><summary><b class=rn>app</b>", out)
        self.assertIn("<pre>main\nHEAD ", out)
        self.assertIn(f"<h5>Folder</h5><pre>{self.app}</pre>", out)
        self.assertIn("data-k='app:commit'", out)
        self.assertIn("Author: Ann &lt;ann@x.test&gt;", out)
        self.assertNotIn("data-k='app:changes'", out)
        self.assertIn("· Ann ·", out)
        self.assertNotIn("action=/pull", out)
        self.assertIn("action=/agent", out)
        self.assertIn("action=/code", out)

    def test_behind(self) -> None:
        self.push_new("b.txt")
        git(self.app, "fetch", "-q")
        out = repos.repo_row(self.app)
        self.assertIn("class=r-bad", out)
        self.assertIn("↓ 1 behind", out)
        self.assertIn("<h5>Incoming (1)</h5><pre>", out)
        self.assertIn("add b.txt · Ann", out)
        self.assertNotIn("Outgoing", out)
        self.assertIn("action=/pull", out)

    def test_ahead_dirty(self) -> None:
        commit(self.app, "c.txt")
        (self.app / "a.txt").write_text("changed")
        (self.app / "u.txt").write_text("new")
        out = repos.repo_row(self.app)
        self.assertIn("class=r-warn", out)
        self.assertIn("↑ 1 ahead", out)
        self.assertIn("● 1 modified", out)
        self.assertIn("? 1 untracked", out)
        self.assertIn("<h5>Modified (1)</h5><pre>M a.txt</pre><h5>Untracked (1)</h5><pre>u.txt</pre>", out)
        self.assertIn("<h5>Outgoing (1)</h5><pre>", out)
        self.assertIn("add c.txt · Ann", out)
        self.assertNotIn("staged", out)
        self.assertNotIn("up to date", out)

    def test_no_upstream(self) -> None:
        git(self.home, "init", "-q", "solo")
        out = repos.repo_row(self.home / "solo")
        self.assertIn("class=r-dim", out)
        self.assertIn("no upstream", out)
        self.assertIn("none: this branch tracks nothing", out)
        self.assertIn("last fetch: not yet", out)

    def test_fetch_failed(self) -> None:
        repos._fetched["app"] = (time.time(), False, "could not read <host>")
        out = repos.repo_row(self.app)
        self.assertIn("class=r-bad", out)
        self.assertIn("<span class='badge bad'>fetch failed</span>", out)
        self.assertIn("<h5>Fetch error</h5><pre>could not read &lt;host&gt;</pre>", out)
        self.assertIn("last fetch: just now", out)

    def test_no_buttons(self) -> None:
        with (
            mock.patch.object(repos, "agent", return_value=None),
            mock.patch.object(repos, "enabled", return_value=False),
        ):
            self.assertIn("<td class=acts></td>", repos.repo_row(self.app))

    def test_cached_row(self) -> None:
        with mock.patch.object(
            repos, "repo_row", side_effect=["one", "two", "three"]
        ) as r:
            self.assertEqual(repos.cached_row(self.app), "one")
            self.assertEqual(repos.cached_row(self.app), "one")
            commit(self.app, "c.txt")  # git's files change
            self.assertEqual(repos.cached_row(self.app), "two")
            sig, _, html = repos._rows["app"]
            repos._rows["app"] = (sig, time.time() - repos.ROW_TTL - 1, html)
            self.assertEqual(repos.cached_row(self.app), "three")
        self.assertEqual(r.call_count, 3)

    def test_sig_missing_files(self) -> None:
        sig = repos.git_sig(self.app)
        self.assertEqual(len(sig), len(repos.GIT_FILES) + 1)
        self.assertIn(0, sig)  # e.g. no ORIG_HEAD yet
        self.assertTrue(sig[-1])
        repos._fetched["app"] = (0, False, "")
        self.assertFalse(repos.git_sig(self.app)[-1])

    def test_more_states(self) -> None:
        (self.app / "a.txt").write_text("staged")
        git(self.app, "add", "a.txt")
        (self.app / "a.txt").write_text("staged, then edited")
        git(self.app, "stash", "-q")
        git(self.app, "stash", "apply", "-q")
        git(self.app, "add", "a.txt")
        out = repos.repo_row(self.app)
        self.assertIn("class=r-warn", out)
        self.assertIn("+ 1 staged", out)
        self.assertIn("≡ 1 stashed", out)
        self.assertIn("<h5>Stashes (1)</h5><pre>stash@{0} WIP on main", out)
        self.assertIn("✓ up to date", out)

    def test_stash_only(self) -> None:
        (self.app / "a.txt").write_text("wip")
        git(self.app, "stash", "-q")
        out = repos.repo_row(self.app)
        self.assertIn("class=r-ok", out)
        self.assertIn("≡ 1 stashed", out)
        self.assertNotIn("modified", out)

    def test_conflicts(self) -> None:
        git(self.app, "switch", "-qc", "side")
        commit(self.app, "a.txt", "side")
        git(self.app, "switch", "-q", "main")
        commit(self.app, "a.txt", "main")
        commit(self.app, "b.txt", "main")
        git(self.app, "switch", "-q", "side")
        commit(self.app, "b.txt", "side")
        with self.assertRaises(subprocess.CalledProcessError):
            git(self.app, "merge", "-q", "main")
        out = repos.repo_row(self.app)
        self.assertIn("class=r-bad", out)
        self.assertIn("⚠ 2 conflicts", out)
        self.assertIn("<h5>Conflicts (2)</h5><pre>a.txt\nb.txt</pre>", out)
        git(self.app, "add", "b.txt")
        self.assertIn("⚠ 1 conflict<", repos.repo_row(self.app))

    def test_detached_and_body(self) -> None:
        (self.app / "a.txt").write_text("y")
        git(self.app, "commit", "-qam", "subject line", "-m", "body <b>text</b>")
        git(self.app, "checkout", "-q", "--detach")
        oid = git(self.app, "rev-parse", "HEAD")
        out = repos.repo_row(self.app)
        self.assertIn(f"<pre>detached at {oid[:9]}\nHEAD {oid}\nupstream none</pre>", out)
        self.assertIn("subject line\n\nbody &lt;b&gt;text&lt;/b&gt;</pre>", out)

    def test_upstream_gone(self) -> None:
        git(self.app, "switch", "-qc", "topic")
        git(self.app, "push", "-qu", "origin", "topic")
        git(self.seed, "push", "-q", str(self.origin), "--delete", "topic")
        git(self.app, "fetch", "-q", "--prune")
        out = repos.repo_row(self.app)
        self.assertIn("class=r-dim", out)
        self.assertIn("upstream gone", out)
        self.assertIn("<h5>Upstream</h5><pre>origin/topic</pre>", out)

    def test_html_and_source(self) -> None:
        git(self.home, "init", "-q", "solo")
        out = repos.repos_html()
        self.assertTrue(out.startswith("<table class=repos>"))
        self.assertLess(out.index(">app<"), out.index(">solo<"))
        d = repos.SOURCES["repos"].fn({})
        self.assertIn("remotes not checked yet", d["act"])


class StateTest(GitCase):
    """git_state() parses one `git status`; popups and their sections."""

    def test_files(self) -> None:
        commit(self.app, "old name.txt")
        git(self.app, "mv", "old name.txt", "new name.txt")
        (self.app / "a.txt").write_text("changed")
        (self.app / "dir" / "sub").mkdir(parents=True)
        for p in ("dir/x.txt", "dir/sub/y.txt"):
            (self.app / p).write_text("n")
        s = repos.git_state(self.app)
        self.assertEqual(s["head"], "main")
        self.assertEqual(s["oid"], git(self.app, "rev-parse", "HEAD"))
        self.assertEqual(s["upstream"], "origin/main")
        self.assertEqual(s["ab"], (1, 0))
        self.assertEqual(s["stash"], 0)
        self.assertEqual(s["staged"], ["R new name.txt"])
        self.assertEqual(s["unstaged"], ["M a.txt"])
        self.assertEqual(s["untracked"], ["dir/sub/y.txt", "dir/x.txt"])  # each file, not "dir/"
        self.assertEqual(s["conflicts"], [])

    def test_not_a_repo(self) -> None:
        s = repos.git_state(self.dir)
        self.assertEqual((s["head"], s["ab"], s["staged"], s["untracked"]), ("", None, [], []))

    def test_section_cap(self) -> None:
        with mock.patch.object(repos, "FILES_SHOWN", 2):
            self.assertEqual(
                repos.section("Files <x>", ["a", "b", "c<"]),
                "<h5>Files &lt;x&gt; (3)</h5><pre>a\nb\n… and 1 more</pre>",
            )
            self.assertEqual(repos.section("F", ["a<"]), "<h5>F (1)</h5><pre>a&lt;</pre>")

    def test_popup(self) -> None:
        self.assertEqual(
            repos.popup("a'b", "<b>s</b>", "body", "x"),
            "<details class='rpop x' data-k='a&#x27;b'><summary><b>s</b></summary><div class=rpb>body</div></details>",
        )
        self.assertIn("<details class='rpop' data-k", repos.popup("k", "s", "b"))


class FetchTest(GitCase):
    """Background fetch and the remotes header."""

    def test_fetch_ok(self) -> None:
        self.push_new("b.txt")
        name, ok, _ = repos.fetch_repo(self.app)
        self.assertEqual((name, ok), ("app", True))
        self.assertTrue(repos._fetched["app"][1])
        self.assertIn("↓ 1 behind", repos.repo_row(self.app))

    def test_fetch_fails(self) -> None:
        git(self.app, "remote", "set-url", "origin", str(self.dir / "gone.git"))
        _, ok, out = repos.fetch_repo(self.app)
        self.assertFalse(ok)
        self.assertTrue(out)

    def test_act(self) -> None:
        self.assertIn("not checked yet", repos.remotes_act())
        repos._fetching["on"] = True
        self.assertIn("checking remotes", repos.remotes_act())
        repos._fetching["on"] = False
        repos._fetched["app"] = (time.time() - 600, True, "")
        repos._fetched["b"] = (time.time(), True, "")
        self.assertIn("remotes checked 10 min ago", repos.remotes_act())

    def test_loop_one_round(self) -> None:
        seen = []

        def sleep(sec: float) -> None:
            seen.append((sec, dict(repos._fetching)))
            raise StopIteration

        with (
            mock.patch.object(repos.time, "sleep", sleep),
            self.assertRaises(StopIteration),
        ):
            repos.fetch_loop()
        self.assertEqual(seen, [(repos.FETCH_EVERY, {"on": False})])
        self.assertIn("app", repos._fetched)


class PullTest(GitCase):
    """Fast-forward pull."""

    def setUp(self) -> None:
        super().setUp()
        self.addCleanup(core._data_cache.clear)

    def test_unknown(self) -> None:
        self.assertEqual(
            repos.POST["/pull"]({"repo": "nope"})["toast"]["title"],
            "unknown repo: nope",
        )

    def test_up_to_date(self) -> None:
        r = repos.git_pull("app")
        self.assertEqual(r["toast"]["title"], "app: already up to date")
        self.assertTrue(r["reload"])
        self.assertTrue(repos._fetched["app"][1])

    def test_new_commits(self) -> None:
        self.push_new("b.txt")
        self.push_new("c.txt")
        core._data_cache["repos.repos{}"] = (time.time(), {})
        r = repos.git_pull("app")
        self.assertEqual(r["toast"]["kind"], "ok")
        self.assertEqual(r["toast"]["title"], "app: pulled 2 new commit(s)")
        self.assertIn("2 files changed", r["toast"]["body"])
        self.assertIn("add c.txt · Ann", r["toast"]["body"])
        self.assertNotIn("repos.repos{}", core._data_cache)
        self.assertTrue((self.app / "c.txt").exists())

    def test_diverged(self) -> None:
        self.push_new("b.txt")
        commit(self.app, "mine.txt")
        r = repos.git_pull("app")
        self.assertEqual(r["toast"]["kind"], "err")
        self.assertEqual(r["toast"]["title"], "app: pull failed")


class ReposDir(unittest.TestCase):
    """REPOS is <workspace>/repos when that folder exists, else the workspace itself."""

    def test_repos_folder(self) -> None:
        import importlib.util

        d = WS / "repos"
        d.mkdir()
        self.addCleanup(shutil.rmtree, d)
        spec = importlib.util.spec_from_file_location("repos_copy", repos.__file__)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)  # a fresh copy: the module reads the folder on import
        self.assertEqual(m.REPOS, d)
