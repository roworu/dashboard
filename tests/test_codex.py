import os
import unittest
from pathlib import Path
from unittest import mock

from tests import WS  # noqa: F401 (harness first)
from tests.test_chat import Base, until

from dash import core
from dash.agents import codex
from dash.agents.codex import CodexAdapter
from dash.ext import chat

FAKE = Path(__file__).resolve().parent / "fake_codex.py"
REAL_ARGV = CodexAdapter.argv  # before a test puts the fake in its place


class Helpers(unittest.TestCase):
    def test_unwrap_the_shell(self) -> None:
        self.assertEqual(codex.unwrap("/bin/zsh -lc 'ls -la'"), "ls -la")
        self.assertEqual(codex.unwrap("bash -c \"echo hi\""), "echo hi")
        self.assertEqual(codex.unwrap("ls"), "ls")

    def test_mcp_outcome(self) -> None:
        self.assertEqual(codex.mcp_outcome({"result": {"content": [{"type": "text", "text": "a"}, {"type": "text", "text": "b"}]}, "status": "completed"}), ("a\nb", False))
        self.assertEqual(codex.mcp_outcome({"result": {"structuredContent": {"n": 1}}, "status": "completed"}), ('{"n": 1}', False))
        self.assertEqual(codex.mcp_outcome({"error": {"message": "nope"}}), ("nope", True))
        self.assertEqual(codex.mcp_outcome({"result": {"content": [], "isError": True}, "status": "completed"})[1], True)
        self.assertEqual(codex.mcp_outcome({"status": "failed"})[1], True)

    def test_thread_config(self) -> None:
        ctx = mock.Mock(mcp={"dashboard": {"command": "py", "args": ["x"], "env": {"A": "1"}}, "web": {"url": "https://x/mcp"}, "bad": {}})
        cfg = codex.thread_config(ctx)
        self.assertEqual(cfg["mcp_servers.dashboard"], {"command": "py", "args": ["x"], "env": {"A": "1"}, "default_tools_approval_mode": "approve", "tool_timeout_sec": 86400})
        self.assertEqual(cfg["mcp_servers.web"]["url"], "https://x/mcp")
        self.assertEqual(sorted(cfg), ["mcp_servers.dashboard", "mcp_servers.web"])

    def test_it_is_registered_like_claude(self) -> None:
        a = core.AGENTS["codex"]
        self.assertEqual((a.label, a.program, a.login, a.recommended), ("Codex", ("codex",), "codex login", True))
        self.assertIs(a.make, CodexAdapter)

    def test_signed_out_and_limits_are_said_in_words(self) -> None:
        a = CodexAdapter(mock.Mock(), mock.Mock())
        self.assertIn("run codex login in a shell tab", a.user_error("Unauthorized: not logged in"))
        self.assertIn("hit your plan's Codex limit", a.user_error("usage limit exceeded"))
        self.assertEqual(a.user_error("boom"), "Codex: boom")


class CodexBase(Base):
    """Chats with the fake Codex app-server."""

    def setUp(self) -> None:
        super().setUp()
        ag = core.Agent("fake-codex", "Codex", make=CodexAdapter, program=("codex",), models=codex.models)
        for p in (mock.patch.dict(core.AGENTS, {"fake-codex": ag}),
                  mock.patch.object(CodexAdapter, "argv", lambda self: self.ctx.custom([str(FAKE), "app-server"]))):
            p.start()
            self.addCleanup(p.stop)

    def start(self, prompt: str = "", parent: str = "") -> chat.Chat:
        return chat.CHATS[chat.start_agent("root", "", prompt, "fake-codex", "", parent)["chat"]]

    def received(self, method: str) -> list[dict]:
        return [r["params"] for r in self.runs() if r.get("received") == method]

    def done(self, c: chat.Chat, n: int) -> None:
        until(lambda: c.tr.state == "idle" and len(c.tr.items) >= n, f"{n} items")

    def tool(self, c: chat.Chat) -> dict:
        return next(i for i in c.tr.items if i["k"] == "tool")


