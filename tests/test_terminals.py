import base64
import json
import os
import signal
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from dash import core
from dash.ext import pi
from dash.ext import terminals as tm
from tests import HOME, WS


def term(tid: int = 1, **kw) -> tm.Term:
    """A Term on a pipe; the read end is the master."""
    r, w = os.pipe()
    t = tm.Term(
        tid, kw.pop("title", "t"), kw.pop("cwd", WS), kw.pop("pid", 999999), r, **kw
    )
    t.wfd = w  # test-only: the other end
    return t


class Base(unittest.TestCase):
    """Clean TERMS and seq around each test."""

    def setUp(self) -> None:
        self.saved = dict(tm.TERMS), dict(tm._state)
        tm.TERMS.clear()
        self.fds: list[int] = []

    def tearDown(self) -> None:
        for t in list(tm.TERMS.values()):
            for fd in (t.master, getattr(t, "wfd", -1)):
                try:
                    os.close(fd)
                except OSError:
                    pass
        for fd in self.fds:
            try:
                os.close(fd)
            except OSError:
                pass
        tm.TERMS.clear()
        tm.TERMS.update(self.saved[0])
        tm._state.clear()
        tm._state.update(self.saved[1])

    def add(self, **kw) -> tm.Term:
        t = term(kw.pop("tid", len(tm.TERMS) + 1), **kw)
        tm.TERMS[t.id] = t
        return t


class Helpers(Base):
    """Small helpers: env, tmux, set_size, attach_line, header."""

    def test_env(self) -> None:
        with mock.patch.dict(
            os.environ, {"CLAUDECODE": "1", "CLAUDECODE_X": "2", "KEEP": "y"}
        ):
            env = tm.term_env()
        self.assertNotIn("CLAUDECODE", env)
        self.assertNotIn("CLAUDECODE_X", env)
        self.assertEqual(env["KEEP"], "y")
        self.assertEqual(env["TERM"], "xterm-256color")
        self.assertEqual(env["COLORTERM"], "truecolor")

    def test_tmux_ok(self) -> None:
        p = subprocess.CompletedProcess([], 0, "out\n", "err\n")
        with mock.patch.object(tm.subprocess, "run", return_value=p) as run:
            self.assertEqual(tm.tmux("", "ls"), (0, "out\nerr"))
        cmd = run.call_args[0][0]
        self.assertEqual(cmd[:3], ["tmux", "-L", f"dashboard-{core.ident('')}"])
        self.assertEqual(cmd[-1], "ls")

    def test_tmux_error(self) -> None:
        with mock.patch.object(tm.subprocess, "run", side_effect=OSError("no tmux")):
            self.assertEqual(tm.tmux("", "ls"), (1, "no tmux"))
        with mock.patch.object(
            tm.subprocess, "run", side_effect=subprocess.TimeoutExpired("tmux", 10)
        ):
            self.assertEqual(tm.tmux("", "ls")[0], 1)

    def test_socket_name(self) -> None:
        self.assertEqual(tm.tmux_cmd("")[2], f"dashboard-{core.slug_of(WS)}")
        with mock.patch.dict(core.PROJECTS, {"web": WS}), mock.patch.object(tm, "SOCKET", "s"):
            self.assertEqual(tm.tmux_cmd("web")[2], "s-web")
        self.assertEqual(tm.PREFIX, "tab-")

    def test_set_size(self) -> None:
        m, s = os.openpty()
        self.fds += [m, s]
        tm.set_size(m, 30, 100)
        import fcntl
        import struct
        import termios

        rows, cols = struct.unpack(
            "HHHH", fcntl.ioctl(m, termios.TIOCGWINSZ, bytes(8))
        )[:2]
        self.assertEqual((rows, cols), (30, 100))

    def test_attach_line(self) -> None:
        t = self.add(session="tab-3", agent="claude")
        self.assertIn("attach -t tab-3", tm.attach_line(t))
        self.assertTrue(tm.attach_line(t).endswith("# t (claude)"))
        t.name, t.agent = "mine", ""
        self.assertTrue(tm.attach_line(t).endswith("# mine"))


class Search(Base):
    """term_search finds the tabs whose text has every word: tmux history, or a plain tab's output without escapes."""

    def test_search(self) -> None:
        a = self.add(session="tab-1", project="")
        b = self.add()
        b.buf = bytearray(b"\x1b[31mred Fox\x1b[0m here\r\nother\r\n")
        gone = self.add(session="tab-3", project="")
        hist = {"tab-1": (0, "the quick fox\nlazy dog\nfox jumps"), "tab-3": (1, "can't find session: fox")}
        with mock.patch.object(tm, "tmux", side_effect=lambda pr, *a: hist[a[-1]]) as run:
            self.assertEqual(tm.term_search("FOX"), {"hits": [{"id": a.id, "line": "fox jumps", "n": 2}, {"id": b.id, "line": "red Fox here", "n": 1}]})
            self.assertIn("-S", run.call_args[0])
            self.assertEqual(tm.term_search("quick dog"), {"hits": [{"id": a.id, "line": "", "n": 0}]})  # words on different lines
            self.assertEqual(tm.term_search(" "), {"hits": []})
            self.assertNotIn(gone.id, [h["id"] for h in tm.term_search("find")["hits"]])  # a failed capture is not its text


class Pump(Base):
    """pump copies output, trims the buffer and records the exit code."""

    def test_pump(self) -> None:
        t = self.add()
        os.write(t.wfd, b"hello")
        os.close(t.wfd)
        with mock.patch.object(tm, "TERM_BUFFER", 3):
            tm.pump(t)
        self.assertEqual(bytes(t.buf), b"llo")
        self.assertEqual(t.start, 2)
        self.assertEqual(t.code, -1)  # not our child
        self.assertGreater(t.last_out, 0)

    def test_pump_under_limit(self) -> None:
        t = self.add()
        os.write(t.wfd, b"hi")
        os.close(t.wfd)
        tm.pump(t)
        self.assertEqual((bytes(t.buf), t.start), (b"hi", 0))

    def test_pump_read_error(self) -> None:
        t = self.add()
        os.close(t.wfd)
        with (
            mock.patch.object(tm.os, "read", side_effect=OSError),
            mock.patch.object(tm.os, "waitpid", return_value=(t.pid, 256)),
        ):
            tm.pump(t)
        self.assertEqual(t.code, 1)


