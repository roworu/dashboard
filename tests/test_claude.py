import json
import os
import shutil
import signal
import subprocess
import time
import unittest
from pathlib import Path
from unittest import mock

from dash import core
from dash.ext import claude
from tests import HOME


class AgentDef(unittest.TestCase):
    """Claude's Agent definition and screen patterns."""

    def test_cmd(self) -> None:
        a = claude.AGENT
        self.assertEqual(a.cmd("t", ""), ["claude"])
        self.assertEqual(a.cmd("t", "do"), ["claude", "do"])
        self.assertEqual(a.rules, ("--append-system-prompt-file", "{}"))
        self.assertIs(core.AGENTS["claude"], a)

    def test_args(self) -> None:
        with mock.patch.dict(claude.CONF, {"args": ["--model", "x"]}):
            self.assertEqual(
                claude.AGENT.cmd("t", ""), ["claude", "--model", "x"]
            )

    def test_patterns(self) -> None:
        import re

        a = claude.AGENT
        self.assertTrue(
            re.search(a.busy, "✻ Working… (19s · ↓ 1.2k tokens)", re.MULTILINE)
        )
        self.assertFalse(re.search(a.busy, '  34 +  echo "✻ Thinking… (1s · esc to interrupt)"', re.MULTILINE))
        self.assertFalse(re.search(a.ask, '  35 +  echo "Do you want to proceed?"', re.MULTILINE))
        self.assertTrue(
            re.search(a.ask, "Do you want to make this edit?", re.MULTILINE)
        )
        self.assertTrue(re.search(a.ask, "x\n ❯ 1. Yes", re.MULTILINE))
        self.assertFalse(re.search(a.ask, "> 1. no", re.MULTILINE))
        self.assertTrue(
            re.search(a.shells, "bash -c source /home/u/.claude/shell-snapshots/a.sh")
        )


class Mcp(unittest.TestCase):
    """mcp_servers parses `claude mcp list`."""

    def test_list(self) -> None:
        raw = (
            "Checking MCP server health...\n"
            "claude.ai Slack: https://x - ✓ Connected\n"
            "local: srv - ✗ Failed to connect\n"
            "pw: npx -y @playwright/mcp - ! Needs authentication"
        )
        with mock.patch.object(claude, "run", return_value=(0, raw)) as run:
            out = claude.mcp_servers()
        self.assertEqual(run.call_args[0][0], ["claude", "mcp", "list"])
        self.assertEqual(
            out,
            [
                {"name": "Slack", "st": "ok", "detail": "Connected", "where": "claude.ai"},
                {"name": "local", "st": "bad", "detail": "Failed to connect", "where": "srv"},
                {"name": "pw", "st": "auth", "detail": "Needs authentication", "where": "npx -y @playwright/mcp"},
            ],
        )
        self.assertIs(claude.AGENT.mcp, claude.mcp_servers)

    def test_none(self) -> None:
        raw = "No MCP servers configured. Use `claude mcp add` to add a server."
        with mock.patch.object(claude, "run", return_value=(0, raw)):
            self.assertEqual(claude.mcp_servers(), [])

    def test_error(self) -> None:
        with mock.patch.object(claude, "run", return_value=(1, "claude: not found")):
            self.assertEqual(claude.mcp_servers(), "claude: not found")

