import io
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from dash import mcp
from tests import WS


class Reply(unittest.TestCase):
    """reply answers the JSON-RPC methods an MCP client sends."""

    def test_initialize(self) -> None:
        r = mcp.reply({"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}})
        self.assertEqual(r["id"], 1)
        self.assertEqual(r["result"]["protocolVersion"], "2025-03-26")  # the client's version back
        self.assertEqual(r["result"]["serverInfo"]["name"], "dashboard")
        self.assertIn("never into a page", r["result"]["instructions"])

    def test_tools(self) -> None:
        tools = mcp.reply({"id": 2, "method": "tools/list"})["result"]["tools"]
        self.assertEqual([t["name"] for t in tools], ["task_list", "task_new", "task_status", "note_list", "note_new", "search", "tab_new", "check"])
        new = next(t for t in tools if t["name"] == "task_new")["inputSchema"]
        self.assertEqual(new["required"], ["title"])
        self.assertEqual(new["properties"]["status"]["enum"], ["backlog", "todo", "doing"])

    def test_call(self) -> None:
        with mock.patch.object(mcp, "call", return_value=("out", False)) as call:
            r = mcp.reply({"id": 3, "method": "tools/call", "params": {"name": "check", "arguments": {"fix": True}}})
        call.assert_called_once_with("check", {"fix": True})
        self.assertEqual(r["result"], {"content": [{"type": "text", "text": "out"}], "isError": False})

    def test_other(self) -> None:
        self.assertIsNone(mcp.reply({"method": "notifications/initialized"}))
        self.assertEqual(mcp.reply({"id": 4, "method": "ping"})["result"], {})
        for m in ({"id": 5, "method": "nope"}, {"id": 6, "method": "tools/call", "params": {"name": "rm"}}):
            self.assertEqual(mcp.reply(m)["error"]["code"], -32601)


class Call(unittest.TestCase):
    """call runs the action in dash/notes.py with the tool's arguments."""

    def run_tool(self, name: str, args: dict, fn: str, effect=None) -> tuple[tuple, tuple[str, bool]]:
        with mock.patch.object(mcp, "here", return_value="r"), mock.patch.object(mcp.notes, fn, return_value="out", side_effect=effect) as f:
            res = mcp.call(name, args)
        return f.call_args[0], res

    def test_args(self) -> None:
        cases = [
            ("task_list", {}, "task_list", ("r", False)),  # the agent's repo by default
            ("task_list", {"repo": "*", "all": True}, "task_list", (None, True)),
            ("task_new", {"title": "T", "status": "backlog", "tags": "a", "body": "b", "repo": ""}, "task_new", ("T", "", "backlog", "a", "b")),
            ("task_status", {"task": "#3", "state": "done"}, "task_status", ("#3", "done")),
            ("note_list", {"repo": "x"}, "note_list", ("x",)),
            ("note_new", {"title": "P"}, "note_new", ("P", "r", "", "")),
            ("search", {"query": "q"}, "search", ("q", None, "")),  # all scopes by default
            ("search", {"query": "q", "repo": "", "kind": "task"}, "search", ("q", "", "task")),
            ("check", {"fix": True}, "check", (True,)),
        ]
        for name, args, fn, want in cases:
            got, res = self.run_tool(name, args, fn)
            self.assertEqual((got, res), (want, ("out", False)), name)

    def test_errors(self) -> None:
        self.assertEqual(self.run_tool("task_status", {}, "task_status", mcp.notes.Fail("no task #9"))[1], ("no task #9", True))
        self.assertEqual(self.run_tool("check", {}, "check", KeyError("x"))[1], ("KeyError: 'x'", True))


class Here(unittest.TestCase):
    """here: the repo the server runs in, else the project."""

    def test_here(self) -> None:
        d = Path(tempfile.mkdtemp(dir=WS))
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        repo = d / "r"
        (repo / "sub").mkdir(parents=True)
        with mock.patch.object(mcp, "repos", return_value={"r": repo}):
            for cwd, want in ((repo, "r"), (repo / "sub", "r"), (d, "")):
                with mock.patch.object(mcp.Path, "cwd", return_value=cwd):
                    self.assertEqual(mcp.here(), want, cwd)


class Serve(unittest.TestCase):
    """serve answers one JSON line per request and skips the rest."""

    def test_serve(self) -> None:
        lines = '{"id": 1, "method": "ping"}\nnot json\n[1]\n{"method": "notifications/initialized"}\n'
        out = io.StringIO()
        with self.stdin(lines) as stdin, mock.patch.object(mcp.sys, "stdin", stdin), mock.patch.object(mcp.sys, "stdout", out):
            mcp.serve()
        self.assertEqual([json.loads(l) for l in out.getvalue().splitlines()], [{"jsonrpc": "2.0", "id": 1, "result": {}}])

    def stdin(self, text: str, close: bool = True) -> io.TextIOWrapper:
        """A pipe with text in it, as stdin (serve reads its fd)."""
        r, w = os.pipe()
        os.write(w, text.encode())
        if close:
            os.close(w)
        else:
            self.addCleanup(os.close, w)
        return os.fdopen(r)

    def test_restart(self) -> None:
        """Idle with new code that loads: exec itself; new code that does not load: keep running."""
        with (
            self.stdin("", close=False) as stdin,
            mock.patch.object(mcp.sys, "stdin", stdin),
            mock.patch.object(mcp, "RESTART_EVERY", 0),
            mock.patch.object(mcp.core, "build", side_effect=["1", "2", "2", "3", "3"]),
            mock.patch.object(mcp.core, "run", side_effect=[(1, "broken"), (0, "")]) as run,
            mock.patch.object(mcp.os, "execv", side_effect=SystemExit) as ex,
            self.assertRaises(SystemExit),
        ):
            mcp.serve()
        self.assertEqual(run.call_count, 2)
        ex.assert_called_once()