class Spawn(Base):
    """spawn, open_pty, adopt and start."""

    def test_no_tmux(self) -> None:
        with (
            mock.patch.object(tm.shutil, "which", return_value=None),
            mock.patch.object(tm, "open_pty", return_value=7) as op,
        ):
            with mock.patch.object(tm.time, "time", return_value=5.0):
                self.assertEqual(tm.spawn("x", WS, ["bash"], "claude", "n", "x:h", desc="d"), 7)
        tid = op.call_args[0][0]
        self.assertEqual(
            op.call_args,
            mock.call(tid, "x", WS, ["bash"], agent="claude", name="n", tag="x:h", project="", born=5.0, desc="d"),
        )

    def test_tmux(self) -> None:
        def fake_open(tid, title, cwd, cmd, session="", agent="", name="", tag="", project="", parent="", **_):
            tm.TERMS[tid] = term(
                tid, title=title, session=session, agent=agent, name=name, tag=tag
            )
            return tid

        with (
            mock.patch.object(tm.shutil, "which", return_value="/usr/bin/tmux"),
            mock.patch.object(tm, "tmux", return_value=(0, "")) as tx,
            mock.patch.object(tm, "open_pty", side_effect=fake_open),
            mock.patch("builtins.print"),
        ):
            tid = tm.spawn("x", WS, ["claude"], "", "nm", "tg")
        first = tx.call_args_list[0][0]
        self.assertEqual(first[:5], ("", "new-session", "-d", "-s", f"tab-{tid}"))
        self.assertEqual(first[-1], "claude")
        self.assertEqual(first[5:9], ("-e", f"DASHBOARD_TAB=tab-{tid}", "-e", "DASHBOARD_PARENT="))
        opts = {c[0][4]: c[0][5] for c in tx.call_args_list[1:]}
        self.assertEqual(
            opts, {"@title": "x", "@agent": "-", "@name": "nm", "@tag": "tg", "@parent": "", "@desc": ""}
        )
        self.assertEqual(tm.TERMS[tid].session, f"tab-{tid}")

    def test_tmux_fails(self) -> None:
        with (
            mock.patch.object(tm.shutil, "which", return_value="/usr/bin/tmux"),
            mock.patch.object(tm, "tmux", return_value=(1, "boom")),
            self.assertRaisesRegex(RuntimeError, "tmux: boom"),
        ):
            tm.spawn("x", WS, ["bash"])

    def test_no_project(self) -> None:
        with self.assertRaisesRegex(ValueError, "no open project"):
            tm.spawn("x", Path("/"), ["bash"])

    def test_seq_grows(self) -> None:
        with (
            mock.patch.object(tm.shutil, "which", return_value=None),
            mock.patch.object(tm, "open_pty", side_effect=lambda tid, *a, **k: tid),
        ):
            a, b = tm.spawn("a", WS, ["x"]), tm.spawn("b", WS, ["x"])
        self.assertEqual(b, a + 1)

    def test_open_pty(self) -> None:
        proc = mock.Mock(pid=4242)
        with (
            mock.patch.object(tm.subprocess, "Popen", return_value=proc) as po,
            mock.patch.object(tm.threading, "Thread") as th,
        ):
            tid = tm.open_pty(5, "t", WS, ["bash"], "tab-5", "claude", "n", "tag")
        self.assertEqual(tid, 5)
        t = tm.TERMS[5]
        self.assertEqual(
            (t.pid, t.session, t.agent, t.name, t.tag, t.proc),
            (4242, "tab-5", "claude", "n", "tag", proc),
        )
        self.assertTrue(t.tty.startswith("/dev/"))
        self.assertEqual(po.call_args.kwargs["cwd"], WS)
        self.assertTrue(po.call_args.kwargs["start_new_session"])
        th.return_value.start.assert_called_once()
        self.assertEqual(th.call_args.kwargs["args"], (t,))

    def test_adopt_no_tmux(self) -> None:
        with (
            mock.patch.object(tm.shutil, "which", return_value=None),
            mock.patch.object(tm, "tmux") as tx,
        ):
            tm.adopt("")
        tx.assert_not_called()

    def test_adopt_no_server(self) -> None:
        with (
            mock.patch.object(tm.shutil, "which", return_value="tmux"),
            mock.patch.object(tm, "tmux", return_value=(1, "no server")),
            mock.patch.object(tm, "open_pty") as op,
        ):
            tm.adopt("")
        op.assert_not_called()

    def test_adopt(self) -> None:
        self.add(tid=2, session="tab-2")
        tm._state["seq"] = 0
        out = (
            "tab-2\tknown\t/x\tclaude\t\t\n"  # already attached
            "tab-9\tpi\t/w\tpi\tnm\tx:h\ttab-2\t100\t200\twhat it does\n"
            "tab-4\tshell\t\t\t\t\n"  # no agent, no path
            "tab-5\told\t/y\n"  # short line
            "tab-6\tsh\t/z\t-\t\t\n"  # "-" = no agent
            "other\tx\t/q\tclaude\t\t"  # not ours
        )
        with (
            mock.patch.object(tm.shutil, "which", return_value="tmux"),
            mock.patch.object(tm, "tmux", return_value=(0, out)),
            mock.patch.object(tm, "open_pty") as op,
        ):
            tm.adopt("")
        calls = {c[0][0]: c[0] for c in op.call_args_list}
        self.assertEqual(sorted(calls), [4, 5, 6, 9])
        self.assertEqual(
            calls[9][1:],
            (
                "pi",
                Path("/w"),
                [*tm.tmux_cmd(""), "attach", "-t", "tab-9"],
                "tab-9",
                "pi",
                "nm",
                "x:h",
                "",
                "tab-2",
            ),
        )
        self.assertEqual(next(c[1] for c in op.call_args_list if c[0][0] == 9), {"born": 100.0, "active": 200.0, "desc": "what it does"})
        self.assertEqual(calls[4][2], WS)  # no path: the project folder
        self.assertEqual(calls[4][5], "")
        self.assertEqual(calls[5][5], "")
        self.assertEqual(calls[6][5], "")
        self.assertEqual(tm._state["seq"], 9)

    def test_adopt_taken_id(self) -> None:
        """A session number another project's tab has gets the next free id; the session keeps its name."""
        self.add(tid=3, session="tab-3", project="other")
        tm._state["seq"] = 3
        with (
            mock.patch.object(tm.shutil, "which", return_value="tmux"),
            mock.patch.object(tm, "tmux", return_value=(0, "tab-3\tx\t/w\t-\t\t\ntab-1\ty\t/w\t-\t\t\n")),
            mock.patch.object(tm, "open_pty") as op,
        ):
            tm.adopt("")
        calls = {c[0][4]: c[0][0] for c in op.call_args_list}
        self.assertEqual(calls, {"tab-3": 4, "tab-1": 1})
        self.assertEqual(tm._state["seq"], 4)

    def test_start(self) -> None:
        self.add(tid=2, session="tab-2")
        self.add(tid=1)  # plain PTY: not printed
        self.add(tid=3, session="tab-3", project="other")  # another project: not printed
        with mock.patch.object(tm, "adopt") as ad, mock.patch("builtins.print") as pr:
            tm.project_open("")
        ad.assert_called_once_with("")
        text = pr.call_args[0][0]
        self.assertIn("attach -t tab-2", text)
        self.assertEqual(text.count("attach"), 1)

    def test_start_quiet(self) -> None:
        with mock.patch.object(tm, "adopt"), mock.patch("builtins.print") as pr:
            tm.project_open("")
        pr.assert_not_called()

    def test_start_shell(self) -> None:
        with (
            mock.patch.object(tm, "spawn", return_value=3) as sp,
            mock.patch.dict(os.environ, {"SHELL": "/bin/zsh"}),
        ):
            self.assertEqual(tm.start_shell(""), {"term": 3})
        sp.assert_called_once_with("shell", WS, ["/bin/zsh"], project="")
        self.assertEqual(tm.start_shell("nope")["toast"]["kind"], "err")