class Helpers(unittest.TestCase):
    """secs, proc_cwd and dash_panes."""

    def test_secs(self) -> None:
        self.assertEqual(claude.secs("05"), 5)
        self.assertEqual(claude.secs("01:05"), 65)
        self.assertEqual(claude.secs("02:01:05"), 7265)
        self.assertEqual(claude.secs("3-02:01:05"), 3 * 86400 + 7265)

    @unittest.skipUnless(os.path.exists("/proc/self/cwd"), "needs /proc")
    def test_proc_cwd_linux(self) -> None:
        with mock.patch.object(claude.sys, "platform", "linux"):
            out = claude.proc_cwd([os.getpid(), 99999999])
        self.assertEqual(out, {os.getpid(): os.getcwd()})

    def test_proc_cwd_mac(self) -> None:
        raw = "p12\nfcwd\nn/Users/a/x\np34\nfcwd\nn/tmp/y z\n"
        with (
            mock.patch.object(claude.sys, "platform", "darwin"),
            mock.patch.object(claude, "run", return_value=(0, raw)) as run,
        ):
            out = claude.proc_cwd([12, 34])
        self.assertEqual(out, {12: "/Users/a/x", 34: "/tmp/y z"})
        self.assertIn("12,34", run.call_args[0][0])

    def test_dash_panes(self) -> None:
        d = HOME / "tmuxdir"
        d.mkdir()
        self.addCleanup(shutil.rmtree, d)
        (d / "default").touch()
        (d / "dashboard-x").touch()
        outs = {
            "default": "100 \n101 ",
            "dashboard-x": "200 claude\n201 shell\nbad line\n",
        }
        with (
            mock.patch.object(claude, "TMUX_DIR", d),
            mock.patch.object(
                claude,
                "run",
                side_effect=lambda cmd, timeout: (0, outs[Path(cmd[2]).name]),
            ),
        ):
            self.assertEqual(claude.dash_panes(), {200, 201})


class Titles(unittest.TestCase):
    """session_title / session_retitle: a tab's chat file found by the agent's pid."""

    def setUp(self) -> None:
        root = HOME / "titles"
        self.addCleanup(shutil.rmtree, root, True)
        (root / "sessions").mkdir(parents=True)
        (root / "projects" / "-w").mkdir(parents=True)
        (root / "sessions" / "7.json").write_text(json.dumps({"pid": 7, "sessionId": "s1"}))
        self.chat = root / "projects" / "-w" / "s1.jsonl"
        for k, v in (("SESSIONS_DIR", root / "sessions"), ("CHATS_DIR", root / "projects"), ("_chat_files", {}), ("_titles", {})):
            p = mock.patch.object(claude, k, v)
            p.start()
            self.addCleanup(p.stop)

    def lines(self, *ds: dict, end: str = "\n") -> None:
        with self.chat.open("a") as f:
            f.write("\n".join(json.dumps(d, separators=(",", ":")) for d in ds) + end)

    def test_title(self) -> None:
        self.assertEqual(claude.session_title("8"), "")  # no session file
        self.assertEqual(claude.session_title("7"), "")  # no chat file yet
        self.lines({"type": "user", "message": {"content": "hi"}, "cwd": "/w"})
        self.assertEqual(claude.session_title("7"), "")
        self.lines({"type": "ai-title", "aiTitle": "Fix the bar"})
        self.assertEqual(claude.session_title("7"), "Fix the bar")
        self.lines({"type": "custom-title", "customTitle": "mine"}, end="")  # a line still being written
        self.assertEqual(claude.session_title("7"), "Fix the bar")
        with self.chat.open("a") as f:
            f.write("\n")  # the line ends
        self.assertEqual(claude.session_title("7"), "mine")  # a /rename wins
        self.lines({"type": "ai-title", "aiTitle": "Other"})
        self.assertEqual(claude.session_title("7"), "mine")

    def test_retitle(self) -> None:
        self.assertEqual(claude.session_retitle("7"), "")  # no chat
        self.lines({"type": "user", "message": {"content": "fix the tab bar"}, "cwd": "/w"})
        with mock.patch.object(claude, "run", return_value=(0, "a warning\n\"Tab bar fix\"\n")) as r:
            self.assertEqual(claude.session_retitle("7"), "Tab bar fix")
        cmd = r.call_args[0][0]
        self.assertEqual(cmd[:4], ["claude", "-p", "--model", "haiku"])
        self.assertIn("fix the tab bar", cmd[-1])
        with mock.patch.object(claude, "run", return_value=(1, "error")):
            self.assertEqual(claude.session_retitle("7"), "")


