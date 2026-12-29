import json
import os
import unittest
from pathlib import Path
from unittest import mock

from tests import WS  # noqa: F401 (harness first)
from tests.test_chat import Base, until

from dash import core
from dash.agents import acp
from dash.agents.acp import AcpAdapter, AcpSpec
from dash.agents.rpc import RpcError
from dash.ext import chat

FAKE = Path(__file__).resolve().parent / "fake_acp.py"
SPEC = AcpSpec("fake-acp", "Fake ACP", [str(FAKE)], ["--acp"], "a fake plan", "fake login", drop=("FAKE_KEY",))


class Describe(unittest.TestCase):
    """The agent's own tool calls, as ACP has them, in the dashboard's words."""

    def test_plain_call(self) -> None:
        call = {"toolCallId": "1", "title": "ls", "kind": "execute", "rawInput": {"command": "ls", "toolSummary": "x"}}
        self.assertEqual(acp.describe(call, "dashboard"), ("ls", None, {"command": "ls"}))

    def test_the_dashboards_own_tools_lose_their_prefix(self) -> None:
        self.assertEqual(acp.describe({"toolCallId": "1", "title": "mcp_dashboard_task_list"}, "dashboard"), ("task_list", "dashboard", {}))
        self.assertEqual(acp.describe({"toolCallId": "1", "title": "dashboard_task_new", "rawInput": {"title": "x"}}, "dashboard"), ("task_new", "dashboard", {"title": "x"}))
        self.assertEqual(acp.describe({"toolCallId": "1", "title": "Run mcp_dashboard_check"}, "dashboard")[:2], ("check", "dashboard"))

    def test_another_servers_tool(self) -> None:
        self.assertEqual(acp.describe({"toolCallId": "1", "title": "mcp_fs_read_file"}, "dashboard")[:2], ("read_file", "fs"))

    def test_a_command_that_looks_like_a_tool_is_not_one(self) -> None:
        self.assertEqual(acp.describe({"toolCallId": "1", "title": "dashboard_x --flag"}, "dashboard")[:2], ("dashboard_x --flag", None))

    def test_call_mcp_tool(self) -> None:
        call = {"toolCallId": "1", "name": "call_mcp_tool", "rawInput": {"ToolName": "t", "ServerName": "s", "Arguments": '{"a": 1}'}}
        self.assertEqual(acp.describe(call, None), ("t", "s", {"a": 1}))
        call["rawInput"]["Arguments"] = "not json"
        self.assertEqual(acp.describe(call, None)[2], {"arguments": "not json"})

    def test_an_edit_carries_its_diffs(self) -> None:
        call = {"toolCallId": "1", "kind": "edit", "title": "Edit a.py", "content": [{"type": "diff", "path": "a.py", "oldText": None, "newText": "x"}]}
        self.assertEqual(acp.describe(call, None)[2], {"diffs": [{"path": "a.py", "oldText": "", "newText": "x"}]})

    def test_output(self) -> None:
        self.assertEqual(acp.output_of({"content": [{"type": "content", "content": {"type": "text", "text": "hi"}}, {"type": "diff", "path": "a.py", "newText": "x"}]}), "hi\nModified a.py")
        self.assertEqual(acp.output_of({"rawOutput": "raw"}), "raw")
        self.assertEqual(acp.output_of({"rawOutput": {"stdout": "x"}}), '{"stdout": "x"}')
        self.assertEqual(acp.output_of({"status": "failed"}), "Failed.")
        self.assertEqual(acp.output_of({"status": "completed"}), "Done.")

    def test_failed(self) -> None:
        self.assertTrue(acp.failed({"status": "failed"}))
        self.assertTrue(acp.failed({"status": "completed", "rawOutput": {"exit_code": 2}}))
        self.assertFalse(acp.failed({"status": "completed", "rawOutput": {"exit_code": 0}}))

    def test_what_the_user_is_asked_to_allow(self) -> None:
        self.assertEqual(acp.ask_name({"kind": "execute"}, "ls", None), "Run command")
        self.assertEqual(acp.ask_name({"kind": "delete"}, "rm", None), "Edit files")
        self.assertEqual(acp.ask_name({"kind": "other"}, "thing", None), "thing")
        self.assertEqual(acp.ask_name({"kind": "execute"}, "t", "fs"), "Use tool")

    def test_mcp_servers_of_the_session(self) -> None:
        ctx = mock.Mock(mcp={"dashboard": {"command": "py", "args": ["x"], "env": {"A": "1"}}, "web": {"type": "http", "url": "https://x/mcp"}, "bad": {}})
        self.assertEqual(acp.mcp_params(ctx, http=False), [{"name": "dashboard", "command": "py", "args": ["x"], "env": [{"name": "A", "value": "1"}]}])
        self.assertEqual(acp.mcp_params(ctx, http=True)[1], {"type": "http", "name": "web", "url": "https://x/mcp", "headers": []})

    def test_the_table_of_agents(self) -> None:
        ids = [s.id for s in acp.SPECS]
        self.assertEqual(len(ids), len(set(ids)))
        by = {s.id: s for s in acp.SPECS}
        self.assertEqual((by["opencode-cli"].programs, by["opencode-cli"].args), (["opencode"], ["acp"]))
        self.assertEqual(by["cursor-agent"].trust, ("--trust",))
        self.assertTrue(all(s.programs and s.how for s in acp.SPECS))
        self.assertIn("opencode-cli", core.AGENTS)  # registered like Claude: Agent.make builds an adapter