class StartAgent(Base):
    """start_agent builds the command: target, prompt, system prompt file (agent_rules hook), agent_cmd hooks."""

    def setUp(self) -> None:
        super().setUp()
        self.no_rules = mock.patch.object(tm, "hook", side_effect=lambda n: [] if n == "agent_rules" else core.hook(n))
        self.no_rules.start()  # rules() turns the system prompt on
        self.addCleanup(mock.patch.stopall)
        p = mock.patch.object(tm, "spawn", return_value=11)
        self.spawn = p.start()
        self.addCleanup(p.stop)
        p2 = mock.patch.object(tm, "agent", return_value=core.AGENTS["claude"])
        p2.start()
        self.addCleanup(p2.stop)
        self.tools = {n: core.AGENTS[n].tools for n in ("claude", "pi")}
        for name in self.tools:  # the MCP args have tests of their own (test_mcp_*)
            p3 = mock.patch.object(core.AGENTS[name], "tools", None)
            p3.start()
            self.addCleanup(p3.stop)

    def test_mcp_claude(self) -> None:
        self.rules()
        with mock.patch.object(core.AGENTS["claude"], "tools", self.tools["claude"]):
            tm.start_agent("free", "", "")
        cmd = self.spawn.call_args[0][2]
        self.assertEqual(cmd[:2], ["claude", "--mcp-config"])
        self.assertEqual(
            json.loads(cmd[2]), {"mcpServers": {"dashboard": core.mcp_server("")}}
        )
        self.assertEqual(
            cmd[3:], ["--append-system-prompt-file", str(core.rules(""))]
        )

    def test_mcp_pi(self) -> None:
        with mock.patch.object(core.AGENTS["pi"], "tools", self.tools["pi"]):
            tm.start_agent("free", "", "go", "pi")
        cmd = self.spawn.call_args[0][2]
        i = cmd.index("--dashboard-mcp")
        self.assertEqual(
            cmd[i - 2 : i], ["-e", str(core.TOOLS / "templates" / "pi-mcp.ts")]
        )
        self.assertEqual(json.loads(cmd[i + 1]), {"dashboard": core.mcp_server("")})
        self.assertEqual(cmd[-3:], ["-n", "pi", "go"])

    def test_mcp_off(self) -> None:
        with (
            mock.patch.object(core.AGENTS["claude"], "tools", self.tools["claude"]),
            mock.patch.object(
                tm,
                "setting",
                side_effect=lambda k, d=None: ["claude"] if k == "mcp_off" else d,
            ),
        ):
            tm.start_agent("free", "", "")
        self.assertNotIn("--mcp-config", self.spawn.call_args[0][2])

    def test_mcp_own(self) -> None:
        """agent_mcp adds servers, the dashboard's own one off."""
        own = {"ex": {"command": "npx", "args": ["-y", "ex"]}}
        mod = mock.Mock(spec=["agent_mcp"], agent_mcp=lambda n: own)
        with (
            mock.patch.object(core.AGENTS["claude"], "tools", self.tools["claude"]),
            mock.patch.object(core, "EXTS", [mod]),
            mock.patch.object(tm, "setting", side_effect=lambda k, d=None: ["claude"] if k == "mcp_off" else d),
        ):
            tm.start_agent("free", "", "")
        cmd = self.spawn.call_args[0][2]
        self.assertEqual(cmd[1], "--mcp-config")
        self.assertEqual(json.loads(cmd[2]), {"mcpServers": own})

    def rules(self) -> None:
        self.no_rules.stop()
        self.addCleanup(core.rules("").unlink, missing_ok=True)

    def test_free(self) -> None:
        r = tm.start_agent("free", "", "  hi  ")
        self.assertEqual(r["term"], 11)
        self.assertEqual(r["toast"]["title"], "Started Claude: claude")
        title, cwd, cmd, ag = self.spawn.call_args[0]
        self.assertEqual((title, cwd, ag), ("claude", WS, "claude"))
        self.assertEqual(cmd, ["claude", "hi"])

    def test_no_prompt(self) -> None:
        tm.start_agent("root", "", "")
        self.assertEqual(self.spawn.call_args[0][2], ["claude"])

    def test_rules_claude(self) -> None:
        self.rules()
        tm.start_agent("free", "", "")
        self.assertEqual(
            self.spawn.call_args[0][2],
            ["claude", "--append-system-prompt-file", str(core.rules(""))],
        )
        self.assertIn("# ws project", core.rules("").read_text())  # the main prompt, written at the start
        self.assertNotIn(str(WS), str(core.rules("")))  # outside the project

    def test_rules_pi(self) -> None:
        self.rules()
        tm.start_agent("free", "", "go", "pi")
        self.assertEqual(
            self.spawn.call_args[0][2][-5:], ["--append-system-prompt", str(core.rules("")), "-n", "pi", "go"]
        )

    def test_no_rules_hook(self) -> None:
        tm.start_agent("free", "", "")  # without the work extension: no system prompt
        self.assertNotIn("--append-system-prompt-file", self.spawn.call_args[0][2])

    def test_hook_order(self) -> None:
        seen = []
        mod = mock.Mock(
            spec=["agent_cmd"],
            agent_cmd=lambda name, cmd: seen.append((name, list(cmd))) or [*cmd, "--x"]
        )
        with mock.patch.object(core, "EXTS", [mod]):
            tm.start_agent("free", "", "")
        self.assertEqual(seen, [("claude", ["claude"])])
        self.assertEqual(self.spawn.call_args[0][2][-1], "--x")

    def test_target(self) -> None:
        d = WS / "tgt"
        d.mkdir()
        self.addCleanup(d.rmdir)
        tg = core.Target(d, "Title", prompt="do it", name="nm", args=("--resume", "s1"))
        with mock.patch.dict(core.TARGETS, {"thing": lambda n: tg}):
            r = tm.start_agent("thing", "x", "more")
        title, cwd, cmd, _ = self.spawn.call_args[0]
        self.assertEqual((title, cwd), ("nm", d))
        self.assertEqual(cmd, ["claude", "do it more", "--resume", "s1"])
        self.assertEqual(r["toast"]["body"], str(d))

    def test_target_no_cwd(self) -> None:
        with mock.patch.dict(core.TARGETS, {"thing": lambda n: core.Target(None, "T")}):
            tm.start_agent("thing", "x", "")
        self.assertEqual(self.spawn.call_args[0][:2], ("T", WS))

    def test_unknown_kind(self) -> None:
        r = tm.start_agent("nope", "x", "")
        self.assertEqual(r["toast"]["kind"], "err")
        self.spawn.assert_not_called()

    def test_target_error(self) -> None:
        def bad(n):
            raise ValueError("gone")

        with mock.patch.dict(core.TARGETS, {"thing": bad}):
            r = tm.start_agent("thing", "x", "")
        self.assertEqual(r["toast"]["title"], "gone")

    def test_no_agent(self) -> None:
        with mock.patch.object(tm, "agent", return_value=None):
            r = tm.start_agent("free", "", "")
        self.assertEqual(r["toast"]["kind"], "err")

    def test_no_project(self) -> None:
        with mock.patch.dict(core.PROJECTS, clear=True):
            r = tm.start_agent("thing", "x", "")
        self.assertEqual(r["toast"]["kind"], "err")

    def test_project_of_folder(self) -> None:
        """The tab belongs to the project its folder is in; a folder outside any goes to the one asked for."""
        tg = core.Target(Path("/elsewhere"), "T")
        with mock.patch.dict(core.TARGETS, {"thing": lambda n: tg}):
            tm.start_agent("thing", "x", "", project="")
        self.assertEqual(self.spawn.call_args.kwargs["project"], "")

    def test_which(self) -> None:
        tm.start_agent("free", "", "", "pi")
        self.assertEqual(self.spawn.call_args[0][3], "pi")
        tm.start_agent("free", "", "", "unknown")  # falls back to the active one
        self.assertEqual(self.spawn.call_args[0][3], "claude")


