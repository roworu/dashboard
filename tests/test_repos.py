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
    """Base: a project (single mode) with a repos folder holding an origin and a clone named app."""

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
        p = mock.patch.dict(core.PROJECTS, {"": self.dir}, clear=True)
        p.start()
        self.addCleanup(p.stop)
        for name, val in (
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
        self.assertEqual(repos.repos(), {"app": self.app, "b": self.home / "b"})

    def test_no_dir(self) -> None:
        shutil.rmtree(self.home)  # no repos folder: the project's own folders are its repos
        self.assertEqual(repos.repos_dir(""), self.dir)
        self.assertEqual(repos.repos(), {"seed": self.seed})

    def test_repo_dir(self) -> None:
        self.assertEqual(repos.repo_dir("app"), self.app)
        self.assertIsNone(repos.repo_dir(""))
        self.assertIsNone(repos.repo_dir("nope"))
        self.assertIsNone(repos.repo_dir("../repos/app"))

    def test_projects(self) -> None:
        other = self.dir / "other"
        (other / "repos").mkdir(parents=True)
        git(other / "repos", "init", "-q", "app")
        with mock.patch.dict(core.PROJECTS, {"p": self.dir, "q": other}, clear=True):
            self.assertEqual(repos.repos(), {"p/app": self.app, "q/app": other / "repos" / "app"})
            self.assertEqual(repos.repo_dir("q/app"), other / "repos" / "app")
            self.assertEqual(repos.repo_dir("app"), self.app)  # a bare name (a GitHub repo): the first project's clone
            self.assertIsNone(repos.repo_dir("q/nope"))
            self.assertIsNone(repos.repo_dir("x/app"))
            r = repos.repo_row(other / "repos" / "app", "q/app")
            self.assertEqual((r["name"], r["project"], r["folder"]), ("q/app", "q", "app"))

    def test_target(self) -> None:
        t = core.target("repo", "app")
        self.assertEqual((t.cwd, t.title), (self.app, "app"))
        with self.assertRaisesRegex(ValueError, "unknown repo"):
            repos.repo_target("nope")


class WebUrlTest(unittest.TestCase):
    """web_url: a remote as a browser URL."""

    def test_web_url(self) -> None:
        for remote, url in [("git@github.com:o/r.git", "https://github.com/o/r"), ("https://github.com/o/r.git\n", "https://github.com/o/r"),
                            ("https://tok@github.com/o/r/", "https://github.com/o/r"), ("ssh://git@gl.x:2222/g/r.git", "https://gl.x/g/r"),
                            ("/local/path", ""), ("", ""), ("error: No such remote 'origin'", "")]:
            self.assertEqual(repos.web_url(remote), url, remote)


class RowTest(GitCase):
    """One repo row."""

    def test_up_to_date(self) -> None:
        r = repos.repo_row(self.app)
        self.assertEqual(r["lvl"], "ok")
        self.assertEqual((r["name"], r["project"], r["folder"], r["path"], r["head"], r["upstream"]), ("app", "", "app", str(self.app), "main", "origin/main"))
        self.assertEqual(r["oid"], git(self.app, "rev-parse", "HEAD"))
        self.assertEqual((r["ahead"], r["behind"], r["tracking"], r["fetch"]), (0, 0, True, None))
        self.assertEqual(r["branch"], "main")
        self.assertEqual((r["commit"]["subj"], r["commit"]["who"]), ("add a.txt", "Ann"))
        self.assertEqual((r["staged"], r["unstaged"], r["untracked"], r["conflicts"], r["stash"]), ([], [], [], [], 0))

    def test_behind(self) -> None:
        self.push_new("b.txt")
        git(self.app, "fetch", "-q")
        r = repos.repo_row(self.app)
        self.assertEqual((r["lvl"], r["behind"], r["outgoing"]), ("bad", 1, []))
        self.assertRegex(r["incoming"][0], r"^\w+ add b.txt · Ann, ")

    def test_ahead_dirty(self) -> None:
        commit(self.app, "c.txt")
        (self.app / "a.txt").write_text("changed")
        (self.app / "u.txt").write_text("new")
        r = repos.repo_row(self.app)
        self.assertEqual((r["lvl"], r["ahead"], r["unstaged"], r["untracked"], r["staged"]), ("warn", 1, ["M a.txt"], ["u.txt"], []))
        self.assertRegex(r["outgoing"][0], r"^\w+ add c.txt · Ann, ")

    def test_no_upstream(self) -> None:
        git(self.home, "init", "-q", "solo")
        r = repos.repo_row(self.home / "solo")
        self.assertEqual((r["lvl"], r["tracking"], r["upstream"], r["fetch"]), ("dim", False, "", None))

    def test_fetch_failed(self) -> None:
        repos._fetched[str(self.app)] = (time.time(), False, "could not read <host>")
        r = repos.repo_row(self.app)
        self.assertEqual(r["lvl"], "bad")
        self.assertEqual(r["fetch"], {"ago": "just now", "ok": False, "error": "could not read <host>"})

    def test_cached_row(self) -> None:
        with mock.patch.object(
            repos, "repo_row", side_effect=["one", "two", "three"]
        ) as r:
            self.assertEqual(repos.cached_row("app", self.app), "one")
            self.assertEqual(repos.cached_row("app", self.app), "one")
            commit(self.app, "c.txt")  # git's files change
            self.assertEqual(repos.cached_row("app", self.app), "two")
            sig, _, row = repos._rows[str(self.app)]
            repos._rows[str(self.app)] = (sig, time.time() - repos.ROW_TTL - 1, row)
            self.assertEqual(repos.cached_row("app", self.app), "three")
        self.assertEqual(r.call_count, 3)

    def test_sig_missing_files(self) -> None:
        sig = repos.git_sig(self.app)
        self.assertEqual(len(sig), len(repos.GIT_FILES) + 1)
        self.assertIn(0, sig)  # e.g. no ORIG_HEAD yet
        self.assertTrue(sig[-1])
        repos._fetched[str(self.app)] = (0, False, "")
        self.assertFalse(repos.git_sig(self.app)[-1])

    def test_more_states(self) -> None:
        (self.app / "a.txt").write_text("staged")
        git(self.app, "add", "a.txt")
        (self.app / "a.txt").write_text("staged, then edited")
        git(self.app, "stash", "-q")
        git(self.app, "stash", "apply", "-q")
        git(self.app, "add", "a.txt")
        r = repos.repo_row(self.app)
        self.assertEqual((r["lvl"], r["staged"], r["stash"]), ("warn", ["M a.txt"], 1))
        self.assertTrue(r["stashes"][0].startswith("stash@{0} WIP on main"))

    def test_stash_only(self) -> None:
        (self.app / "a.txt").write_text("wip")
        git(self.app, "stash", "-q")
        r = repos.repo_row(self.app)
        self.assertEqual((r["lvl"], r["stash"], r["unstaged"]), ("ok", 1, []))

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
        r = repos.repo_row(self.app)
        self.assertEqual((r["lvl"], r["conflicts"]), ("bad", ["a.txt", "b.txt"]))
        git(self.app, "add", "b.txt")
        self.assertEqual(repos.repo_row(self.app)["conflicts"], ["a.txt"])

    def test_detached(self) -> None:
        (self.app / "a.txt").write_text("y")
        git(self.app, "commit", "-qam", "subject line", "-m", "body <b>text</b>")
        git(self.app, "checkout", "-q", "--detach")
        oid = git(self.app, "rev-parse", "HEAD")
        r = repos.repo_row(self.app)
        self.assertEqual((r["head"], r["upstream"], r["branch"]), (f"detached at {oid[:9]}", "", ""))
        self.assertEqual(r["commit"]["subj"], "subject line")

    def test_upstream_gone(self) -> None:
        git(self.app, "switch", "-qc", "topic")
        git(self.app, "push", "-qu", "origin", "topic")
        git(self.seed, "push", "-q", str(self.origin), "--delete", "topic")
        git(self.app, "fetch", "-q", "--prune")
        r = repos.repo_row(self.app)
        self.assertEqual((r["lvl"], r["tracking"], r["upstream"]), ("dim", False, "origin/topic"))

    def test_data_and_source(self) -> None:
        git(self.home, "init", "-q", "solo")
        d = repos.repos_data()
        self.assertEqual([r["name"] for r in d["repos"]], ["app", "solo"])
        self.assertEqual(d["fetch"], {"on": False, "every": repos.FETCH_EVERY // 60, "ago": None})
        self.assertTrue(d["agent"])
        self.assertTrue(d["code"])
        with (
            mock.patch.object(repos, "agent", return_value=None),
            mock.patch.object(repos, "enabled", return_value=False),
        ):
            d = repos.SOURCES["repos"].fn({})
        self.assertEqual((d["agent"], d["code"]), (False, False))
        repos._fetched[str(self.app)] = (time.time(), True, "")
        self.assertEqual(repos.repos_data()["fetch"]["ago"], "just now")


class StateTest(GitCase):
    """git_state() parses one `git status`."""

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


class FetchTest(GitCase):
    """Background fetch and the remotes header."""

    def test_fetch_ok(self) -> None:
        self.push_new("b.txt")
        name, ok, _ = repos.fetch_repo(self.app)
        self.assertEqual((name, ok), ("app", True))
        self.assertTrue(repos._fetched[str(self.app)][1])
        self.assertEqual(repos.repo_row(self.app)["behind"], 1)

    def test_fetch_fails(self) -> None:
        git(self.app, "remote", "set-url", "origin", str(self.dir / "gone.git"))
        _, ok, out = repos.fetch_repo(self.app)
        self.assertFalse(ok)
        self.assertTrue(out)

    def test_fetch_state(self) -> None:
        repos._fetching["on"] = True
        self.assertTrue(repos.repos_data()["fetch"]["on"])
        repos._fetching["on"] = False
        repos._fetched[str(self.app)] = (time.time() - 600, True, "")
        repos._fetched["b"] = (time.time(), True, "")
        self.assertEqual(repos.repos_data()["fetch"]["ago"], "10 min ago")  # the oldest check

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
        self.assertIn(str(self.app), repos._fetched)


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
        self.assertTrue(repos._fetched[str(self.app)][1])

    def test_new_commits(self) -> None:
        self.push_new("b.txt")
        self.push_new("c.txt")
        core._data_cache["repos.repos"] = (time.time(), {})
        r = repos.git_pull("app")
        self.assertEqual(r["toast"]["kind"], "ok")
        self.assertEqual(r["toast"]["title"], "app: pulled 2 new commit(s)")
        self.assertIn("2 files changed", r["toast"]["body"])
        self.assertIn("add c.txt · Ann", r["toast"]["body"])
        self.assertNotIn("repos.repos", core._data_cache)
        self.assertTrue((self.app / "c.txt").exists())

    def test_diverged(self) -> None:
        self.push_new("b.txt")
        commit(self.app, "mine.txt")
        r = repos.git_pull("app")
        self.assertEqual(r["toast"]["kind"], "err")
        self.assertEqual(r["toast"]["title"], "app: pull failed")


class ReposDir(unittest.TestCase):
    """repos_dir: <project>/repos when that folder exists, else the project itself."""

    def test_repos_folder(self) -> None:
        self.assertEqual(repos.repos_dir(""), WS)
        d = WS / "repos"
        d.mkdir()
        self.addCleanup(shutil.rmtree, d)
        self.assertEqual(repos.repos_dir(""), d)