class AcpBase(Base):
    """Chats with the fake ACP agent."""

    def setUp(self) -> None:
        super().setUp()
        ag = core.Agent("fake-acp", "Fake ACP", make=lambda ctx, link: AcpAdapter(ctx, link, SPEC), program=(str(FAKE),), how="a fake plan",
                        models=lambda ctx: acp.models(ctx, SPEC))
        p = mock.patch.dict(core.AGENTS, {"fake-acp": ag})
        p.start()
        self.addCleanup(p.stop)

    def start(self, prompt: str = "", parent: str = "") -> chat.Chat:
        return chat.CHATS[chat.start_agent("root", "", prompt, "fake-acp", "", parent)["chat"]]

    def received(self, method: str) -> list[dict]:
        return [r["params"] for r in self.runs() if r.get("received") == method]

    def done(self, c: chat.Chat, n: int) -> None:
        until(lambda: c.tr.state == "idle" and len(c.tr.items) >= n, f"{n} items")


class Turns(AcpBase):
    def test_a_message_gets_an_answer(self) -> None:
        c = self.start("hi")
        self.done(c, 2)
        self.assertEqual(self.texts(c), ["hi", "got: hi"])
        self.assertEqual((c.tr.session_id, c.tr.model, c.tr.state), ("fake-acp-1", "fake/model", "idle"))
        self.assertEqual(self.runs()[0]["start"], ["--acp"])
        self.assertEqual(self.runs()[0]["cwd"], str(WS))

    def test_the_system_prompt_goes_before_the_first_message_only(self) -> None:
        c = self.start("hi")
        self.done(c, 2)
        chat.send(c, "again")
        until(lambda: self.texts(c)[-1] == "got: again", "second answer")
        first, second = [p["prompt"][0]["text"] for p in self.received("session/prompt")]
        self.assertTrue(first.startswith("<system-instructions>\n# ws project"))
        self.assertTrue(first.endswith("</system-instructions>\n\nhi"))
        self.assertEqual(second, "again")  # a session that goes on has it already
        self.assertEqual(len(self.received("session/new")), 1)
        self.assertEqual(self.received("session/resume"), [{"sessionId": "fake-acp-1", "cwd": str(WS), "mcpServers": mock.ANY}])

    def test_the_dashboards_tools_go_in_the_session(self) -> None:
        c = self.start("hi")
        self.done(c, 2)
        (new,) = self.received("session/new")
        (server,) = new["mcpServers"]
        self.assertEqual(server["name"], "dashboard")
        self.assertEqual({e["name"]: e["value"] for e in server["env"]}, {"DASHBOARD_TAB": c.session, "DASHBOARD_PARENT": ""})
        self.assertEqual(new["cwd"], str(WS))

    def test_thoughts_and_words_are_apart(self) -> None:
        c = self.start("think")
        self.done(c, 3)
        self.assertEqual([(i["k"], i["text"].strip()) for i in c.tr.items[1:]], [("thinking", "hmm"), ("text", "thought it over")])

    def test_an_unknown_session_starts_a_new_one(self) -> None:
        c = self.start()
        c.tr.session_id = "gone"
        chat.send(c, "hi")
        self.done(c, 2)
        self.assertEqual(len(self.received("session/new")), 1)
        self.assertEqual(c.tr.session_id, "fake-acp-1")

    def test_history_a_loaded_session_replays_is_not_shown(self) -> None:
        c = self.start("hi")
        self.done(c, 2)
        with mock.patch.object(acp.AcpAdapter, "_open", lambda self, server, caps, settings: (self.link.transcript.session_id, server.request("session/load", {"sessionId": "fake-acp-1", **settings}), False)):
            chat.send(c, "more")
            until(lambda: self.texts(c)[-1] == "got: more", "answer")
        self.assertNotIn("OLD HISTORY", " ".join(self.texts(c)))

    def test_other_agents_variables_are_not_passed_on(self) -> None:
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "x", "CODEX_HOME": "y", "FAKE_KEY": "z", "PATH_OK": "1"}):
            c = self.start("hi")
            self.done(c, 2)
        self.assertEqual(self.runs()[0]["others"], [])

    def test_the_server_ends_with_the_turn(self) -> None:
        c = self.start("hi")
        self.done(c, 2)
        until(lambda: not c.adapter.server.alive, "server end")

    def test_an_agent_that_dies_says_so(self) -> None:
        c = self.start("die")
        until(lambda: c.tr.state == "idle" and c.tr.items[-1]["k"] == "note", "the end")
        self.assertEqual(c.tr.items[-1]["level"], "err")
        self.assertIn("fake acp: it broke", c.tr.items[-1]["text"])
        chat.send(c, "hi")  # the next message starts again
        until(lambda: self.texts(c)[-1] == "got: hi", "answer")

    def test_not_installed(self) -> None:
        ag = core.Agent("gone-acp", "Gone", make=lambda ctx, link: AcpAdapter(ctx, link, AcpSpec("gone-acp", "Gone", ["no-such-agent-xyz"], [])))
        with mock.patch.dict(core.AGENTS, {"gone-acp": ag}):
            c = chat.CHATS[chat.start_agent("root", "", "hi", "gone-acp")["chat"]]
            until(lambda: c.tr.state == "idle" and c.tr.items[-1]["k"] == "note", "the note")
        self.assertIn("Gone is not installed here", c.tr.items[-1]["text"])

    def test_messages_wait_their_turn(self) -> None:
        c = self.start("slow one")
        until(lambda: c.tr.state == "busy", "busy")
        chat.send(c, "two")
        self.assertEqual(chat.meta(c)["queue"], ["two"])
        until(lambda: self.texts(c)[-1] == "got: two" and c.tr.state == "idle", "both answered")
        self.assertEqual(self.texts(c), ["slow one", "got: slow one", "two", "got: two"])