class Input(Base):
    """term_input, REPLY_RE, resize, redraw, rename, close and target."""

    def test_reply_re(self) -> None:
        for s in [
            "\x1b[?1;2c",
            "\x1b[>0;276;0c",
            "\x1b[12;40R",
            "\x1b[?2004;1$y",
            "\x1b]11;rgb:0/0/0\x07",
            "\x1b]10;rgb:f/f/f\x1b\\",
            "\x1bP1$r0m\x1b\\",
            "\x1b[0n\x1b[1;1R",
        ]:
            self.assertTrue(tm.REPLY_RE.fullmatch(s), repr(s))
        for s in ["a", "\x1b[A", "\r", "\x1b[200~x\x1b[201~", "\x1b[1;1Rx"]:
            self.assertFalse(tm.REPLY_RE.fullmatch(s), repr(s))

    def read(self, t: tm.Term) -> bytes:
        os.set_blocking(t.master, False)
        try:
            return os.read(t.master, 100)
        except BlockingIOError:
            return b""

    def test_input(self) -> None:
        r, w = os.pipe()
        self.fds += [r, w]
        t = self.add()
        t.master, t.wfd = w, r  # write to the pipe, read back on the other end
        self.assertEqual(tm.term_input(t.id, "ls\r"), {})
        self.assertEqual(os.read(r, 100), b"ls\r")

    def test_reply_owner(self) -> None:
        r, w = os.pipe()
        self.fds += [r, w]
        t = self.add()
        t.master = w
        tm.term_input(t.id, "\x1b[?1;2c", "pageA")  # first page to answer owns it
        self.assertEqual(t.owner, "pageA")
        tm.term_input(t.id, "\x1b[?1;2c", "pageB")  # dropped
        tm.term_input(t.id, "x", "pageB")  # typing is never dropped
        os.close(w)
        self.assertEqual(os.read(r, 100), b"\x1b[?1;2cx")

    def test_input_exited(self) -> None:
        t = self.add(code=0)
        with mock.patch.object(tm.os, "write") as wr:
            tm.term_input(t.id, "x")
            tm.term_input(99, "x")
        wr.assert_not_called()

    def test_input_oserror(self) -> None:
        t = self.add()
        with mock.patch.object(tm.os, "write", side_effect=OSError):
            self.assertEqual(tm.term_input(t.id, "x"), {})

    def test_resize(self) -> None:
        m, s = os.openpty()
        self.fds += [m, s]
        t = self.add()
        t.master = m
        tm.term_resize(t.id, 90, 30, "p")
        self.assertEqual((t.size, t.owner), ((90, 30), "p"))
        for cols, rows in [(0, 30), (90, 0), (1000, 30), (90, 1000)]:
            tm.term_resize(t.id, cols, rows, "q")
            self.assertEqual(t.owner, "p")
        tm.term_resize(99, 90, 30)  # unknown: nothing

    def test_resize_error(self) -> None:
        t = self.add()
        with mock.patch.object(tm, "set_size", side_effect=OSError):
            self.assertEqual(tm.term_resize(t.id, 90, 30, "p"), {})
        self.assertEqual(t.size, (0, 0))

    def test_resize_exited(self) -> None:
        t = self.add(code=1)
        with mock.patch.object(tm, "set_size") as ss:
            tm.term_resize(t.id, 90, 30)
        ss.assert_not_called()

    def test_redraw_tmux(self) -> None:
        t = self.add(session="tab-1", tty="/dev/pts/9")
        with mock.patch.object(tm, "tmux") as tx:
            tm.term_redraw(t.id)
        tx.assert_called_once_with("", "refresh-client", "-t", "/dev/pts/9")

    def test_redraw_pty(self) -> None:
        m, s = os.openpty()
        self.fds += [m, s]
        t = self.add()
        t.master = m
        tm.set_size(m, 40, 120)
        sizes = []
        real = tm.set_size
        with (
            mock.patch.object(tm.time, "sleep"),
            mock.patch.object(
                tm,
                "set_size",
                side_effect=lambda fd, r, c: sizes.append((r, c)) or real(fd, r, c),
            ),
        ):
            tm.term_redraw(t.id)
        self.assertEqual(sizes, [(40, 119), (40, 120)])

    def test_redraw_skip(self) -> None:
        t = self.add(code=0)
        with mock.patch.object(tm, "tmux") as tx:
            self.assertEqual(tm.term_redraw(t.id), {})
            self.assertEqual(tm.term_redraw(99), {})
        tx.assert_not_called()

    def test_redraw_error(self) -> None:
        t = self.add()  # a pipe is not a tty: ioctl fails
        self.assertEqual(tm.term_redraw(t.id), {})

    def test_rename(self) -> None:
        t = self.add(session="tab-1")
        with mock.patch.object(tm, "tmux") as tx:
            tm.term_rename(t.id, "  " + "n" * 100 + "  ")
        self.assertEqual(t.name, "n" * 80)
        tx.assert_called_once_with("", "set-option", "-t", "tab-1", "@name", "n" * 80)

    def test_enter_marks_active(self) -> None:
        """Enter is a message (kept in tmux @active); typing, Shift+Enter and terminal replies are not."""
        t = self.add(session="tab-1")
        with mock.patch.object(tm, "tmux") as tx, mock.patch.object(tm.os, "write"), mock.patch.object(tm.time, "time", return_value=50.0):
            for d in ("a", "\x1b\r", "\x1b[12;40R"):
                tm.term_input(t.id, d)
            self.assertEqual(t.active, 0.0)
            tm.term_input(t.id, "go\r")
        self.assertEqual(t.active, 50.0)
        tx.assert_called_once_with("", "set-option", "-t", "tab-1", "@active", "50")

    def test_describe(self) -> None:
        t = self.add(session="tab-1")
        with mock.patch.object(tm, "tmux") as tx:
            tm.term_describe(t.id, "  fix\n the  " + "x" * 200)
        self.assertEqual(t.desc, ("fix the " + "x" * 200)[:120])
        tx.assert_called_once_with("", "set-option", "-t", "tab-1", "@desc", t.desc)

    def test_retitle(self) -> None:
        ag = core.Agent("x", "X", lambda *a: [], ("x",), retitle=lambda pid: f"title of {pid}")
        t = self.add(session="tab-1", agent="x")
        with mock.patch.dict(tm.AGENTS, {"x": ag}), mock.patch.object(tm, "tmux"):
            self.assertEqual(tm.term_retitle(t.id)["toast"]["kind"], "err")  # no pane seen yet
            t.pane = "500"
            tm.term_retitle(t.id)
            self.assertEqual(t.desc, "title of 500")
            with mock.patch.object(ag, "retitle", return_value=""):
                self.assertEqual(tm.term_retitle(t.id)["toast"]["kind"], "err")
        self.assertEqual(t.desc, "title of 500")

    def test_rename_plain(self) -> None:
        t = self.add()
        with mock.patch.object(tm, "tmux") as tx:
            tm.term_rename(t.id, "x")
            tm.term_rename(99, "y")
        self.assertEqual(t.name, "x")
        tx.assert_not_called()

    def test_close_tmux(self) -> None:
        t = self.add(session="tab-1")
        with mock.patch.object(tm, "tmux") as tx:
            tm.term_close(t.id)
        self.assertNotIn(t.id, tm.TERMS)
        tx.assert_called_once_with("", "kill-session", "-t", "tab-1")
        os.close(t.master), os.close(t.wfd)

    def test_close_pty(self) -> None:
        t = self.add()
        with (
            mock.patch.object(tm.os, "killpg") as kp,
            mock.patch.object(tm.threading, "Timer") as tmr,
        ):
            tm.term_close(t.id)
        kp.assert_called_once_with(t.pid, signal.SIGHUP)
        delay, fn, args = tmr.call_args[0]
        self.assertEqual((delay, args), (3, (signal.SIGKILL,)))
        with mock.patch.object(tm.os, "killpg", side_effect=ProcessLookupError) as kp:
            fn(*args)  # the later KILL; the process is gone: no error
        kp.assert_called_once_with(t.pid, signal.SIGKILL)
        t.code = 0
        with mock.patch.object(tm.os, "killpg") as kp:
            fn(*args)  # exited by then: no kill
        kp.assert_not_called()
        os.close(t.master), os.close(t.wfd)

    def test_close_unknown(self) -> None:
        self.assertEqual(tm.term_close(99), {})


