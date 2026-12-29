import json
import unittest
from pathlib import Path
from unittest import mock

from dash import core
from dash.agents import Ctx
from dash.agents import claude as claude_agent
from dash.agents.claude import ARGS, ClaudeAdapter
from dash.ext import claude
from dash.transcript import Transcript


class AgentDef(unittest.TestCase):
    """Claude's Agent definition: a chat, never a terminal tab."""

    def test_definition(self) -> None:
        a = claude.AGENT
        self.assertIs(core.AGENTS["claude"], a)
        self.assertIs(a.make, ClaudeAdapter)
        self.assertEqual((a.program, a.modes, a.login, a.recommended), (("claude",), ClaudeAdapter.modes, "claude auth login", True))


class Argv(unittest.TestCase):
    """The command line of a Claude Code chat."""

    def adapter(self, session: str = "", mode: str = "", system_file=None, mcp=None, custom=None, model: str = "", effort: str = "") -> ClaudeAdapter:
        ctx = Ctx("claude", "p", Path("/w"), "chat-1", "", "sys", system_file, mcp or {}, {}, custom or (lambda argv: argv), mode, session, model, effort)
        link = mock.Mock(transcript=Transcript())
        return ClaudeAdapter(ctx, link)

    def test_plain(self) -> None:
        self.assertEqual(self.adapter().argv(), ["claude", *ARGS])
        self.assertIn("--permission-prompt-tool", self.adapter().argv())

    def test_config_args_and_permission_mode(self) -> None:
        with mock.patch.dict(claude_agent.core.conf("claude"), {"args": ["--model", "x"], "permission_mode": "plan"}):
            self.assertEqual(self.adapter().argv(), ["claude", "--model", "x", *ARGS, "--permission-mode", "plan"])
            self.assertEqual(self.adapter(mode="acceptEdits").argv()[-2:], ["--permission-mode", "acceptEdits"])  # the tab's wins

    def test_system_prompt_mcp_and_resume(self) -> None:
        a = self.adapter(session="S1", system_file=Path("/s/p.md"), mcp={"dashboard": {"command": "x", "args": []}})
        argv = a.argv()
        self.assertEqual(argv[argv.index("--append-system-prompt-file") + 1], "/s/p.md")
        self.assertEqual(json.loads(argv[argv.index("--mcp-config") + 1]), {"mcpServers": {"dashboard": {"command": "x", "args": []}}})
        self.assertEqual(argv[argv.index("--allowedTools") + 1], "mcp__dashboard")  # its own tools run without asking
        self.assertEqual(argv[-2:], ["--resume", "S1"])
        self.assertNotIn("--allowedTools", self.adapter(mcp={"web": {"url": "https://x"}}).argv())  # servers added by the user still ask
        a.link.transcript.session_id = "S2"  # the conversation as it is now
        self.assertEqual(a.argv()[-1], "S2")

    def test_the_command_saved_in_settings_comes_last(self) -> None:
        a = self.adapter(custom=lambda argv: ["/usr/bin/env", "A=1", *argv])
        self.assertEqual(a.argv()[:3], ["/usr/bin/env", "A=1", "claude"])

    def test_the_picked_model_and_effort_are_flags(self) -> None:
        argv = self.adapter(model="opus", effort="high").argv()
        self.assertEqual((argv[argv.index("--model") + 1], argv[argv.index("--effort") + 1]), ("opus", "high"))
        self.assertEqual(self.adapter(model="opus").argv().count("--effort"), 0)
        argv = self.adapter(model="default", effort="low").argv()
        self.assertNotIn("--model", argv)  # the default is what no flag says
        self.assertEqual(argv[argv.index("--effort") + 1], "low")
        self.assertNotIn("--model", self.adapter().argv())

    def test_picks_are_remembered_for_the_next_run(self) -> None:
        a = self.adapter(model="opus")
        a.set_model("haiku", "")
        self.assertEqual(a.argv().count("--model"), 1)
        self.assertEqual(a.argv()[a.argv().index("--model") + 1], "haiku")

    def test_a_running_process_is_told_what_changed(self) -> None:
        a = self.adapter(model="opus", effort="high")
        a.sess = mock.Mock(alive=True)
        a.set_model("opus", "low")
        a.sess.set_model.assert_not_called()
        a.sess.set_effort.assert_called_once_with("low")
        a.sess.reset_mock()
        a.set_model("haiku", "low")
        a.sess.set_model.assert_called_once_with("haiku")
        a.sess.set_effort.assert_not_called()

    def test_no_process_no_request(self) -> None:
        a = self.adapter()
        a.sess = mock.Mock(alive=False)
        a.set_model("opus", "high")
        a.sess.set_model.assert_not_called()
        a.sess.set_effort.assert_not_called()

    def test_mode_changes_are_remembered_for_the_next_run(self) -> None:
        a = self.adapter()
        a.set_mode("plan")
        self.assertEqual(a.argv()[-2:], ["--permission-mode", "plan"])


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