class Permissions(AcpBase):
    def ask(self, c: chat.Chat):
        until(lambda: c.tr.state == "ask", "the ask")
        return c.tr.items[-2] if c.tr.items[-1]["k"] == "text" else c.tr.items[-1]

    def tool(self, c: chat.Chat) -> dict:
        return next(i for i in c.tr.items if i["k"] == "tool")

    def test_allow(self) -> None:
        c = self.start("tool")
        until(lambda: c.tr.state == "ask", "the ask")
        t = self.tool(c)
        self.assertEqual((t["name"], t["input"], t["perm"]["state"], t["perm"]["name"]), ("ls", {"command": "ls"}, "pending", "Run command"))
        chat.answer(c, t["perm"]["req"], True)
        until(lambda: c.tr.state == "idle", "end of turn")
        t = self.tool(c)
        self.assertEqual((t["status"], t["perm"]["state"], t["result"], self.texts(c)[-1]), ("ok", "allowed", "a b", "done"))
        self.assertEqual([p["outcome"]["optionId"] for p in [r["permission"] for r in self.runs() if "permission" in r]], ["once"])

    def test_allow_always(self) -> None:
        c = self.start("tool")
        until(lambda: c.tr.state == "ask", "the ask")
        t = self.tool(c)
        self.assertEqual(t["perm"]["sug"], [{"kind": "allow_always"}])
        chat.answer(c, t["perm"]["req"], True, always=True)
        until(lambda: c.tr.state == "idle", "end of turn")
        self.assertEqual([r["permission"]["outcome"]["optionId"] for r in self.runs() if "permission" in r], ["always"])

    def test_deny(self) -> None:
        c = self.start("tool")
        until(lambda: c.tr.state == "ask", "the ask")
        chat.answer(c, self.tool(c)["perm"]["req"], False)
        until(lambda: c.tr.state == "idle", "end of turn")
        t = self.tool(c)
        self.assertEqual((t["status"], t["perm"]["state"], t["result"], self.texts(c)[-1]), ("denied", "denied", "The user did not allow it.", "not run"))
        self.assertEqual([r["permission"]["outcome"]["optionId"] for r in self.runs() if "permission" in r], ["no"])

    def test_words_before_and_after_a_call_are_separate_messages(self) -> None:
        c = self.start("tool")
        until(lambda: c.tr.state == "ask", "the ask")
        chat.answer(c, self.tool(c)["perm"]["req"], True)
        until(lambda: c.tr.state == "idle", "end of turn")
        self.assertEqual([i["k"] for i in c.tr.items], ["user", "text", "tool", "text"])
        self.assertEqual([i["text"].strip() for i in c.tr.items if i["k"] == "text"], ["running it", "done"])

    def test_stop_cancels_the_turn_quietly(self) -> None:
        c = self.start("sleep")
        until(lambda: any(i["k"] == "tool" for i in c.tr.items), "the call")
        until(lambda: c.adapter.started, "the prompt")
        chat.interrupt(c)
        until(lambda: c.tr.state == "idle", "stop")
        self.assertEqual([i["k"] for i in c.tr.items], ["user", "tool"])
        self.assertEqual(self.tool(c)["status"], "stopped")
        self.assertTrue(any(r.get("cancelled") for r in self.runs()))
        chat.send(c, "hi")
        until(lambda: self.texts(c)[-1] == "got: hi", "answer")

    def test_stop_while_it_waits_for_a_permission(self) -> None:
        c = self.start("tool")
        until(lambda: c.tr.state == "ask", "the ask")
        chat.interrupt(c)
        until(lambda: c.tr.state == "idle", "stop")
        self.assertEqual(self.tool(c)["perm"]["state"], "cancelled")

    def test_the_dashboards_own_tools_run_without_asking(self) -> None:
        a = AcpAdapter(mock.Mock(mcp={"dashboard": {}}, tab="chat-1", cwd=WS), mock.Mock(live=True), SPEC)
        a._session = "S"
        out = a._requested("session/request_permission", {"sessionId": "S", "toolCall": {"toolCallId": "1", "title": "mcp_dashboard_task_list"},
                                                         "options": [{"optionId": "o", "kind": "allow_once"}, {"optionId": "n", "kind": "reject_once"}]})
        self.assertEqual(out, {"outcome": {"outcome": "selected", "optionId": "o"}})

    def test_requests_it_does_not_know_are_refused(self) -> None:
        a = AcpAdapter(mock.Mock(mcp={}), mock.Mock(), SPEC)
        with self.assertRaises(RpcError) as e:
            a._requested("fs/read_text_file", {})
        self.assertEqual(e.exception.code, -32601)