class Status(Base):
    """status_loop reads the tmux screen into busy / ask / idle."""

    def run_once(
        self,
        screen: str,
        cmd: str = "claude",
        panes: str | None = None,
        ps: str = "",
        code: int = 0,
        sleeps: int = 1,
    ) -> None:
        def tmux(project, *a):
            if a[0] == "list-panes":
                return 0, panes if panes is not None else f"tab-1\t{cmd}\t{HOME}/w\t500"
            return code, screen

        n = [0]

        def sleep(_):
            n[0] += 1
            if n[0] >= sleeps:
                raise StopIteration

        with (
            mock.patch.object(tm, "tmux", side_effect=tmux),
            mock.patch.object(
                tm.subprocess,
                "run",
                return_value=subprocess.CompletedProcess([], 0, ps, ""),
            ),
            mock.patch.object(tm.time, "sleep", side_effect=sleep),
            self.assertRaises(StopIteration),
        ):
            tm.status_loop()

    def tab(self, **kw) -> tm.Term:
        kw.setdefault("last_out", 1.0)
        return self.add(tid=1, session="tab-1", agent="claude", **kw)

    def test_ask(self) -> None:
        t = self.tab()
        self.run_once("Do you want to proceed?\n esc to interrupt")
        self.assertEqual((t.status, t.cmd, t.path), ("ask", "claude", "~/w"))

    def test_busy(self) -> None:
        t = self.tab()
        self.run_once("✻ Thinking… (12s · esc to interrupt)")
        self.assertEqual(t.status, "busy")

    def test_idle(self) -> None:
        t = self.tab()
        self.run_once("> ")
        self.assertEqual(t.status, "idle")

    def test_idle_hold(self) -> None:
        t = self.tab(status="busy")
        self.run_once("> ")
        self.assertEqual(t.status, "busy")  # idle must hold IDLE_HOLD s first
        self.assertGreater(t.idle_since, 0)
        t.idle_since -= tm.IDLE_HOLD + 1
        t.last_out = t.checked + 1
        self.run_once("> ")
        self.assertEqual(t.status, "idle")

    def test_title(self) -> None:
        """The agent's own title is read on the first check and when it finishes; one equal to the tab's name is not shown."""
        t = self.tab(title="claude")
        with mock.patch.object(tm.AGENTS["claude"], "title", return_value="Fix the bar") as ti:
            self.run_once("> ")
        ti.assert_called_once_with("500")
        self.assertEqual((t.auto, t.pane, t.titled), ("Fix the bar", "500", True))
        t.last_out = t.checked + 1
        with mock.patch.object(tm.AGENTS["claude"], "title", return_value="claude") as ti:
            self.run_once("> ")  # idle again: not read
            ti.assert_not_called()
            t.status, t.idle_since, t.last_out = "busy", 1.0, t.checked + 1
            self.run_once("> ")  # finished: read again
        self.assertEqual(t.auto, "")
        self.assertGreater(t.active, 0)

    def test_busy_resets_hold(self) -> None:
        t = self.tab(status="busy", idle_since=5.0)
        self.run_once("✻ Thinking… (1s)")
        self.assertEqual(t.idle_since, 0.0)

    def test_capture_fails(self) -> None:
        t = self.tab(status="busy")
        self.run_once("✻ Thinking… (1s)", code=1)
        self.assertEqual(t.status, "")

    def test_shell_in_front(self) -> None:
        t = self.tab(status="busy")
        self.run_once("✻ Thinking… (1s)", cmd="zsh")
        self.assertEqual((t.status, t.cmd), ("", "zsh"))

    def test_path_outside_home(self) -> None:
        t = self.tab()
        self.run_once("> ", panes="tab-1\tclaude\t/srv/x\t500")
        self.assertEqual(t.path, "/srv/x")

    def test_missing_pane(self) -> None:
        t = self.tab(cmd="claude", path="~/old")
        self.run_once("> ", panes="")
        self.assertEqual((t.cmd, t.path, t.status), ("claude", "~/old", "idle"))

    def test_shells(self) -> None:
        t = self.tab()
        ps = (
            "500 bash -c source /h/.claude/shell-snapshots/s.sh && ls\n"
            "500 bash -c source /h/.claude/shell-snapshots/s.sh && sleep 9\n"
            "500 node other\n"
            "501 bash -c source /h/.claude/shell-snapshots/x"
        )
        self.run_once("> ", ps=ps)
        self.assertEqual(t.shells, 2)

    def test_not_due(self) -> None:
        import time

        t = self.tab(checked=time.time() + 100, last_out=0.0, status="x")
        self.run_once("")
        self.assertEqual(t.status, "x")

    def test_skips_plain_and_exited(self) -> None:
        a = self.add(tid=1, last_out=1.0)  # no session
        b = self.add(tid=2, session="tab-2", code=0, last_out=1.0)
        self.run_once("✻ Thinking… (1s)")
        self.assertEqual((a.status, b.status), ("", ""))

    def test_no_change_no_bump(self) -> None:
        self.tab(status="idle", cmd="claude", path="~/w")
        v = core._state["version"]
        self.run_once("> ")
        self.assertEqual(core._state["version"], v)

    def test_agents_regexes(self) -> None:
        c, p = core.AGENTS["claude"], core.AGENTS["pi"]
        import re

        self.assertTrue(
            re.search(c.busy, "· Pondering… (3s · ↓ 1k tokens)", re.MULTILINE)
        )
        self.assertTrue(re.search(c.ask, "  ❯ 1. Yes", re.MULTILINE))
        self.assertFalse(re.search(c.busy, "> type here", re.MULTILINE))
        self.assertTrue(re.search(p.busy, "x\n── ⠋ Working ────", re.MULTILINE))
        self.assertFalse(re.search(p.busy, "──────────\n/tmp/proj", re.MULTILINE))
        self.assertEqual(p.ask, "")
        self.assertEqual(p.commands, ("node", "pi"))

    def test_claude_regexes_line_start(self) -> None:
        import re

        c = core.AGENTS["claude"]
        on = lambda rx, s: bool(re.search(rx, s, re.MULTILINE))
        self.assertTrue(on(c.busy, "out\n✻ Thinking… (1s)"))
        self.assertFalse(
            on(c.busy, "log: ✻ Thinking… (1s)")
        )  # the same words in output do not count
        self.assertTrue(on(c.ask, "  Do you want to proceed?"))
        self.assertTrue(on(c.ask, "❯ 2. No"))
        self.assertFalse(on(c.ask, "diff: Do you want to"))
        self.assertTrue(on(c.subagents, "  ◯ general-purpose  Sleep test agent"))
        self.assertTrue(on(c.subagents, "❯ ● Explore  find files"))
        self.assertFalse(on(c.subagents, "  ● main"))
        self.assertFalse(on(c.subagents, "x ◯ general-purpose  y"))

    def test_subagents(self) -> None:
        t = self.tab()
        self.run_once("> \n  ● main\n  ◯ general-purpose  one\n❯ ● Explore  two")
        self.assertEqual((t.status, t.subagents), ("idle", 2))

    def test_subagents_change_bumps(self) -> None:
        t = self.tab(status="idle", cmd="claude", path="~/w")
        v = core._state["version"]
        self.run_once("  ◯ general-purpose  one")
        self.assertEqual(t.subagents, 1)
        self.assertGreater(core._state["version"], v)

    def test_subagents_capture_fails(self) -> None:
        t = self.tab(subagents=3)
        self.run_once("  ◯ general-purpose  one", code=1)
        self.assertEqual(t.subagents, 0)

    def test_subagents_shell_in_front(self) -> None:
        t = self.tab(subagents=2)
        self.run_once("  ◯ general-purpose  one", cmd="zsh")
        self.assertEqual(t.subagents, 0)

    def test_agent_without_shells_or_subagents(self) -> None:
        t = self.add(tid=1, session="tab-1", agent="pi", last_out=1.0)
        with mock.patch.object(tm.subprocess, "run") as ps:
            self.run_once("  ◯ general-purpose  one", cmd="pi")
        ps.assert_not_called()  # no ps scan without an agent that counts shells
        self.assertEqual((t.status, t.shells, t.subagents), ("idle", 0, 0))


