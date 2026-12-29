import base64
import json
import os
import re
import signal
import subprocess
import time
import unittest
from pathlib import Path
from unittest import mock

from dash import core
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
        t = self.add(session="tab-3")
        self.assertIn("attach -t tab-3", tm.attach_line(t))
        self.assertTrue(tm.attach_line(t).endswith("# t"))
        t.name = "mine"
        self.assertTrue(tm.attach_line(t).endswith("# mine"))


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

    def test_tmux(self) -> None:
        def fake_open(tid, title, cwd, cmd, session="", name="", project="", **_):
            tm.TERMS[tid] = term(tid, title=title, session=session)
            return tid

        with (
            mock.patch.object(tm, "tmux", return_value=(0, "")) as tx,
            mock.patch.object(tm, "open_pty", side_effect=fake_open),
            mock.patch("builtins.print"),
        ):
            tid = tm.spawn("x", WS, ["bash"])
        first = tx.call_args_list[0][0]
        self.assertEqual(first[:5], ("", "new-session", "-d", "-s", f"tab-{tid}"))
        self.assertEqual(first[-1], "bash")
        self.assertEqual(first[5:7], ("-x", "120"))
        opts = {c[0][4]: c[0][5] for c in tx.call_args_list[1:]}
        self.assertEqual(opts, {"@title": "x"})
        self.assertEqual(tm.TERMS[tid].session, f"tab-{tid}")

    def test_tmux_fails(self) -> None:
        with (
            mock.patch.object(tm, "tmux", return_value=(1, "boom")),
            self.assertRaisesRegex(RuntimeError, "tmux: boom"),
        ):
            tm.spawn("x", WS, ["bash"])

    def test_no_project(self) -> None:
        with self.assertRaisesRegex(ValueError, "no open project"):
            tm.spawn("x", Path("/"), ["bash"])

    def test_seq_grows(self) -> None:
        with (
            mock.patch.object(tm, "tmux", return_value=(0, "")),
            mock.patch.object(tm, "open_pty", side_effect=lambda tid, *a, **k: tm.TERMS.setdefault(tid, term(tid, session=f"tab-{tid}")) and tid),
            mock.patch("builtins.print"),
        ):
            a, b = tm.spawn("a", WS, ["x"]), tm.spawn("b", WS, ["x"])
        self.assertEqual(b, a + 1)

    def test_open_pty(self) -> None:
        proc = mock.Mock(pid=4242)
        with (
            mock.patch.object(tm.subprocess, "Popen", return_value=proc) as po,
            mock.patch.object(tm.threading, "Thread") as th,
        ):
            tid = tm.open_pty(5, "t", WS, ["bash"], "tab-5", "n")
        self.assertEqual(tid, 5)
        t = tm.TERMS[5]
        self.assertEqual(
            (t.pid, t.session, t.name, t.proc),
            (4242, "tab-5", "n", proc),
        )
        self.assertTrue(t.tty.startswith("/dev/"))
        self.assertEqual(po.call_args.kwargs["cwd"], WS)
        self.assertTrue(po.call_args.kwargs["start_new_session"])
        th.return_value.start.assert_called_once()
        self.assertEqual(th.call_args.kwargs["args"], (t,))

    def test_adopt_no_server(self) -> None:
        with (
            mock.patch.object(tm, "tmux", return_value=(1, "no server")),
            mock.patch.object(tm, "open_pty") as op,
        ):
            tm.adopt("")
        op.assert_not_called()

    def test_adopt(self) -> None:
        self.add(tid=2, session="tab-2")
        tm._state["seq"] = 0
        out = (
            "tab-2\tknown\t/x\t\t\t\t\n"  # already attached
            "tab-9\tshell\t/w\tnm\t100\t200\twhat it does\n"
            "tab-4\tshell\t\t\t\t\t\n"  # no path
            "tab-5\told\t/y\n"  # short line
            "other\tx\t/q\t\t\t\t"  # not ours
        )
        with (
            mock.patch.object(tm, "tmux", return_value=(0, out)),
            mock.patch.object(tm, "open_pty") as op,
        ):
            tm.adopt("")
        calls = {c[0][0]: c[0] for c in op.call_args_list}
        self.assertEqual(sorted(calls), [4, 5, 9])
        self.assertEqual(calls[9][1:], ("shell", Path("/w"), [*tm.tmux_cmd(""), "attach", "-t", "tab-9"], "tab-9", "nm", ""))
        self.assertEqual(next(c[1] for c in op.call_args_list if c[0][0] == 9), {"born": 100.0, "active": 200.0, "desc": "what it does"})
        self.assertEqual(calls[4][2], WS)  # no path: the project folder
        self.assertEqual(calls[4][5], "")
        self.assertEqual(calls[5][5], "")
        self.assertEqual(tm._state["seq"], 9)

    def test_adopt_taken_id(self) -> None:
        """A session number another project's tab has gets the next free id; the session keeps its name."""
        self.add(tid=3, session="tab-3", project="other")
        tm._state["seq"] = 3
        with (
            mock.patch.object(tm, "tmux", return_value=(0, "tab-3\tx\t/w\t-\t\t\ntab-1\ty\t/w\t-\t\t\n")),
            mock.patch.object(tm, "open_pty") as op,
        ):
            tm.adopt("")
        calls = {c[0][4]: c[0][0] for c in op.call_args_list}
        self.assertEqual(calls, {"tab-3": 4, "tab-1": 1})
        self.assertEqual(tm._state["seq"], 4)

    def test_start(self) -> None:
        self.add(tid=2, session="tab-2")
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

    def test_redraw_skip(self) -> None:
        t = self.add(code=0)
        with mock.patch.object(tm, "tmux") as tx:
            self.assertEqual(tm.term_redraw(t.id), {})
            self.assertEqual(tm.term_redraw(99), {})
        tx.assert_not_called()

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

    def test_rename_unknown(self) -> None:
        with mock.patch.object(tm, "tmux") as tx:
            tm.term_rename(99, "y")
        tx.assert_not_called()

    def test_close_tmux(self) -> None:
        t = self.add(session="tab-1")
        with mock.patch.object(tm, "tmux") as tx:
            tm.term_close(t.id)
        self.assertNotIn(t.id, tm.TERMS)
        tx.assert_called_once_with("", "kill-session", "-t", "tab-1")
        os.close(t.master), os.close(t.wfd)

    def test_close_unknown(self) -> None:
        self.assertEqual(tm.term_close(99), {})