class Retry(unittest.TestCase):
    def test_a_provider_that_fails_is_said_once(self) -> None:
        from dash.transcript import Transcript

        tr = Transcript()
        link = mock.Mock(live=True, transcript=tr)
        link.apply.side_effect = lambda fn: fn(tr)
        a = AcpAdapter(mock.Mock(mcp={}), link, SPEC)
        a._session, a.started = "S", True
        retry = {"attempt": 2, "error": {"type": "provider.transport", "message": "ECONNREFUSED: Unable to connect. Is the computer able to access the url?"}}
        for _ in range(3):
            a._notified("session/update", {"sessionId": "S", "update": {"sessionUpdate": "session_info_update", "_meta": {"opencode/retry": retry}}})
        a._notified("session/update", {"sessionId": "S", "update": {"sessionUpdate": "session_info_update", "_meta": {"opencode/retry": None}}})
        self.assertEqual([(i["k"], i["level"]) for i in tr.items], [("note", "warn")])
        self.assertEqual(tr.items[0]["text"], "Fake ACP is retrying (attempt 2): ECONNREFUSED: Unable to connect. Stop ends it.")


class Errors(unittest.TestCase):
    def adapter(self) -> AcpAdapter:
        return AcpAdapter(mock.Mock(), mock.Mock(), SPEC)

    def test_signed_out(self) -> None:
        self.assertIn("run fake login in a shell tab", self.adapter().user_error("not logged in"))

    def test_plan_limit(self) -> None:
        self.assertIn("hit your plan's Fake ACP limit", self.adapter().user_error("rate limit exceeded"))

    def test_other_errors_say_whose_they_are(self) -> None:
        self.assertEqual(self.adapter().user_error("boom"), "Fake ACP: boom")
        self.assertEqual(self.adapter().user_error("Fake ACP stopped (1)"), "Fake ACP stopped (1)")