class Events(Base):
    """term_events and sse: what each page gets."""

    def test_flow(self) -> None:
        t = self.add(tid=1, title="T", session="s", agent="claude", tag="x:h")
        t.buf += b"old"
        sent, exited, status, sizes = {}, set(), {}, {}
        msgs = tm.term_events(sent, exited, status, sizes)
        kinds = [m[0] for m in msgs]
        self.assertEqual(kinds, ["term", "status"])  # no replay of old output
        self.assertEqual(
            msgs[0][1],
            {
                "id": 1,
                "title": "T",
                "cwd": str(WS),
                "tmux": True,
                "agent": "claude",
                "tag": "x:h",
                "project": "",
                "session": "s",
                "parent": "",
            },
        )
        self.assertEqual(tm.term_events(sent, exited, status, sizes), [])
        t.buf += b"new"
        t.size = (80, 24)
        t.status = "busy"
        msgs = dict(tm.term_events(sent, exited, status, sizes))
        self.assertEqual(base64.b64decode(msgs["out"]["b64"]), b"new")
        self.assertEqual(msgs["size"], {"id": 1, "cols": 80, "rows": 24})
        self.assertEqual(msgs["status"]["st"], "busy")
        t.auto, t.born, t.active = "auto", 1.0, 2.0
        st = dict(tm.term_events(sent, exited, status, sizes))["status"]
        self.assertEqual((st["desc"], st["born"], st["active"], st["retitle"]), ("auto", 1.0, 2.0, False))
        t.desc = "mine"  # set by the user: wins over the agent's title
        self.assertEqual(dict(tm.term_events(sent, exited, status, sizes))["status"]["desc"], "mine")
        t.subagents = 2
        self.assertEqual(
            dict(tm.term_events(sent, exited, status, sizes))["status"]["subagents"], 2
        )
        t.code = 2
        self.assertEqual(
            tm.term_events(sent, exited, status, sizes),
            [("exit", {"id": 1, "code": 2})],
        )
        self.assertEqual(tm.term_events(sent, exited, status, sizes), [])
        del tm.TERMS[1]
        self.assertEqual(
            tm.term_events(sent, exited, status, sizes), [("closed", {"id": 1})]
        )
        self.assertEqual((sent, exited, status, sizes), ({}, set(), {}, {}))
        os.close(t.master), os.close(t.wfd)

    def test_trimmed(self) -> None:
        t = self.add(tid=1)
        sent = {1: 2}  # page has bytes up to 2, but the buffer starts at 5
        t.start, t.buf = 5, bytearray(b"xyz")
        msgs = dict(
            tm.term_events(
                sent,
                set(),
                {1: (t.status, t.cmd, t.path, t.shells, t.subagents, t.name)},
                {},
            )
        )
        self.assertEqual(base64.b64decode(msgs["out"]["b64"]), b"xyz")
        self.assertEqual(sent[1], 8)

    def test_sse_agent(self) -> None:
        client = {}
        with mock.patch.object(tm, "agent", return_value=core.AGENTS["claude"]):
            self.assertEqual(tm.sse(client), [("agent", {"name": "claude"})])
            self.assertEqual(tm.sse(client), [])
        with mock.patch.object(tm, "agent", return_value=None):
            self.assertEqual(tm.sse(client), [("agent", {"name": None})])
        self.assertEqual(set(client), {"sent", "exited", "status", "sizes", "agent"})

    def test_use_agent(self) -> None:
        f = core.STATE_FILE
        old = f.read_text() if f.exists() else None
        self.addCleanup(
            lambda: f.write_text(old) if old is not None else f.unlink(missing_ok=True)
        )
        self.assertEqual(tm.use_agent("nope")["toast"]["kind"], "err")
        v = core._state["version"]
        r = tm.use_agent("pi")
        self.assertEqual(r["toast"]["title"], "pi is now the agent for all AI actions")
        self.assertEqual(core.setting("agent"), "pi")
        self.assertGreater(core._state["version"], v)