class Events(Base):
    """term_events and sse: what each page gets."""

    def test_flow(self) -> None:
        t = self.add(tid=1, title="T", session="s")
        t.buf += b"old"
        sent, exited, status, sizes = {}, set(), {}, {}
        msgs = tm.term_events(sent, exited, status, sizes)
        kinds = [m[0] for m in msgs]
        self.assertEqual(kinds, ["term", "status"])  # no replay of old output
        self.assertEqual(
            msgs[0][1],
            {"id": 1, "title": "T", "cwd": str(WS), "project": "", "session": "s"},
        )
        self.assertEqual(tm.term_events(sent, exited, status, sizes), [])
        t.buf += b"new"
        t.size = (80, 24)
        t.cmd = "less"
        msgs = dict(tm.term_events(sent, exited, status, sizes))
        self.assertEqual(base64.b64decode(msgs["out"]["b64"]), b"new")
        self.assertEqual(msgs["size"], {"id": 1, "cols": 80, "rows": 24})
        self.assertEqual(msgs["status"]["cmd"], "less")
        t.desc, t.born, t.active = "mine", 1.0, 2.0
        st = dict(tm.term_events(sent, exited, status, sizes))["status"]
        self.assertEqual((st["desc"], st["born"], st["active"]), ("mine", 1.0, 2.0))
        self.assertNotIn("st", st)  # shells have no state of their own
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
                {1: (t.cmd, t.path, t.name, t.desc, t.born, t.active)},
                {},
            )
        )
        self.assertEqual(base64.b64decode(msgs["out"]["b64"]), b"xyz")
        self.assertEqual(sent[1], 8)

    def test_sse(self) -> None:
        client = {}
        self.assertEqual(tm.sse(client), [])
        self.assertEqual(set(client), {"sent", "exited", "status", "sizes"})

class State(Base):
    """stop() before a self-reload, and closing a project."""

    def test_stop(self) -> None:
        a = self.add(tid=1, session="tab-1")
        self.add(tid=2, session="tab-2", code=0)  # exited: left alone
        with (
            mock.patch.object(tm.os, "kill") as kill,
            mock.patch.object(tm.os, "waitpid", return_value=(a.pid, 0)),
        ):
            tm.stop()
        kill.assert_called_once_with(a.pid, signal.SIGTERM)

    def test_stop_kill_hard(self) -> None:
        a = self.add(tid=1, session="tab-1")
        with (
            mock.patch.object(tm.os, "kill") as kill,
            mock.patch.object(tm.os, "waitpid", return_value=(0, 0)) as wp,
            mock.patch.object(tm.time, "sleep"),
        ):
            tm.stop()
        self.assertEqual(
            kill.call_args_list,
            [mock.call(a.pid, signal.SIGTERM), mock.call(a.pid, signal.SIGKILL)],
        )
        self.assertEqual(wp.call_args, mock.call(a.pid, 0))

    def test_stop_gone(self) -> None:
        self.add(tid=1, session="tab-1")
        with mock.patch.object(tm.os, "kill", side_effect=ProcessLookupError) as kill:
            tm.stop()
        kill.assert_called_once()

    def test_project_close(self) -> None:
        """Closing a project kills its tmux server and drops only its tabs."""
        self.add(tid=2, pid=12, session="tab-2")
        other = self.add(tid=3, pid=13, session="tab-3", project="other")
        with mock.patch.object(tm, "tmux") as tx:
            tm.project_close("")
        self.assertEqual(tx.call_args_list[0], mock.call("", "kill-server"))
        self.assertNotIn(mock.call("other", "kill-server"), tx.call_args_list)
        self.assertEqual(list(tm.TERMS), [3])
        self.assertIs(tm.TERMS[3], other)


class Routes(Base):
    """POST routes pass the body fields on."""

    def test_routes(self) -> None:
        P = tm.POST
        self.assertNotIn("/agent", P)  # agents are chats now (ext/chat.py)
        with mock.patch.object(tm, "start_shell", return_value={}) as ss:
            P["/shell"]({"project": "p"})
            ss.assert_called_once_with("p")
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
        self.assertIn(tm.refresh_loop, tm.THREADS)
        for k in ["xterm.js", "xterm.css", "addon-fit.js"]:
            self.assertIn(k, core.STATIC)
        self.assertIn("/term/input", core.POST)


