import unittest

from tests import WS  # noqa: F401 (harness first)

from dash.agents.claude import Translator
from dash.transcript import MAX_TEXT, Transcript


def stream(e: dict) -> dict:
    return {"type": "stream_event", "event": e, "parent_tool_use_id": None}


def assistant(mid: str, *blocks: dict, parent: str | None = None) -> dict:
    return {"type": "assistant", "message": {"id": mid, "content": list(blocks)}, "parent_tool_use_id": parent}


def tool_result(tid: str, text: str, err: bool = False) -> dict:
    return {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tid, "content": text, "is_error": err}]}}


class TranslatorTest(unittest.TestCase):
    """The items built from what Claude Code prints (shapes captured from claude 2.1.352)."""

    def setUp(self) -> None:
        self.t = Transcript()
        self.x = Translator(self.t)

    def kinds(self) -> list[str]:
        return [i["k"] for i in self.t.items]

    def test_text_streams_then_finishes(self) -> None:
        t = self.t
        t.user("hi")
        self.assertEqual(t.state, "busy")
        self.x.apply({"type": "system", "subtype": "init", "session_id": "S1", "model": "m", "permissionMode": "default"})
        self.x.apply(stream({"type": "message_start", "message": {"id": "M1"}}))
        self.x.apply(stream({"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}}))
        self.x.apply(stream({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Hi "}}))
        self.x.apply(stream({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "there"}}))
        self.assertEqual((t.items[1]["text"], t.items[1]["live"]), ("Hi there", True))
        self.x.apply(assistant("M1", {"type": "text", "text": "Hi there!"}))
        self.x.apply(stream({"type": "content_block_stop", "index": 0}))
        self.assertEqual((t.items[1]["text"], t.items[1]["live"]), ("Hi there!", False))
        self.assertEqual(self.kinds(), ["user", "text"])  # the finished block replaced the streamed one
        self.x.apply({"type": "result", "subtype": "success", "total_cost_usd": 0.01, "session_id": "S1"})
        self.assertEqual((t.state, t.session_id, t.model, t.mode), ("idle", "S1", "m", "default"))

    def test_text_without_stream(self) -> None:
        self.x.apply(assistant("M", {"type": "text", "text": "plain"}, {"type": "text", "text": ""}))
        self.assertEqual([(i["k"], i["text"]) for i in self.t.items], [("text", "plain")])

    def test_tool_runs_and_returns(self) -> None:
        t = self.t
        t.user("go")
        self.x.apply(stream({"type": "message_start", "message": {"id": "M"}}))
        self.x.apply(stream({"type": "content_block_start", "index": 0, "content_block": {"type": "tool_use", "id": "T1", "name": "Bash", "input": {}}}))
        self.assertEqual((t.items[1]["name"], t.items[1]["status"]), ("Bash", "running"))
        self.x.apply(stream({"type": "content_block_delta", "delta": {"type": "input_json_delta", "partial_json": '{"command":'}}))
        self.assertNotIn("_json", t.since(0)[1])  # private keys never leave the server
        self.x.apply(assistant("M", {"type": "tool_use", "id": "T1", "name": "Bash", "input": {"command": "ls"}}))
        self.assertEqual((t.items[1]["input"], t.items[1]["live"]), ({"command": "ls"}, False))
        self.x.apply(tool_result("T1", "a\nb"))
        self.assertEqual((t.items[1]["status"], t.items[1]["result"]), ("ok", "a\nb"))
        self.assertEqual(len([i for i in t.items if i["k"] == "tool"]), 1)

    def test_an_mcp_tool_has_its_server(self) -> None:
        self.x.apply(assistant("M", {"type": "tool_use", "id": "T", "name": "mcp__dashboard__task_list", "input": {}}))
        self.assertEqual((self.t.items[0]["name"], self.t.items[0]["server"]), ("task_list", "dashboard"))
        self.x.apply({"type": "control_request", "request_id": "R", "request": {"subtype": "can_use_tool", "tool_name": "mcp__web__fetch__page", "input": {}, "tool_use_id": "T2"}})
        self.assertEqual((self.t.items[1]["name"], self.t.items[1]["server"], self.t.items[1]["perm"]["name"]), ("fetch__page", "web", "fetch__page"))

    def test_tool_error(self) -> None:
        self.x.apply(assistant("M", {"type": "tool_use", "id": "T", "name": "Read", "input": {}}))
        self.x.apply(tool_result("T", "no such file", err=True))
        self.assertEqual(self.t.items[0]["status"], "err")

    def test_long_input_and_result_are_cut(self) -> None:
        self.x.apply(assistant("M", {"type": "tool_use", "id": "T", "name": "Write", "input": {"content": "x" * (MAX_TEXT + 50)}}))
        self.x.apply(tool_result("T", "y" * (MAX_TEXT + 50)))
        it = self.t.items[0]
        self.assertTrue(it["input"]["content"].endswith("(50 more characters)"))
        self.assertTrue(it["result"].endswith("(50 more characters)"))

    def test_result_content_blocks(self) -> None:
        self.x.apply(assistant("M", {"type": "tool_use", "id": "T", "name": "Read", "input": {}}))
        self.x.apply({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "T", "content": [
            {"type": "text", "text": "one"}, {"type": "image", "source": {}}]}]}})
        self.assertEqual(self.t.items[0]["result"], "one\n[image]")

    def test_permission_ask_and_answer(self) -> None:
        t = self.t
        t.user("write")
        self.x.apply(assistant("M", {"type": "tool_use", "id": "T", "name": "Write", "input": {"file_path": "/a", "content": "hi"}}))
        self.x.apply({"type": "control_request", "request_id": "R1", "request": {"subtype": "can_use_tool", "tool_name": "Write", "display_name": "Write",
                 "input": {"file_path": "/a", "content": "hi"}, "tool_use_id": "T", "permission_suggestions": [{"type": "setMode", "mode": "acceptEdits"}]}})
        self.assertEqual(t.state, "ask")
        self.assertEqual(t.items[1]["perm"]["state"], "pending")
        ask = t.answer("R1", "allowed")
        self.assertEqual((ask["tool"], ask["input"]["file_path"], t.state), ("Write", "/a", "busy"))
        self.assertEqual(t.items[1]["perm"]["state"], "allowed")
        self.assertIsNone(t.answer("R1", "allowed"))  # answered once

    def test_denied_tool_keeps_its_state(self) -> None:
        t = self.t
        self.x.apply(assistant("M", {"type": "tool_use", "id": "T", "name": "Bash", "input": {}}))
        self.x.apply({"type": "control_request", "request_id": "R", "request": {"subtype": "can_use_tool", "tool_name": "Bash", "input": {}, "tool_use_id": "T"}})
        t.answer("R", "denied")
        self.x.apply(tool_result("T", "The user doesn't want to proceed", err=True))
        self.assertEqual(t.items[0]["status"], "denied")

    def test_ask_for_a_tool_not_seen_yet(self) -> None:
        self.x.apply({"type": "control_request", "request_id": "R", "request": {"subtype": "can_use_tool", "tool_name": "Edit", "input": {"a": 1}, "tool_use_id": "T9"}})
        self.assertEqual((self.t.items[0]["name"], self.t.items[0]["perm"]["state"]), ("Edit", "pending"))

    def test_cancelled_ask(self) -> None:
        t = self.t
        self.x.apply({"type": "control_request", "request_id": "R", "request": {"subtype": "can_use_tool", "tool_name": "Bash", "input": {}, "tool_use_id": "T"}})
        self.x.apply({"type": "control_cancel_request", "request_id": "R"})
        self.assertEqual((t.items[0]["perm"]["state"], t.state), ("cancelled", "idle"))

    def test_other_control_requests_are_ignored(self) -> None:
        self.x.apply({"type": "control_request", "request_id": "R", "request": {"subtype": "hook_callback"}})
        self.assertEqual((self.t.items, self.t.state), ([], "idle"))

    def test_stopped_turn_is_quiet(self) -> None:
        t = self.t
        t.user("sleep")
        self.x.apply(assistant("M", {"type": "tool_use", "id": "T", "name": "Bash", "input": {"command": "sleep 60"}}))
        t.stopping = True
        self.x.apply(tool_result("T", "The user doesn't want to proceed", err=True))
        self.x.apply({"type": "result", "subtype": "error_during_execution", "is_error": True})
        self.assertEqual([i["k"] for i in t.items], ["user", "tool"])  # no error note
        self.assertEqual((t.items[1]["status"], t.state, t.stopping), ("stopped", "idle", False))

    def test_failed_turn_says_so(self) -> None:
        self.t.user("x")
        self.x.apply({"type": "result", "subtype": "error_max_turns", "is_error": True, "result": "Too many turns"})
        self.assertEqual((self.t.items[-1]["k"], self.t.items[-1]["text"], self.t.items[-1]["level"]), ("note", "Too many turns", "err"))

    def test_result_ends_what_still_runs(self) -> None:
        t = self.t
        self.x.apply(assistant("M", {"type": "tool_use", "id": "T", "name": "Bash", "input": {}}))
        self.x.apply({"type": "control_request", "request_id": "R", "request": {"subtype": "can_use_tool", "tool_name": "Bash", "input": {}, "tool_use_id": "T"}})
        self.x.apply({"type": "result", "subtype": "success"})
        self.assertEqual((t.items[0]["status"], t.items[0]["perm"]["state"], t.state), ("stopped", "cancelled", "idle"))

    def test_subagent_steps_are_counted_not_listed(self) -> None:
        t = self.t
        self.x.apply(assistant("M", {"type": "tool_use", "id": "TASK", "name": "Task", "input": {}}))
        self.x.apply(assistant("S", {"type": "tool_use", "id": "X", "name": "Grep", "input": {}}, parent="TASK"))
        self.x.apply(assistant("S2", {"type": "text", "text": "inner"}, parent="TASK"))
        self.x.apply(tool_result("X", "ignored") | {"parent_tool_use_id": "TASK"})
        self.assertEqual(len(t.items), 1)
        self.assertEqual((t.items[0]["sub"], t.items[0]["sub_last"]), (1, "Grep"))

    def test_replayed_user_messages_and_noise_are_ignored(self) -> None:
        t = self.t
        self.x.apply({"type": "user", "message": {"role": "user", "content": "hi"}, "isReplay": True})
        for m in ({"type": "system", "subtype": "hook_started"}, {"type": "system", "subtype": "status"}, {"type": "mystery"}, {"type": "tool_progress"}):
            self.x.apply(m)
        self.assertEqual(t.items, [])

    def test_rate_limit_only_when_not_allowed(self) -> None:
        self.x.apply({"type": "rate_limit_event", "rate_limit_info": {"status": "allowed"}})
        self.assertEqual(self.t.items, [])
        self.x.apply({"type": "rate_limit_event", "rate_limit_info": {"status": "rejected"}})
        self.assertEqual((self.t.items[0]["level"], self.t.items[0]["text"]), ("warn", "Rate limit: rejected"))

    def test_since_gives_what_changed(self) -> None:
        t = self.t
        t.user("a")
        seen = t.seq
        self.assertEqual(t.since(seen), [])
        self.x.apply(assistant("M", {"type": "tool_use", "id": "T", "name": "Bash", "input": {}}))
        t.user("b")
        self.x.apply(tool_result("T", "ok"))  # an older item changes again
        got = t.since(seen)
        self.assertEqual([(i["k"], i["id"]) for i in got], [("tool", "i2"), ("user", "i3")])
        self.assertEqual(got[0]["status"], "ok")
        self.assertEqual(len(t.since(-1)), 3)

    def test_log_is_compacted(self) -> None:
        t = self.t
        t.user("a")
        for _ in range(9000):
            t.touch(0)
        self.assertLess(len(t.log), 4100)
        self.assertEqual([i["id"] for i in t.since(0)], ["i1"])

    def test_dump_and_load(self) -> None:
        t = self.t
        t.user("go")
        self.x.apply({"type": "system", "subtype": "init", "session_id": "S", "model": "m", "permissionMode": "plan"})
        self.x.apply(assistant("M", {"type": "tool_use", "id": "T", "name": "Bash", "input": {"command": "x"}}))
        self.x.apply({"type": "control_request", "request_id": "R", "request": {"subtype": "can_use_tool", "tool_name": "Bash", "input": {}, "tool_use_id": "T"}})
        t2 = Transcript.load(t.dump() | {"items": t.dump()["items"] + [{"k": "bogus"}, "x"]})
        self.assertEqual((t2.session_id, t2.model, t2.mode), ("S", "m", "plan"))
        self.assertEqual([i["k"] for i in t2.items], ["user", "tool"])
        self.assertEqual((t2.items[1]["status"], t2.items[1]["perm"]["state"], t2.state), ("stopped", "cancelled", "idle"))
        Translator(t2).apply(tool_result("T", "late"))  # a restored tool still takes its result
        self.assertEqual(t2.items[1]["result"], "late")

    def test_the_context_window(self) -> None:
        t = self.t
        self.assertIsNone(t.context)
        t.set_context(28917, 400000, [{"id": "messages", "name": "Messages", "tokens": 5995, "kind": "used", "color": "x"}], [{"path": "/w/CLAUDE.md", "type": "Project", "tokens": 19, "extra": 1}])
        self.assertEqual(t.context, {"used": 28917, "size": 400000, "percent": 7.2, "categories": [{"id": "messages", "name": "Messages", "tokens": 5995, "kind": "used"}],
                                     "files": [{"path": "/w/CLAUDE.md", "type": "Project", "tokens": 19}]})  # only what is shown
        t.set_context(30000, 400000)  # each report is the whole picture
        self.assertEqual((t.context["used"], t.context["categories"], t.context["files"]), (30000, [], []))
        t.set_context(5, 0)  # a window of no size is no report
        self.assertEqual(t.context["used"], 30000)
        t.set_context(-4, 100)
        self.assertEqual(t.context["used"], 0)

    def test_the_context_is_kept_with_the_chat(self) -> None:
        t = self.t
        t.set_context(1000, 8000, [{"id": "a", "name": "A", "tokens": 1000, "kind": "used"}], [{"path": "/x/y.md", "type": "User", "tokens": 3}])
        t2 = Transcript.load(t.dump())
        self.assertEqual(t2.context, t.context)
        self.assertIsNone(Transcript.load({"context": {"used": 5}}).context)  # no window: nothing
        self.assertIsNone(Transcript.load({"context": "junk"}).context)


class EventsTest(unittest.TestCase):
    """The events any agent's adapter reports (ACP and Codex use them directly)."""

    def setUp(self) -> None:
        self.t = Transcript()

    def test_words_stream_into_one_item(self) -> None:
        t = self.t
        t.user("hi")
        for w in ("Hel", "lo ", "there"):
            t.speak("text", w)
        self.assertEqual([(i["k"], i["text"], i["live"]) for i in t.items[1:]], [("text", "Hello there", True)])
        t.end_speech("text")
        self.assertEqual((t.items[1]["text"], t.items[1]["live"]), ("Hello there", False))
        t.speak("text", "again")  # the next message is an item of its own
        self.assertEqual(len(t.items), 3)

    def test_thinking_and_words_are_separate(self) -> None:
        t = self.t
        t.speak("thinking", "hmm")
        t.speak("text", "ok")
        t.end_speech("thinking")
        self.assertEqual([(i["k"], i["live"]) for i in t.items], [("thinking", False), ("text", True)])

    def test_end_speech_with_the_whole_text(self) -> None:
        t = self.t
        t.end_speech("text", "whole")  # nothing streamed: it is made now
        t.speak("text", "par")
        t.end_speech("text", "partial and the rest")
        self.assertEqual([i["text"] for i in t.items], ["whole", "partial and the rest"])
        t.end_speech("text")  # nothing live: nothing
        self.assertEqual(len(t.items), 2)

    def test_tool_start_is_said_once_and_may_learn_more(self) -> None:
        t = self.t
        t.tool_start("c1", "shell", {"command": "ls"})
        t.tool_start("c1", "shell", {"command": "ls -la"}, server=None)  # more of it is known
        self.assertEqual((len(t.items), t.items[0]["input"]), (1, {"command": "ls -la"}))
        t.tool_end("c1", "a\nb")
        t.tool_start("c1", "shell", {"command": "other"})  # said again after its end: no change
        self.assertEqual((t.items[0]["status"], t.items[0]["input"]["command"]), ("ok", "ls -la"))

    def test_tool_of_a_server(self) -> None:
        self.t.tool_start("c1", "task_list", {}, server="dashboard")
        self.assertEqual(self.t.items[0]["server"], "dashboard")

    def test_tool_end_error_and_unknown(self) -> None:
        t = self.t
        t.tool_start("c1", "x")
        t.tool_end("c1", "boom", error=True)
        t.tool_end("nope", "ignored")
        self.assertEqual((t.items[0]["status"], t.items[0]["result"], len(t.items)), ("err", "boom", 1))

    def test_ask_and_answer(self) -> None:
        t = self.t
        t.user("go")
        t.tool_start("c1", "shell", {"command": "rm x"})
        t.ask("r1", "c1", "Run command", {"command": "rm x"}, [{"kind": "allow_always"}])
        self.assertEqual((t.state, t.items[1]["perm"]["state"], t.items[1]["perm"]["name"]), ("ask", "pending", "Run command"))
        ask = t.answer("r1", "allowed")
        self.assertEqual((ask["input"], ask["sug"], t.state), ({"command": "rm x"}, [{"kind": "allow_always"}], "busy"))

    def test_end_turn_settles_everything(self) -> None:
        t = self.t
        t.user("go")
        t.speak("text", "work")
        t.tool_start("c1", "shell", {})
        t.ask("r1", "c1", "Run", {})
        t.end_turn(error="it broke")
        self.assertEqual([(i["k"], i.get("status"), i.get("live")) for i in t.items], [("user", None, None), ("text", None, False), ("tool", "stopped", False), ("note", None, None)])
        self.assertEqual((t.state, t.items[2]["perm"]["state"], t.items[-1]["level"]), ("idle", "cancelled", "err"))

    def test_a_stopped_turn_says_nothing_of_its_end(self) -> None:
        t = self.t
        t.user("go")
        t.tool_start("c1", "shell", {})
        t.stopping = True
        t.tool_end("c1", "cut", error=True)
        t.end_turn(error="cancelled")
        self.assertEqual(([i["k"] for i in t.items], t.items[1]["status"]), (["user", "tool"], "stopped"))

    def test_init(self) -> None:
        t = self.t
        t.init("S", "model-x", "plan")
        t.init(model="model-y")  # only what is given changes
        self.assertEqual((t.session_id, t.model, t.mode), ("S", "model-y", "plan"))


if __name__ == "__main__":
    unittest.main()