class State(Base):
    """save_state / restore_state across a self-reload, and shutdown."""

    def test_save(self) -> None:
        tm._state["seq"] = 7
        a = self.add(tid=1, session="tab-1")  # attach client: stopped, not saved
        b = self.add(tid=2, start=4)
        b.buf += b"out"
        c = self.add(tid=3, code=0)
        with (
            mock.patch.object(tm.os, "kill") as kill,
            mock.patch.object(tm.os, "waitpid", return_value=(a.pid, 0)),
        ):
            s = tm.save_state()
        kill.assert_called_once_with(a.pid, signal.SIGTERM)
        self.assertEqual(s["seq"], 7)
        self.assertEqual([d["id"] for d in s["terms"]], [2, 3])
        d = s["terms"][0]
        self.assertEqual(
            (d["pid"], d["master"], d["start"], d["code"], base64.b64decode(d["buf"])),
            (b.pid, b.master, 4, None, b"out"),
        )
        self.assertTrue(os.get_inheritable(b.master))
        self.assertFalse(os.get_inheritable(c.master))

    def test_save_kill_hard(self) -> None:
        a = self.add(tid=1, session="tab-1")
        with (
            mock.patch.object(tm.os, "kill") as kill,
            mock.patch.object(tm.os, "waitpid", return_value=(0, 0)) as wp,
            mock.patch.object(tm.time, "sleep"),
        ):
            tm.save_state()
        self.assertEqual(
            kill.call_args_list,
            [mock.call(a.pid, signal.SIGTERM), mock.call(a.pid, signal.SIGKILL)],
        )
        self.assertEqual(wp.call_args, mock.call(a.pid, 0))

    def test_save_gone(self) -> None:
        self.add(tid=1, session="tab-1")
        self.add(tid=2, session="tab-2", code=0)  # exited: left alone
        with mock.patch.object(tm.os, "kill", side_effect=ProcessLookupError) as kill:
            self.assertEqual(tm.save_state()["terms"], [])
        kill.assert_called_once()

    def test_restore(self) -> None:
        r1, w1 = os.pipe()
        r2, w2 = os.pipe()
        self.fds += [w1, w2]
        os.set_inheritable(r1, True)
        state = {
            "seq": 9,
            "terms": [
                {
                    "id": 4,
                    "title": "a",
                    "cwd": str(WS),
                    "pid": 1,
                    "master": r1,
                    "start": 3,
                    "code": None,
                    "buf": base64.b64encode(b"hi").decode(),
                },
                {
                    "id": 5,
                    "title": "b",
                    "cwd": "/x",
                    "pid": 2,
                    "master": r2,
                    "start": 0,
                    "code": 1,
                    "buf": "",
                },
            ],
        }
        with mock.patch.object(tm.threading, "Thread") as th:
            tm.restore_state(state)
        self.assertEqual(tm._state["seq"], 9)
        t = tm.TERMS[4]
        self.assertEqual(
            (t.title, t.cwd, bytes(t.buf), t.start, t.code), ("a", WS, b"hi", 3, None)
        )
        self.assertFalse(os.get_inheritable(r1))
        self.assertEqual(th.call_count, 1)  # only the running one is pumped
        self.assertEqual(tm.TERMS[5].code, 1)

    def test_roundtrip(self) -> None:
        b = self.add(tid=2)
        b.buf += b"abc"
        s = tm.save_state()
        tm.TERMS.clear()
        with mock.patch.object(tm.threading, "Thread"):
            tm.restore_state(s)
        self.assertEqual(bytes(tm.TERMS[2].buf), b"abc")
        tm.TERMS[2].wfd = b.wfd

    def test_project_close(self) -> None:
        """Closing a project kills its tmux server and drops only its tabs."""
        self.add(tid=1, pid=11)
        self.add(tid=2, pid=12, session="tab-2")
        other = self.add(tid=3, pid=13, session="tab-3", project="other")
        with (
            mock.patch.object(tm, "tmux") as tx,
            mock.patch.object(tm.os, "killpg") as kp,
            mock.patch.object(tm.threading, "Timer"),
        ):
            tm.project_close("")
        self.assertEqual(tx.call_args_list[0], mock.call("", "kill-server"))
        self.assertNotIn(mock.call("other", "kill-server"), tx.call_args_list)
        kp.assert_called_once_with(11, signal.SIGHUP)
        self.assertEqual(list(tm.TERMS), [3])
        self.assertIs(tm.TERMS[3], other)

    def test_project_close_gone(self) -> None:
        self.add(tid=1)
        with (
            mock.patch.object(tm, "tmux"),
            mock.patch.object(tm.os, "killpg", side_effect=ProcessLookupError),
            mock.patch.object(tm.threading, "Timer"),
        ):
            tm.project_close("")
        self.assertEqual(tm.TERMS, {})