if __name__ == "__main__":
    unittest.main()


class Models(unittest.TestCase):
    """The models the account offers, as Claude Code lists them at its start."""

    FAKE = str(Path(__file__).resolve().parent / "fake_claude.py")

    def ctx(self, custom=None) -> Ctx:
        return Ctx("claude", "p", Path("."), "chat-1", "", "", None, {}, dict(__import__("os").environ), custom or (lambda argv: argv))

    def test_listed(self) -> None:
        with mock.patch.object(claude_agent, "PROGRAM", [self.FAKE, "--dash"]):
            found = claude_agent.models(self.ctx())
        self.assertEqual([m["id"] for m in found], ["default", "opus", "haiku"])
        self.assertEqual((found[0]["label"], found[0]["default"], found[0]["efforts"]), ("Default (recommended)", True, ["low", "medium", "high"]))
        self.assertEqual(found[2]["efforts"], [])
        self.assertEqual(set(found[0]), {"id", "label", "efforts", "effort", "default", "note"})

    def test_the_command_line_saved_in_settings_applies(self) -> None:
        seen = []
        with mock.patch.object(claude_agent, "PROGRAM", [self.FAKE, "--dash"]):
            claude_agent.models(self.ctx(lambda argv: seen.append(list(argv)) or argv))
        self.assertEqual(seen[0][:2], [self.FAKE, "--dash"])
        self.assertNotIn("--resume", seen[0])
        self.assertNotIn("--mcp-config", seen[0])  # no tools to start for a list

    def test_a_program_that_is_not_there(self) -> None:
        with mock.patch.object(claude_agent, "PROGRAM", ["/no/such/claude"]), self.assertRaises(claude_agent.RpcError) as e:
            claude_agent.models(self.ctx())
        self.assertIn("cannot start", str(e.exception))

    def test_a_program_that_ends_without_a_list(self) -> None:
        with mock.patch.object(claude_agent, "PROGRAM", ["/bin/sh", "-c", "echo 'Not logged in' >&2; exit 1", "x"]), self.assertRaises(claude_agent.RpcError) as e:
            claude_agent.models(self.ctx())
        self.assertIn("Not logged in", str(e.exception))

    def test_the_effort_clears_with_none(self) -> None:
        s = claude_agent.Session(["x"], Path("."), {}, lambda m: None, lambda c, e: None)
        s.write = mock.Mock()
        s.set_effort("")
        self.assertEqual(s.write.call_args[0][0]["request"], {"subtype": "apply_flag_settings", "settings": {"effortLevel": None}})
        s.set_model("")
        self.assertEqual(s.write.call_args[0][0]["request"], {"subtype": "set_model"})
        s.set_model("opus")
        self.assertEqual(s.write.call_args[0][0]["request"], {"subtype": "set_model", "model": "opus"})
