import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests import WS  # noqa: F401 (harness first)
from tests.test_chat import Base

from dash.ext import chat


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


class Trees(Base):
    """Repo chats with a git worktree each, on a real repo."""

    def setUp(self) -> None:
        super().setUp()
        self.trees = Path(tempfile.mkdtemp()).resolve()
        self.repo = WS / f"wt-repo-{time.time_ns()}"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "first")
        for d in (self.trees, self.repo):
            self.addCleanup(shutil.rmtree, d, True)
        mock.patch.object(chat, "TREES", self.trees).start()

    def tab(self, worktree: bool | None, prompt: str = "") -> chat.Chat:
        return chat.CHATS[chat.start_agent("repo", self.repo.name, prompt, "claude", "", "", worktree)["chat"]]

    def branch(self, c: chat.Chat) -> str:
        return git(c.cwd, "branch", "--show-current")

    def test_a_worktree_of_its_own(self) -> None:
        c = self.tab(True)
        self.assertEqual(c.tree, str(self.repo))
        self.assertEqual(c.cwd.parent, self.trees / (c.project or ""))
        self.assertRegex(self.branch(c), r"^agent/[0-9a-f]{4}$")
        self.assertNotEqual(c.cwd, self.repo)
        self.assertEqual(self.branch(chat.Chat(0, "", self.repo, "claude", "t")), "main")  # the repo itself is not touched
        d = self.tab(True)  # another tab, another worktree and branch
        self.assertNotEqual((c.cwd, self.branch(c)), (d.cwd, self.branch(d)))

    def test_no_worktree_runs_in_the_repo(self) -> None:
        c = self.tab(False)
        self.assertEqual((c.cwd, c.tree), (self.repo, ""))

    def test_the_default_is_the_config(self) -> None:
        with mock.patch.object(chat, "CONF", {"worktrees": True}):
            self.assertTrue(self.tab(None).tree)
            self.assertEqual(self.tab(False).tree, "")  # a choice beats it
        with mock.patch.object(chat, "CONF", {}):
            self.assertEqual(self.tab(None).tree, "")
            self.assertTrue(self.tab(True).tree)

    def test_only_repo_tabs_get_one(self) -> None:
        c = chat.CHATS[chat.start_agent("root", "", "", "claude", "", "", True)["chat"]]
        self.assertEqual(c.tree, "")

    def test_a_failed_worktree_starts_no_tab(self) -> None:
        with mock.patch.object(chat, "run", return_value=(128, "fatal: nope")):
            before = set(chat.CHATS)
            r = chat.start_agent("repo", self.repo.name, "", "claude", "", "", True)
        self.assertEqual(r["toast"]["kind"], "err")
        self.assertEqual(set(chat.CHATS), before)

    def test_the_branch_is_named_after_the_first_message(self) -> None:
        c = self.tab(True)
        h = self.branch(c)[6:]
        chat.send(c, "Fix the login bug! It breaks on Safari and Firefox")
        self.assertEqual(self.branch(c), f"fix-the-login-bug-it-{h}")
        chat.send(c, "Now something else entirely")  # only the first message names it
        self.assertEqual(self.branch(c), f"fix-the-login-bug-it-{h}")

    def test_the_first_message_of_the_start_names_it(self) -> None:
        c = self.tab(True, "review the audit log")
        self.assertRegex(self.branch(c), r"^review-the-audit-log-[0-9a-f]{4}$")

    def test_a_branch_the_user_changed_stays(self) -> None:
        c = self.tab(True)
        git(c.cwd, "branch", "-m", "mine")
        chat.send(c, "hello there")
        self.assertEqual(self.branch(c), "mine")

    def test_a_taken_name_leaves_the_old_one(self) -> None:
        c = self.tab(True)
        old = self.branch(c)
        git(self.repo, "branch", f"hello-{old[6:]}")
        chat.send(c, "hello")
        self.assertEqual(self.branch(c), old)

    def test_a_message_of_only_symbols_keeps_the_name(self) -> None:
        c = self.tab(True)
        old = self.branch(c)
        chat.send(c, "???")
        self.assertEqual(self.branch(c), old)

    def test_no_worktree_no_rename(self) -> None:
        c = self.tab(False)
        chat.send(c, "hello")
        self.assertEqual(git(self.repo, "branch", "--show-current"), "main")

    def test_close_archives_the_worktree_and_keeps_branch_and_changes(self) -> None:
        c = self.tab(True, "do the thing")
        old, branch = c.cwd, self.branch(c)
        (old / "work.txt").write_text("unsaved")  # a dirty tree is kept too
        chat.close(c)
        arch = self.trees / (c.project or "") / ".archived" / old.name
        self.assertFalse(old.exists())
        self.assertEqual((arch / "work.txt").read_text(), "unsaved")
        self.assertEqual(git(arch, "branch", "--show-current"), branch)
        self.assertIn(str(arch), git(self.repo, "worktree", "list"))  # git still knows it
        self.assertIn(branch, git(self.repo, "branch"))

    def test_a_second_archive_of_the_same_name_does_not_clash(self) -> None:
        c = self.tab(True)
        taken = self.trees / (c.project or "") / ".archived" / c.cwd.name
        taken.mkdir(parents=True)
        chat.close(c)
        self.assertEqual(len(list(taken.parent.iterdir())), 2)

    def test_close_of_a_chat_with_a_missing_folder_does_not_raise(self) -> None:
        c = self.tab(True)
        shutil.rmtree(c.cwd)
        chat.close(c)

    def test_close_without_a_worktree_leaves_the_repo(self) -> None:
        c = self.tab(False)
        chat.close(c)
        self.assertTrue(self.repo.is_dir())
        self.assertFalse((self.trees / ".archived").exists())

    def test_the_worktree_is_kept_with_the_chat(self) -> None:
        c = self.tab(True)
        d = chat.json.loads(chat.file_of(c).read_text())
        self.assertEqual(d["tree"], str(self.repo))
        chat.CHATS.pop(c.id)  # a restart: the chat comes back from its file
        chat.project_open(c.project)
        self.assertEqual(chat.CHATS[c.id].tree, str(self.repo))


if __name__ == "__main__":
    unittest.main()