class Routes(Base):
    """POST routes pass the body fields on."""

    def test_routes(self) -> None:
        P = tm.POST
        with mock.patch.object(tm, "start_agent", return_value={"a": 1}) as sa:
            self.assertEqual(
                P["/agent"]({"kind": "repo", "name": "r", "extra": "e", "agent": "pi"}),
                {"a": 1},
            )
            sa.assert_called_with("repo", "r", "e", "pi", "", "")
            P["/agent"]({"project": "p", "parent": "tab-1"})
            sa.assert_called_with("", "", "", "", "p", "tab-1")
        with mock.patch.object(tm, "report", return_value={}) as f:
            P["/agent/report"]({"project": "p", "from": "tab-2", "to": "tab-1", "message": "m"})
            f.assert_called_with("p", "tab-2", "tab-1", "m")
        with mock.patch.object(tm, "start_shell", return_value={}) as ss:
            P["/shell"]({"project": "p"})
            ss.assert_called_once_with("p")
        with mock.patch.object(tm, "use_agent", return_value={}) as ua:
            P["/agent/use"]({"agent": "pi"})
            ua.assert_called_with("pi")
        with mock.patch.object(tm, "term_input", return_value={}) as f:
            P["/term/input"]({"id": "3", "data": "x"})
            f.assert_called_with(3, "x", "")
        with mock.patch.object(tm, "term_resize", return_value={}) as f:
            P["/term/resize"]({"id": 3, "cols": "80", "rows": 24, "cid": "c"})
            f.assert_called_with(3, 80, 24, "c")
        with mock.patch.object(tm, "term_close", return_value={}) as f:
            P["/term/close"]({"id": 3})
            f.assert_called_with(3)
        with mock.patch.object(tm, "term_rename", return_value={}) as f:
            P["/term/rename"]({"id": 3, "name": "n"})
            f.assert_called_with(3, "n")
        with mock.patch.object(tm, "term_redraw", return_value={}) as f:
            P["/term/redraw"]({"id": 3})
            f.assert_called_with(3)
        with self.assertRaises(KeyError):
            P["/term/input"]({"id": 3})

    def test_registered(self) -> None:
        self.assertIn(tm.status_loop, tm.THREADS)
        for k in ["xterm.js", "xterm.css", "addon-fit.js"]:
            self.assertIn(k, core.STATIC)
        self.assertIn("/term/input", core.POST)


class PiAgent(unittest.TestCase):
    """pi's Agent definition."""

    def test_cmd(self) -> None:
        a = pi.AGENT
        self.assertEqual(a.cmd("t", ""), ["pi", "-n", "t"])
        self.assertEqual(a.cmd("t", "go"), ["pi", "-n", "t", "go"])
        self.assertEqual(a.rules, ("--append-system-prompt", "{}"))
        self.assertEqual(a.resume, ("--continue",))
        self.assertIs(core.AGENTS["pi"], a)


if __name__ == "__main__":
    unittest.main()
