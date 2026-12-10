import json
import unittest
from unittest import mock

from dash.ext import pi


class Mcp(unittest.TestCase):
    """mcp_servers parses `pi mcp list --json`."""

    def test_list(self) -> None:
        raw = json.dumps({"servers": [
            {"name": "good", "scope": "global", "state": "connected", "tools": ["a", "b"]},
            {"name": "bad", "scope": "project", "state": "failed", "tools": [], "error": "ENOENT"},
        ], "errors": []})
        with mock.patch.object(pi, "run", return_value=(1, "warning\n" + raw)) as run:
            out = pi.mcp_servers()
        self.assertEqual(run.call_args[0][0], ["pi", "mcp", "list", "--json"])
        self.assertEqual(out, [
            {"name": "good", "st": "ok", "detail": "connected", "where": "2 tools · global"},
            {"name": "bad", "st": "bad", "detail": "ENOENT", "where": "0 tools · project"},
        ])
        self.assertIs(pi.AGENT.mcp, pi.mcp_servers)

    def test_none_and_errors(self) -> None:
        cases = {"No MCP servers configured. Add them to x": [], "pi: not found": "pi: not found", "{bad": "{bad", "{}": "{}"}
        for raw, want in cases.items():
            with mock.patch.object(pi, "run", return_value=(0, raw)):
                self.assertEqual(pi.mcp_servers(), want, raw)