class Outside(unittest.TestCase):
    """outside(): agent sessions running in other terminals."""

    def setUp(self) -> None:
        self.dir = HOME / ".claude" / "sessions"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.addCleanup(shutil.rmtree, self.dir)
        self.assertEqual(claude.SESSIONS_DIR, self.dir)
        claude.MOVED.clear()
        self.addCleanup(claude.MOVED.clear)

    def write(self, name: str, d: object) -> None:
        (self.dir / name).write_text(d if isinstance(d, str) else json.dumps(d))

    def run_with(
        self, ps: str, panes: set[int] = frozenset(), cwds: dict | None = None
    ) -> list[dict]:
        with (
            mock.patch.object(claude, "run", return_value=(0, ps)),
            mock.patch.object(claude, "dash_panes", return_value=set(panes)),
            mock.patch.object(claude, "proc_cwd", return_value=cwds or {}) as pc,
        ):
            self.pc = pc
            return claude.outside()

    def test_claude_session(self) -> None:
        self.write(
            "100.json",
            {
                "pid": 100,
                "kind": "interactive",
                "sessionId": "abcdef123456",
                "cwd": "/w",
                "startedAt": 1000_000,
                "updatedAt": 2000_000,
                "status": "busy",
            },
        )
        self.write(
            "101.json",
            {
                "pid": 101,
                "kind": "interactive",
                "sessionId": "s2",
                "name": "named",
                "startedAt": 5000,
            },
        )
        self.write(
            "102.json", {"pid": 102, "kind": "print", "sessionId": "s3"}
        )  # not interactive
        self.write(
            "103.json", {"pid": 103, "kind": "interactive", "sessionId": "s4"}
        )  # no such process
        self.write(
            "104.json", {"pid": 104, "kind": "interactive", "sessionId": "s5"}
        )  # not claude
        self.write("bad.json", "{")
        self.write("nopid.json", {"kind": "interactive"})
        ps = (
            "  100     1 pts/1  01:00 claude --foo\n"
            "  101     1 pts/2  00:10 /usr/bin/claude\n"
            "  102     1 pts/3  00:10 claude -p\n"
            "  104     1 pts/4  00:10 vim\n"
            "junk\n"
        )
        found = self.run_with(ps)
        self.assertEqual([d["pid"] for d in found], [100, 101])  # newest update first
        a = found[0]
        self.assertEqual(
            (
                a["sid"],
                a["name"],
                a["status"],
                a["cwd"],
                a["args"],
                a["since"],
                a["started"],
            ),
            (
                "abcdef123456",
                "abcdef12",
                "busy",
                "/w",
                ("--resume", "abcdef123456"),
                2000,
                1000,
            ),
        )
        self.assertEqual((found[1]["name"], found[1]["status"]), ("named", "?"))

    def test_in_tab(self) -> None:
        self.write("100.json", {"pid": 100, "kind": "interactive", "sessionId": "s1"})
        self.write("101.json", {"pid": 101, "kind": "interactive", "sessionId": "s2"})
        ps = "100 1 pts/1 01:00 claude\n101 50 pts/2 01:00 claude\n50 1 pts/2 01:00 zsh\n"
        self.assertEqual(
            self.run_with(ps, panes={100, 50}), []
        )  # itself, or its parent shell, is a tab pane

    def test_other_agent(self) -> None:
        ps = (
            "200 1 pts/5 02:00 node /usr/lib/pi --x\n"
            "201 200 pts/5 00:30 node /usr/lib/pi\n"  # child of another pi: skipped
            "202 1 ? 00:30 pi\n"  # no tty: a background process
            "203 1 pts/6 00:20 /bin/pi\n"
            "204 1 pts/7 00:20 pi\n"
        )  # no cwd found
        with mock.patch.object(claude.time, "time", return_value=10_000.0):
            found = self.run_with(ps, cwds={200: "/w/a", 203: "/w/b"})
        self.assertEqual(sorted(self.pc.call_args[0][0]), [200, 203, 204])
        self.assertEqual([d["pid"] for d in found], [203, 200])
        d = found[1]
        self.assertEqual(
            (d["agent"], d["sid"], d["name"], d["cwd"], d["args"], d["since"]),
            ("pi", "pi:200", "a", "/w/a", ("--continue",), 10_000.0 - 120),
        )

    def test_none(self) -> None:
        with mock.patch.object(claude, "dash_panes") as dp:
            self.assertEqual(self.run_with("1 0 ? 00:01 init"), [])
        dp.assert_not_called()

    def test_json(self) -> None:
        rows = [
            {
                "sid": "s",
                "agent": "claude",
                "name": "n",
                "status": "?",
                "cwd": f"{HOME}/x/{HOME}",
                "started": time.time() - 7200,
                "pid": 1,
                "x": 1,
            }
        ]
        core._cache.pop("outside", None)  # the route caches for a few seconds
        with mock.patch.object(claude, "outside", return_value=rows):
            out = claude.GET["/claude/outside"]({})
        self.assertEqual(
            out,
            [
                {
                    "sid": "s",
                    "agent": "claude",
                    "name": "n",
                    "status": "?",
                    "cwd": f"~/x/{HOME}",
                    "started": "2 h ago",
                }
            ],
        )

    def test_stop(self) -> None:
        d = {
            "sid": "s1",
            "pid": 77,
            "cwd": "/w",
            "name": "n",
            "args": ("--resume", "s1"),
        }
        kills = []

        def kill(pid, sig):
            kills.append(sig)
            if sig == 0 and len(kills) > 2:
                raise ProcessLookupError

        with (
            mock.patch.object(claude, "outside", return_value=[d]),
            mock.patch.object(claude.os, "kill", side_effect=kill),
            mock.patch.object(claude.time, "sleep"),
        ):
            self.assertEqual(claude.POST["/claude/stop"]({"sid": "s1"}), {"ok": True})
        self.assertEqual(kills, [signal.SIGTERM, 0, 0])
        self.assertEqual(claude.MOVED["s1"], ("/w", "n", ("--resume", "s1")))
        t = core.target("claude-session", "s1")
        self.assertEqual(
            (t.cwd, t.title, t.args), (Path("/w"), "n", ("--resume", "s1"))
        )
        self.assertNotIn("s1", claude.MOVED)  # used once
        with self.assertRaises(ValueError):
            claude.resume_target("s1")

    def test_stop_stuck(self) -> None:
        d = {"sid": "s1", "pid": 77, "cwd": "/w", "name": "n", "args": ()}
        with (
            mock.patch.object(claude, "outside", return_value=[d]),
            mock.patch.object(claude.os, "kill") as kill,
            mock.patch.object(claude.time, "sleep"),
        ):
            r = claude.stop_outside("s1")
        self.assertEqual(r["toast"]["title"], "Session did not stop")
        self.assertEqual(kill.call_count, 51)
        self.assertEqual(claude.MOVED, {})

    def test_gone(self) -> None:
        p = subprocess.Popen(["sleep", "60"])
        self.assertFalse(claude.gone(p.pid))
        p.kill()
        while not claude.gone(p.pid):  # a zombie until reaped
            time.sleep(0.01)
        p.wait()
        self.assertTrue(claude.gone(p.pid))
        with mock.patch.object(claude.Path, "read_text", side_effect=OSError):
            self.assertFalse(claude.gone(os.getpid()))

    def test_stop_unknown(self) -> None:
        with mock.patch.object(claude, "outside", return_value=[]):
            self.assertEqual(
                claude.stop_outside("x")["toast"]["title"], "Session not found"
            )


if __name__ == "__main__":
    unittest.main()