class Turns(CodexBase):
    def test_a_message_gets_an_answer(self) -> None:
        c = self.start("hi")
        self.done(c, 2)
        self.assertEqual(self.texts(c), ["hi", "got: hi"])
        self.assertEqual((c.tr.session_id, c.tr.state), ("fake-thread-1", "idle"))
        self.assertEqual(self.runs()[0]["start"], ["app-server"])

    def test_the_thread_is_set_up_with_the_dashboards_prompt_and_tools(self) -> None:
        c = self.start("hi")
        self.done(c, 2)
        (t,) = self.received("thread/start")
        self.assertEqual((t["approvalPolicy"], t["sandbox"], t["cwd"], t["ephemeral"]), ("untrusted", "workspace-write", str(WS), False))
        self.assertTrue(t["developerInstructions"].startswith("# ws project"))
        self.assertEqual(t["config"]["mcp_servers.dashboard"]["env"], {"DASHBOARD_TAB": c.session, "DASHBOARD_PARENT": ""})
        self.assertEqual([r["clientInfo"]["name"] for r in self.received("initialize")], ["dashboard"])
        self.assertEqual(len(self.received("initialized")), 1)

    def test_the_next_turn_resumes_the_thread(self) -> None:
        c = self.start("hi")
        self.done(c, 2)
        chat.send(c, "again")
        until(lambda: self.texts(c)[-1] == "got: again", "second answer")
        self.assertEqual(len(self.received("thread/start")), 1)
        (r,) = self.received("thread/resume")
        self.assertEqual(r["threadId"], "fake-thread-1")
        self.assertEqual([p["input"][0]["text"] for p in self.received("turn/start")], ["hi", "again"])

    def test_a_thread_codex_no_longer_has_is_started_again(self) -> None:
        c = self.start()
        c.tr.session_id = "gone"
        chat.send(c, "hi")
        self.done(c, 2)
        self.assertEqual(len(self.received("thread/start")), 1)
        self.assertEqual(c.tr.session_id, "fake-thread-1")

    def test_a_failed_turn_says_why(self) -> None:
        c = self.start("fail")
        until(lambda: c.tr.state == "idle" and c.tr.items[-1]["k"] == "note", "the note")
        self.assertEqual((c.tr.items[-1]["level"], c.tr.items[-1]["text"]), ("err", "Codex: boom"))

    def test_an_agent_that_dies_says_so(self) -> None:
        c = self.start("die")
        until(lambda: c.tr.state == "idle" and c.tr.items[-1]["k"] == "note", "the end")
        self.assertIn("fake codex: it broke", c.tr.items[-1]["text"])
        chat.send(c, "hi")
        until(lambda: self.texts(c)[-1] == "got: hi", "answer")

    def test_not_installed(self) -> None:
        with mock.patch.object(CodexAdapter, "argv", REAL_ARGV), mock.patch("dash.agents.codex.find", return_value=None):
            c = self.start("hi")
            until(lambda: c.tr.state == "idle" and c.tr.items[-1]["k"] == "note", "the note")
        self.assertIn("Codex is not installed here", c.tr.items[-1]["text"])

    def test_other_agents_variables_are_not_passed_on(self) -> None:
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "x", "CLAUDE_CODE": "y"}):
            c = self.start("hi")
            self.done(c, 2)
        self.assertEqual(self.runs()[0]["others"], [])

    def test_the_dashboards_tool_call_is_shown(self) -> None:
        c = self.start("mcp")
        self.done(c, 2)
        t = self.tool(c)
        self.assertEqual((t["name"], t["server"], t["status"], t["result"]), ("task_list", "dashboard", "ok", "no tasks"))


class Approvals(CodexBase):
    def test_allow_a_command(self) -> None:
        c = self.start("tool")
        until(lambda: c.tr.state == "ask", "the ask")
        t = self.tool(c)
        self.assertEqual((t["name"], t["input"], t["perm"]["state"], t["perm"]["name"], t["perm"]["sug"]), ("shell", {"command": "ls"}, "pending", "Run command", []))
        chat.answer(c, t["perm"]["req"], True)
        until(lambda: c.tr.state == "idle", "end of turn")
        t = self.tool(c)
        self.assertEqual((t["status"], t["perm"]["state"], t["result"], self.texts(c)[-1]), ("ok", "allowed", "a b", "done"))
        self.assertEqual([r["decision"] for r in self.runs() if "decision" in r], ["accept"])

    def test_deny_a_command(self) -> None:
        c = self.start("tool")
        until(lambda: c.tr.state == "ask", "the ask")
        chat.answer(c, self.tool(c)["perm"]["req"], False)
        until(lambda: c.tr.state == "idle", "end of turn")
        t = self.tool(c)
        self.assertEqual((t["status"], t["perm"]["state"], t["result"], self.texts(c)[-1]), ("denied", "denied", "The user did not allow it.", "not run"))
        self.assertEqual([r["decision"] for r in self.runs() if "decision" in r], ["decline"])

    def test_a_file_change_asks_with_its_files(self) -> None:
        c = self.start("edit")
        until(lambda: c.tr.state == "ask", "the ask")
        t = self.tool(c)
        self.assertEqual((t["name"], t["perm"]["name"], t["input"]["files"]), ("apply_patch", "Edit files", "a.py"))
        chat.answer(c, t["perm"]["req"], True)
        until(lambda: c.tr.state == "idle", "end of turn")
        self.assertEqual((self.tool(c)["status"], self.tool(c)["result"]), ("ok", "Edited a.py."))

    def test_stop_interrupts_the_turn_quietly(self) -> None:
        c = self.start("sleep")
        until(lambda: any(i["k"] == "tool" for i in c.tr.items) and c.adapter._turn_id, "the call")
        chat.interrupt(c)
        until(lambda: c.tr.state == "idle", "stop")
        self.assertEqual([i["k"] for i in c.tr.items], ["user", "tool"])
        self.assertEqual(self.tool(c)["status"], "stopped")
        self.assertTrue(any(r.get("interrupted") for r in self.runs()))
        chat.send(c, "hi")
        until(lambda: self.texts(c)[-1] == "got: hi", "answer")

    def test_stop_while_it_waits_for_an_approval(self) -> None:
        c = self.start("tool")
        until(lambda: c.tr.state == "ask", "the ask")
        chat.interrupt(c)
        until(lambda: c.tr.state == "idle", "stop")
        self.assertEqual(self.tool(c)["perm"]["state"], "cancelled")

    def test_requests_it_does_not_know_are_refused(self) -> None:
        a = CodexAdapter(mock.Mock(), mock.Mock())
        with self.assertRaises(Exception) as e:
            a._requested("something/else", {})
        self.assertEqual(e.exception.code, -32601)

    def test_its_own_questions_are_answered_without_the_user(self) -> None:
        a = CodexAdapter(mock.Mock(), mock.Mock())
        out = a._requested("item/tool/requestUserInput", {"questions": [{"id": "q1"}, {"nope": 1}]})
        self.assertEqual(list(out["answers"]), ["q1"])

    def test_the_dashboards_own_mcp_approval_is_given(self) -> None:
        a = CodexAdapter(mock.Mock(), mock.Mock())
        out = a._requested("mcpServer/elicitation/request", {"serverName": "dashboard", "_meta": {"codex_approval_kind": "mcp_tool_call"}})
        self.assertEqual(out["action"], "accept")
        out = a._requested("mcpServer/elicitation/request", {"serverName": "dashboard", "message": "a form"})  # a form of the server's own: not ours
        self.assertEqual(out["action"], "decline")