if __name__ == "__main__":
    unittest.main()


class Picks(AcpBase):
    """The model and the effort: what the agent's session says, set with its config options (or, the older way, its models)."""

    def sets(self) -> list[dict]:
        return self.received("session/set_config_option")

    def test_the_session_lists_its_models(self) -> None:
        c = self.start()
        found = chat.models(c)
        self.assertEqual([(m["id"], m["label"], m["default"]) for m in found], [("fake/model", "fake model", True), ("fake/big", "big model", False)])
        self.assertEqual((found[0]["efforts"], found[0]["effort"]), (["low", "medium", "high"], "medium"))
        self.assertEqual((found[1]["efforts"], found[1]["effort"]), ([], ""))  # the agent says them for the model a session is on only
        self.assertEqual(self.received("session/new")[0]["mcpServers"], [])  # a session of its own: no tools, no chat's folder
        self.assertNotEqual(self.received("session/new")[0]["cwd"], str(WS))
        self.assertEqual(self.received("session/prompt"), [])
        self.assertEqual(self.received("session/set_config_option"), [])  # and no model switched to (that would become the agent's default)

    def test_a_model_the_session_is_on_needs_no_request(self) -> None:
        c = self.start()
        chat.pick(c, "fake/model", "medium")
        chat.send(c, "hi")
        self.done(c, 2)
        self.assertEqual(self.sets(), [])

    def test_a_picked_model_and_effort_are_set_before_the_prompt(self) -> None:
        c = self.start()
        chat.pick(c, "fake/big", "")
        chat.send(c, "hi")
        self.done(c, 2)
        self.assertEqual(self.sets(), [{"sessionId": "fake-acp-1", "configId": "model", "value": "fake/big"}])
        self.assertEqual(c.tr.model, "fake/big")
        methods = [r["received"] for r in self.runs() if "received" in r]
        self.assertLess(methods.index("session/set_config_option"), methods.index("session/prompt"))

    def test_the_effort(self) -> None:
        c = self.start("hi")
        self.done(c, 2)
        chat.pick(c, "fake/model", "high")
        chat.send(c, "again")
        until(lambda: self.texts(c)[-1] == "got: again", "answer")
        self.assertEqual(self.sets(), [{"sessionId": "fake-acp-1", "configId": "effort", "value": "high"}])

    def test_each_turn_sets_them_again(self) -> None:
        """A server per turn: a new one starts on the agent's own choices."""
        c = self.start()
        chat.models(c)
        chat.pick(c, "fake/big", "")
        chat.send(c, "one")
        self.done(c, 2)  # the big model's efforts are learned from this turn
        self.assertEqual(chat.pick(c, "fake/big", "high"), {})
        chat.send(c, "two")
        until(lambda: self.texts(c)[-1] == "got: two", "answer")
        self.assertEqual([(p["configId"], p["value"]) for p in self.sets()], [("model", "fake/big"), ("model", "fake/big"), ("effort", "high")])

    def test_an_effort_of_a_model_not_heard_yet_is_dropped(self) -> None:
        c = self.start()
        chat.models(c)
        chat.pick(c, "fake/big", "high")
        self.assertEqual((c.model, c.effort), ("fake/big", ""))

    def test_the_efforts_of_a_model_are_learned_from_a_turn_on_it(self) -> None:
        c = self.start()
        chat.models(c)
        chat.pick(c, "fake/big", "")
        chat.send(c, "hi")
        self.done(c, 2)
        big = next(m for m in chat.CATALOG["fake-acp"][1] if m["id"] == "fake/big")
        self.assertEqual(big["efforts"], ["low", "high"])
        self.assertEqual(big["effort"], "")  # not said for a model that was picked: the agent may carry the effort over

    def test_the_default_effort_is_learned_from_a_new_session_that_is_not_changed(self) -> None:
        c = self.start()
        chat.models(c)
        chat.CATALOG["fake-acp"][1][0]["effort"] = ""
        chat.send(c, "hi")
        self.done(c, 2)
        self.assertEqual(chat.CATALOG["fake-acp"][1][0]["effort"], "medium")

    def test_an_effort_the_agent_does_not_have_is_not_set(self) -> None:
        c = self.start()
        c.model, c.effort = "fake/big", "medium"  # (the big one has low and high)
        chat.send(c, "hi")
        self.done(c, 2)
        self.assertEqual([p["configId"] for p in self.sets()], ["model"])

    def test_a_model_the_agent_no_longer_offers_ends_the_turn_with_a_say(self) -> None:
        c = self.start()
        c.model = "gone/model"
        chat.send(c, "hi")
        until(lambda: c.tr.state == "idle" and c.tr.items[-1]["k"] == "note", "the note")
        self.assertIn("does not offer the model gone/model", c.tr.items[-1]["text"])
        self.assertEqual(self.received("session/prompt"), [])

    def test_the_older_way_models_and_set_model(self) -> None:
        with mock.patch.dict(os.environ, {"FAKE_OLD_MODELS": "1"}):
            c = self.start()
            found = chat.models(c)
            self.assertEqual([(m["id"], m["efforts"]) for m in found], [("fake/model", []), ("fake/big", [])])
            chat.pick(c, "fake/big", "high")  # no effort to set: dropped
            self.assertEqual(c.effort, "")
            chat.send(c, "hi")
            self.done(c, 2)
        self.assertEqual(self.received("session/set_model"), [{"sessionId": "fake-acp-1", "modelId": "fake/big"}])
        self.assertEqual(self.sets(), [])

    def test_catalog_of_a_session_that_says_nothing(self) -> None:
        self.assertEqual(acp.catalog_of({}), [])
        self.assertEqual(acp.current_model({}), "")
        found = acp.catalog_of({"configOptions": [{"id": "model", "options": [{"value": "a"}, {"value": "b", "name": "B"}], "currentValue": "b"}]})
        self.assertEqual([(m["id"], m["label"], m["default"]) for m in found], [("b", "B", True), ("a", "a", False)])

    def test_an_agent_with_no_models_has_one_that_is_its_own(self) -> None:
        with mock.patch.object(acp, "catalog_of", return_value=[]):
            self.assertEqual(chat.models(self.start()), [{"id": "", "label": "Default", "efforts": [], "effort": "", "default": True, "note": ""}])

    def test_an_agent_that_is_not_there(self) -> None:
        spec = AcpSpec("none", "None", ["/no/such/agent"], ["--acp"], "x", "x")
        with self.assertRaises(RpcError):
            acp.models(chat.context(self.start()), spec)

    def test_cursor_is_asked_to_trust_the_empty_folder(self) -> None:
        spec = AcpSpec("fake-acp", "Fake ACP", [str(FAKE)], ["--acp"], "x", "x", trust=("--trust",))
        c = self.start()
        with mock.patch.dict(os.environ, {"FAKE_NEED_TRUST": "1"}):
            found = acp.models(chat.context(c), spec)
        self.assertEqual([m["id"] for m in found], ["fake/model", "fake/big"])
        self.assertEqual([r["start"] for r in self.runs() if "start" in r], [["--acp"], ["--acp", "--trust"]])  # first without, then trusting

    def test_an_agent_that_wants_no_trust_is_not_given_it(self) -> None:
        with mock.patch.dict(os.environ, {"FAKE_NEED_TRUST": "1"}), self.assertRaises(RpcError):
            acp.models(chat.context(self.start()), SPEC)  # no `trust` in its spec: the error is the answer


class ContextTest(AcpBase):
    def test_usage_update_is_the_window(self) -> None:
        c = self.start("hi")
        self.done(c, 2)
        self.assertEqual((c.tr.context["used"], c.tr.context["size"], c.tr.context["percent"]), (1200, 200000, 0.6))
        self.assertEqual((c.tr.context["categories"], c.tr.context["files"]), ([], []))  # it says no more than that
        self.assertEqual(chat.meta(c)["ctx"], {"used": 1200, "size": 200000, "percent": 0.6})

    def test_nothing_to_ask_between_turns(self) -> None:
        c = self.start("hi")
        self.done(c, 2)
        self.assertEqual(chat.chat_context(c, True)["context"]["used"], 1200)  # as kept: its server ended with the turn