if __name__ == "__main__":
    unittest.main()


class Picks(CodexBase):
    """The model and the effort: `model/list` for the list, `turn/start` takes them."""

    def test_the_account_lists_its_models(self) -> None:
        found = chat.models(self.start())
        self.assertEqual([(m["id"], m["label"], m["default"], m["efforts"], m["effort"]) for m in found],
                         [("fake-5", "Fake 5", True, ["low", "medium", "high"], "medium"), ("fake-mini", "Fake Mini", False, ["low"], "low")])  # two pages, the default first
        self.assertEqual(found[0]["note"], "the usual one")
        pages = self.received("model/list")
        self.assertEqual([p.get("cursor") for p in pages], [None, "page2"])
        self.assertEqual(pages[0]["includeHidden"], False)
        self.assertEqual(self.received("thread/start"), [])  # no thread for a list
        self.assertEqual(len(self.received("initialized")), 1)

    def test_nothing_picked_nothing_sent(self) -> None:
        c = self.start("hi")
        self.done(c, 2)
        (t,) = self.received("turn/start")
        self.assertNotIn("model", t)
        self.assertNotIn("effort", t)

    def test_the_picked_model_and_effort_go_with_the_turn(self) -> None:
        c = self.start()
        self.assertEqual(chat.pick(c, "fake-5", "high"), {})
        chat.send(c, "hi")
        self.done(c, 2)
        (t,) = self.received("turn/start")
        self.assertEqual((t["model"], t["effort"]), ("fake-5", "high"))

    def test_each_turn_has_the_current_pick(self) -> None:
        c = self.start("hi")
        self.done(c, 2)
        chat.pick(c, "fake-mini", "low")
        chat.send(c, "again")
        until(lambda: self.texts(c)[-1] == "got: again", "answer")
        first, second = self.received("turn/start")
        self.assertNotIn("model", first)
        self.assertEqual((second["model"], second["effort"]), ("fake-mini", "low"))

    def test_an_effort_the_model_does_not_take_is_dropped(self) -> None:
        c = self.start()
        chat.pick(c, "fake-mini", "high")
        self.assertEqual((c.model, c.effort), ("fake-mini", ""))

    def test_a_model_that_is_not_listed_is_refused(self) -> None:
        c = self.start()
        self.assertEqual(chat.pick(c, "gpt-1", "")["toast"]["kind"], "err")

    def test_codex_that_is_not_there(self) -> None:
        with mock.patch.object(CodexAdapter, "argv", side_effect=codex.RpcError("Codex is not installed here")):
            self.assertEqual(chat.chat_models(self.start(), True)["error"], "Cannot list the models of Codex: Codex is not installed here")


class ContextTest(CodexBase):
    def test_the_token_usage_is_the_window(self) -> None:
        c = self.start("hi")
        self.done(c, 2)
        self.assertEqual((c.tr.context["used"], c.tr.context["size"], c.tr.context["percent"]), (5000, 128000, 3.9))  # its last request, of the model's window
        self.assertEqual(chat.meta(c)["ctx"]["size"], 128000)
