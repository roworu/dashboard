import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from tests import WS  # noqa: F401 (harness first)

from dash import core
from dash.agents import claude as claude_agent
from dash.agents.claude import ARGS, ClaudeAdapter
from dash.agents.rpc import RpcError
from dash.ext import chat

FAKE = Path(__file__).resolve().parent / "fake_claude.py"


def until(fn, what: str = "", secs: float = 10):
    """Wait until fn() is true; fail the test after secs."""
    end = time.time() + secs
    while time.time() < end:
        if r := fn():
            return r
        time.sleep(0.02)
    raise AssertionError(f"timed out: {what}")


def fake_argv(self: ClaudeAdapter) -> list[str]:
    """The fake in place of claude, with a marker before the arguments the real one gets."""
    return [str(FAKE), "--dash", *ARGS, *self.picked(), *(["--resume", sid] if (sid := self.link.transcript.session_id or self.ctx.session) else [])]


class Base(unittest.TestCase):
    """Chats run the real extension against tests/fake_claude.py as the agent's program."""

    def setUp(self) -> None:
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        self.log = d / "log"
        self.patches = [
            mock.patch.object(chat, "DIR", d / "chats"),
            mock.patch.dict(chat._next, {"id": 0}),
            mock.patch.dict(os.environ, {"FAKE_LOG": str(self.log)}),
            mock.patch.object(ClaudeAdapter, "argv", fake_argv),
            mock.patch.object(claude_agent, "PROGRAM", [str(FAKE), "--dash"]),  # the models are asked of it too
            mock.patch.dict(chat.CATALOG, clear=True),
        ]
        for p in self.patches:
            p.start()
        self.addCleanup(mock.patch.stopall)
        self.addCleanup(self.end)

    def end(self) -> None:
        for c in list(chat.CHATS.values()):
            chat.close(c)

    def start(self, prompt: str = "", parent: str = "") -> chat.Chat:
        return chat.CHATS[chat.start_agent("root", "", prompt, "claude", "", parent)["chat"]]

    def runs(self) -> list[dict]:
        return [json.loads(l) for l in self.log.read_text().splitlines()] if self.log.exists() else []

    def texts(self, c: chat.Chat) -> list[str]:
        return [i["text"] for i in c.tr.items if i["k"] in ("user", "text")]


class Basics(Base):
    def test_a_message_gets_an_answer(self) -> None:
        c = self.start("hi")
        until(lambda: c.tr.state == "idle" and len(c.tr.items) == 2, "the answer")
        self.assertEqual(self.texts(c), ["hi", "got: hi"])
        self.assertEqual((c.tr.model, c.tr.session_id), ("fake-model", "fake-session-1"))
        run = self.runs()[0]
        self.assertEqual((run["args"][:2], run["tab"], run["parent"]), (["--dash", "-p"], c.session, ""))
        self.assertIn("--permission-prompt-tool", run["args"])
        self.assertNotIn("--resume", run["args"])
        self.assertEqual(run["cwd"], str(WS))

    def test_no_process_before_the_first_message(self) -> None:
        c = self.start()
        self.assertEqual((c.adapter, self.runs(), c.tr.items), (None, [], []))
        self.assertTrue(chat.file_of(c).is_file())

    def test_same_process_for_every_message(self) -> None:
        c = self.start("hi")
        until(lambda: c.tr.state == "idle" and c.tr.items, "first")
        chat.send(c, "again")
        until(lambda: self.texts(c)[-1] == "got: again", "second")
        self.assertEqual(len(self.runs()), 1)

    def test_empty_message_is_nothing(self) -> None:
        c = self.start()
        chat.send(c, "   ")
        self.assertEqual((c.tr.items, c.adapter), ([], None))

    def test_parent_is_told_to_the_agent(self) -> None:
        c = self.start("hi", parent="tab-7")
        until(lambda: self.runs(), "run")
        self.assertEqual(self.runs()[0]["parent"], "tab-7")
        self.assertEqual(c.parent, "tab-7")

    def test_no_agent_program(self) -> None:
        with mock.patch.object(ClaudeAdapter, "argv", lambda self: ["/no/such/claude"]):
            c = self.start()
            chat.send(c, "hi")
        self.assertEqual((c.tr.state, c.tr.items[-1]["level"]), ("idle", "err"))
        self.assertIn("Cannot start", c.tr.items[-1]["text"])

    def test_folder_gone(self) -> None:
        c = self.start()
        c.cwd = Path("/no/such/folder")
        chat.send(c, "hi")
        self.assertIn("The folder is gone", c.tr.items[-1]["text"])
        self.assertEqual(c.tr.state, "idle")


class Permissions(Base):
    def test_allow(self) -> None:
        c = self.start("tool")
        until(lambda: c.tr.state == "ask", "the ask")
        tool = c.tr.items[1]
        self.assertEqual((tool["name"], tool["perm"]["state"]), ("Write", "pending"))
        chat.answer(c, tool["perm"]["req"], True)
        until(lambda: c.tr.state == "idle", "end of turn")
        self.assertEqual((c.tr.items[1]["status"], c.tr.items[1]["perm"]["state"], self.texts(c)[-1]), ("ok", "allowed", "written"))
        resp = [r["response"] for r in self.runs() if "response" in r][0]
        self.assertEqual((resp["behavior"], resp["updatedInput"]["file_path"]), ("allow", "/tmp/a.txt"))
        self.assertNotIn("updatedPermissions", resp)

    def test_allow_always_passes_the_suggestions(self) -> None:
        c = self.start("tool")
        until(lambda: c.tr.state == "ask", "the ask")
        chat.answer(c, c.tr.items[1]["perm"]["req"], True, always=True)
        until(lambda: c.tr.state == "idle", "end of turn")
        resp = [r["response"] for r in self.runs() if "response" in r][0]
        self.assertEqual(resp["updatedPermissions"], [{"type": "setMode", "mode": "acceptEdits", "destination": "session"}])

    def test_deny(self) -> None:
        c = self.start("tool")
        until(lambda: c.tr.state == "ask", "the ask")
        chat.answer(c, c.tr.items[1]["perm"]["req"], False, text="no thanks")
        until(lambda: c.tr.state == "idle", "end of turn")
        self.assertEqual((c.tr.items[1]["status"], c.tr.items[1]["perm"]["state"], self.texts(c)[-1]), ("denied", "denied", "not written"))
        self.assertEqual([r["response"] for r in self.runs() if "response" in r][0]["message"], "no thanks")

    def test_answer_twice_or_unknown(self) -> None:
        c = self.start("tool")
        until(lambda: c.tr.state == "ask", "the ask")
        req = c.tr.items[1]["perm"]["req"]
        self.assertEqual(chat.answer(c, "nope", True)["toast"]["kind"], "err")
        self.assertEqual(chat.answer(c, req, True), {})
        self.assertEqual(chat.answer(c, req, True)["toast"]["kind"], "err")

    def test_answers_of_a_question_go_into_its_input(self) -> None:
        c = self.start("tool")
        until(lambda: c.tr.state == "ask", "the ask")
        chat.answer(c, c.tr.items[1]["perm"]["req"], True, answers={"Which?": "A"})
        until(lambda: any("response" in r for r in self.runs()), "answer")
        self.assertEqual([r["response"] for r in self.runs() if "response" in r][0]["updatedInput"]["answers"], {"Which?": "A"})

    def test_mode_is_sent_before_the_next_message(self) -> None:
        c = self.start()
        self.assertEqual(chat.set_mode(c, "bogus")["toast"]["kind"], "err")
        chat.set_mode(c, "acceptEdits")
        self.assertEqual(c.tr.mode, "acceptEdits")
        chat.send(c, "hi")
        until(lambda: c.tr.state == "idle" and len(c.tr.items) == 2, "answer")


class Turns(Base):
    def test_stop_interrupts_quietly(self) -> None:
        c = self.start("sleep")
        until(lambda: c.tr.items[-1]["k"] == "tool", "the tool")
        chat.interrupt(c)
        until(lambda: c.tr.state == "idle", "stop")
        self.assertEqual([i["k"] for i in c.tr.items], ["user", "tool"])
        self.assertEqual(c.tr.items[1]["status"], "stopped")
        chat.send(c, "hi")  # the same process goes on
        until(lambda: self.texts(c)[-1] == "got: hi", "answer")
        self.assertEqual(len(self.runs()), 1)

    def test_a_message_while_working_waits_its_turn(self) -> None:
        c = self.start("slow one")
        until(lambda: c.tr.state == "busy", "busy")
        chat.send(c, "two")
        chat.send(c, "three")
        self.assertEqual((chat.meta(c)["queue"], self.texts(c)), (["two", "three"], ["slow one"]))  # they show under the chat, not in it
        until(lambda: self.texts(c)[-1] == "got: three" and c.tr.state == "idle", "all answered")
        self.assertEqual(self.texts(c), ["slow one", "got: slow one", "two", "got: two", "three", "got: three"])
        self.assertEqual(chat.meta(c)["queue"], [])

    def test_a_waiting_message_can_be_taken_back(self) -> None:
        c = self.start("slow one")
        until(lambda: c.tr.state == "busy", "busy")
        chat.send(c, "two")
        chat.send(c, "three")
        chat.unqueue(c, 0)
        chat.unqueue(c, 5)  # none there
        until(lambda: c.tr.state == "idle" and len(c.tr.items) == 4, "answers")
        self.assertEqual(self.texts(c), ["slow one", "got: slow one", "three", "got: three"])

    def test_agent_dies_and_the_next_message_resumes(self) -> None:
        c = self.start("hi")
        until(lambda: c.tr.state == "idle" and len(c.tr.items) == 2, "first")
        chat.send(c, "die")
        until(lambda: not c.adapter.alive and c.tr.items[-1]["k"] == "note", "the end")
        self.assertEqual((c.tr.items[-1]["level"], c.tr.state), ("err", "idle"))
        self.assertIn("fake claude: it broke", c.tr.items[-1]["text"])
        chat.send(c, "hi")
        until(lambda: self.texts(c)[-1] == "got: hi", "answer")
        run = self.runs()[-1]
        self.assertEqual(run["args"][run["args"].index("--resume") + 1], "fake-session-1")


class Kept(Base):
    def test_chat_comes_back_after_a_restart(self) -> None:
        c = self.start("hi")
        until(lambda: c.tr.state == "idle" and len(c.tr.items) == 2, "answer")
        chat.rename(c, "my chat")
        chat.describe(c, "  about   things ")
        chat.stop()  # the server restarts: processes end, chats are kept
        until(lambda: not c.adapter.alive, "process end")
        chat.CHATS.clear()
        chat.project_open("")
        c2 = chat.CHATS[c.id]
        self.assertEqual((c2.name, c2.desc, c2.cwd, c2.agent, c2.adapter), ("my chat", "about things", WS, "claude", None))
        self.assertEqual(self.texts(c2), ["hi", "got: hi"])
        self.assertEqual(c2.tr.session_id, "fake-session-1")
        chat.send(c2, "more")
        until(lambda: self.texts(c2)[-1] == "got: more", "answer")
        self.assertIn("--resume", self.runs()[-1]["args"])

    def test_restart_cuts_off_a_turn_and_says_so(self) -> None:
        c = self.start("sleep")
        until(lambda: c.tr.items[-1]["k"] == "tool", "the tool")
        chat.stop()
        self.assertEqual((c.tr.state, c.tr.items[-1]["level"]), ("idle", "warn"))
        chat.CHATS.clear()
        chat.project_open("")
        self.assertEqual(chat.CHATS[c.id].tr.items[1]["status"], "stopped")

    def test_the_file_is_private(self) -> None:
        c = self.start("hi")
        self.assertEqual(oct(chat.file_of(c).stat().st_mode)[-3:], "600")

    def test_saves_at_the_same_time_do_not_trip_over_each_other(self) -> None:
        c = self.start("hi")
        until(lambda: c.tr.state == "idle" and len(c.tr.items) == 2, "answer")
        with mock.patch("builtins.print") as said:
            ts = [threading.Thread(target=lambda: [chat.save(c) for _ in range(30)]) for _ in range(6)]
            for t in ts:
                t.start()
            for t in ts:
                t.join()
        self.assertEqual(said.call_args_list, [])  # "not saved" says it
        self.assertEqual(json.loads(chat.file_of(c).read_text())["title"], c.title)
        self.assertEqual(list(chat.file_of(c).parent.glob("*.tmp")), [])

    def test_unreadable_files_are_skipped(self) -> None:
        c = self.start()
        (chat.folder("") / "9.json").write_text("{not json")
        (chat.folder("") / "10.json").write_text(json.dumps({"agent": "gone", "cwd": "/", "title": "x"}))
        chat.CHATS.clear()
        chat.project_open("")
        self.assertEqual(list(chat.CHATS), [c.id])

    def test_numbers_continue_above_kept_chats(self) -> None:
        self.start()
        chat._next["id"] = 0
        self.assertEqual(chat.new_id(), 2)

    def test_close_ends_the_process_and_forgets_it(self) -> None:
        c = self.start("hi")
        until(lambda: c.adapter and c.adapter.alive and c.tr.state == "idle", "answer")
        proc = c.adapter.sess.proc
        chat.close(c)
        until(lambda: proc.poll() is not None, "process end")
        self.assertEqual((chat.CHATS, chat.file_of(c).exists()), ({}, False))

    def test_project_close_ends_its_chats(self) -> None:
        self.start()
        b = self.start()
        b.project = "other"
        chat.project_close("")
        self.assertEqual(list(chat.CHATS), [b.id])


class ToThePage(Base):
    def test_sse_sends_what_is_new_and_what_changed(self) -> None:
        c = self.start("hi")
        until(lambda: c.tr.state == "idle" and len(c.tr.items) == 2, "answer")
        client: dict = {}
        events = lambda: [e for e in chat.sse(client) if e[0] != "agent"]  # the agent event is tested below
        first = events()
        self.assertEqual([(ev, d["id"], d["all"], [i["k"] for i in d["items"]]) for ev, d in first], [("chat", c.id, True, ["user", "text"])])
        self.assertEqual((first[0][1]["st"], first[0][1]["alive"], first[0][1]["model"]), ("idle", True, "fake-model"))
        self.assertEqual(events(), [])
        chat.rename(c, "x")  # no item changed: the tab still tells
        (_, d), = events()
        self.assertEqual((d["name"], d["items"], d["all"]), ("x", [], False))
        chat.send(c, "hi")
        until(lambda: c.tr.state == "idle" and len(c.tr.items) == 4, "answer")
        (_, d), = events()
        self.assertEqual([i["k"] for i in d["items"]], ["user", "text"])
        chat.close(c)
        self.assertEqual(events(), [("chat_closed", {"id": c.id})])
        self.assertEqual(events(), [])

    def test_the_agent_in_use_is_told_once_and_when_it_changes(self) -> None:
        client: dict = {}
        self.assertEqual(chat.sse(client), [("agent", {"name": "claude"})])
        self.assertEqual(chat.sse(client), [])
        with mock.patch.object(chat, "agent", return_value=None):
            self.assertEqual(chat.sse(client), [("agent", {"name": None})])

    def test_use_agent(self) -> None:
        with mock.patch.object(chat, "set_setting") as put:
            self.assertEqual(chat.use_agent("claude")["toast"]["kind"], "info")
        put.assert_called_once_with("agent", "claude")
        self.assertEqual(chat.use_agent("nope")["toast"]["kind"], "err")

    def test_start_errors(self) -> None:
        self.assertEqual(chat.start_agent("nope", "x", "", "claude")["toast"]["kind"], "err")  # a kind that is not there
        with mock.patch.object(chat, "agent", return_value=None):
            self.assertEqual(chat.start_agent("root", "", "")["toast"]["kind"], "err")
        with mock.patch.dict(core.PROJECTS, clear=True):
            self.assertEqual(chat.start_agent("thing", "x", "")["toast"]["kind"], "err")

    def test_the_tab_of_a_folder_in_another_project(self) -> None:
        """A tab belongs to the project its folder is in; one for a folder outside any goes to the project asked for."""
        tg = core.Target(Path("/elsewhere"), "T")
        with mock.patch.dict(core.TARGETS, {"thing": lambda n: tg}):
            r = chat.start_agent("thing", "x", "", "claude", project="")
        self.assertEqual((chat.CHATS[r["chat"]].project, chat.CHATS[r["chat"]].cwd), ("", Path("/elsewhere")))

    def test_routes(self) -> None:
        c = self.start()
        chat.POST["/chat/send"]({"id": c.id, "text": "hi"})
        until(lambda: c.tr.state == "idle" and len(c.tr.items) == 2, "answer")
        chat.POST["/chat/rename"]({"id": c.id, "name": "n"})
        self.assertEqual(c.name, "n")
        with self.assertRaises(ValueError):
            chat.POST["/chat/send"]({"id": 999, "text": "x"})
        chat.POST["/chat/close"]({"id": c.id})
        self.assertEqual(chat.CHATS, {})


class Hooks(Base):
    def test_report_is_a_message_to_the_parent_chat(self) -> None:
        parent = self.start()
        child = self.start()
        r = chat.report("", child.session, parent.session, "all done")
        self.assertEqual(r["toast"]["kind"], "info")
        until(lambda: self.texts(parent)[-1].startswith("got: Report from"), "parent answer")
        self.assertIn(f"Report from claude (chat {child.id}):\nall done", self.texts(parent)[0])

    def test_report_waits_when_the_parent_is_working(self) -> None:
        parent = self.start("slow x")
        child = self.start()
        until(lambda: parent.tr.state == "busy", "busy")
        chat.report("", child.session, parent.session, "result")
        self.assertEqual(len(parent.queue), 1)
        until(lambda: parent.tr.state == "idle" and len(parent.tr.items) == 4, "both answered")

    def test_report_to_a_closed_chat(self) -> None:
        self.assertEqual(chat.report("", "tab-3", "chat-99", "x")["toast"]["kind"], "err")

    def test_label(self) -> None:
        c = self.start()
        self.assertEqual(chat.tab_label("", c.session), f"claude (chat {c.id})")
        self.assertEqual(chat.tab_label("", "tab-1"), "")


class Context(Base):
    """What an agent runs with: the project's system prompt, MCP servers, the command line saved in Settings."""

    def ctx(self, **kw):
        c = self.start()
        c.parent = kw.pop("parent", "")
        with mock.patch.object(chat, "setting", side_effect=lambda k, d=None: kw.get(k, d)):
            return chat.context(c), c

    def test_system_prompt_as_text_and_as_a_file(self) -> None:
        x, c = self.ctx()
        self.assertTrue(x.system.startswith("# ws project"))
        self.assertEqual(x.system_file.read_text(), x.system)
        self.assertNotIn(str(WS), str(x.system_file))  # outside the project

    def test_the_dashboard_tools_know_their_tab(self) -> None:
        x, c = self.ctx(parent="chat-7")
        self.assertEqual(x.mcp["dashboard"]["env"], {"DASHBOARD_TAB": c.session, "DASHBOARD_PARENT": "chat-7"})
        self.assertEqual(x.mcp["dashboard"]["command"], core.mcp_server("")["command"])
        self.assertEqual((x.env["DASHBOARD_TAB"], x.env["DASHBOARD_PARENT"]), (c.session, "chat-7"))

    def test_dashboard_tools_off_for_an_agent(self) -> None:
        x, _ = self.ctx(mcp_off=["claude"])
        self.assertNotIn("dashboard", x.mcp)

    def test_servers_added_in_the_mcp_view(self) -> None:
        own = {"ex": {"command": "npx", "args": ["-y", "ex"]}}
        mod = mock.Mock(spec=["agent_mcp"], agent_mcp=lambda n: own)
        with mock.patch.object(core, "EXTS", [mod]):
            x, _ = self.ctx()
        self.assertEqual(sorted(x.mcp), ["dashboard", "ex"])

    def test_command_line_hooks(self) -> None:
        seen = []
        mod = mock.Mock(spec=["agent_cmd"], agent_cmd=lambda name, argv: seen.append((name, list(argv))) or [*argv, "--x"])
        with mock.patch.object(core, "EXTS", [mod]):
            x, _ = self.ctx()
            self.assertEqual(x.custom(["claude", "-p"]), ["claude", "-p", "--x"])
        self.assertEqual(seen, [("claude", ["claude", "-p"])])

    def test_env_has_no_claude_code_variables_of_a_parent(self) -> None:
        with mock.patch.dict(os.environ, {"CLAUDECODE": "1", "CLAUDECODE_X": "2", "KEEP": "y"}):
            e = chat.agent_env()
        self.assertEqual((e.get("CLAUDECODE"), e.get("CLAUDECODE_X"), e["KEEP"]), (None, None, "y"))

    def test_the_session_and_mode_of_the_chat_go_along(self) -> None:
        c = self.start()
        c.tr.session_id, c.tr.mode = "S9", "plan"
        self.assertEqual((chat.context(c).session, chat.context(c).mode), ("S9", "plan"))


if __name__ == "__main__":
    unittest.main()


class Picks(Base):
    """The model and the effort of a chat: listed by the agent, picked by the user, taken at once or by the next process."""

    def controls(self) -> list[dict]:
        return [r for r in self.runs() if "control" in r]

    def idle(self, prompt: str = "hi") -> chat.Chat:
        c = self.start(prompt)
        until(lambda: c.tr.state == "idle" and len(c.tr.items) == 2, "answer")
        return c

    def test_the_agent_lists_its_models_with_their_efforts(self) -> None:
        c = self.start()
        found = {m["id"]: m for m in chat.models(c)}
        self.assertEqual(list(found), ["default", "opus", "haiku"])
        self.assertEqual((found["default"]["label"], found["default"]["default"], found["default"]["efforts"]), ("Default (recommended)", True, ["low", "medium", "high"]))
        self.assertEqual(found["opus"]["efforts"], ["low", "medium", "high", "xhigh", "max"])
        self.assertEqual((found["haiku"]["efforts"], found["haiku"]["default"]), ([], False))  # no effort to pick
        self.assertEqual(found["opus"]["note"], "For hard problems")

    def test_the_list_is_kept_and_asked_again_on_request(self) -> None:
        c = self.start()
        probe = mock.Mock(wraps=core.AGENTS["claude"].models)
        with mock.patch.object(core.AGENTS["claude"], "models", probe):
            chat.models(c)
            chat.models(c)
            self.assertEqual(probe.call_count, 1)
            chat.models(c, fresh=True)
            self.assertEqual(probe.call_count, 2)
            chat.CATALOG["claude"] = (time.time() - chat.CATALOG_TTL - 1, chat.CATALOG["claude"][1])  # old
            chat.models(c)
            self.assertEqual(probe.call_count, 3)

    def test_another_login_asks_again(self) -> None:
        c = self.start()
        probe = mock.Mock(wraps=core.AGENTS["claude"].models)
        with mock.patch.object(core.AGENTS["claude"], "models", probe):
            chat.models(c)
            with mock.patch.object(chat, "custom_cmd", lambda a, argv: ["env", "CLAUDE_CONFIG_DIR=/x", *argv]):
                chat.models(c)
                chat.models(c)
            self.assertEqual(probe.call_count, 2)

    def test_asking_for_the_models_runs_no_chat_and_costs_no_message(self) -> None:
        c = self.start()
        chat.models(c)
        self.assertEqual((c.tr.items, c.adapter), ([], None))

    def test_pick_before_the_first_message_starts_the_process_with_flags(self) -> None:
        c = self.start()
        self.assertEqual(chat.pick(c, "opus", "high"), {})
        self.assertEqual((c.model, c.effort), ("opus", "high"))
        chat.send(c, "hi")
        until(lambda: c.tr.state == "idle" and len(c.tr.items) == 2, "answer")
        args = next(r["args"] for r in self.runs() if r.get("args") and "--dash" in r["args"] and "-p" in r["args"] and "--model" in r["args"])
        self.assertEqual((args[args.index("--model") + 1], args[args.index("--effort") + 1]), ("opus", "high"))
        self.assertEqual(c.tr.model, "opus")  # and the agent says it runs on it

    def test_the_default_is_no_flag(self) -> None:
        c = self.start()
        chat.pick(c, "default", "")
        chat.send(c, "hi")
        until(lambda: c.tr.state == "idle" and len(c.tr.items) == 2, "answer")
        self.assertEqual(c.model, "default")
        self.assertTrue(all("--model" not in r["args"] for r in self.runs() if r.get("args") and "-p" in r["args"] and "--dash" in r["args"] and "--input-format" in r["args"]))

    def test_a_process_that_runs_takes_them_at_once(self) -> None:
        c = self.idle()
        pid = c.adapter.pid
        chat.pick(c, "opus", "high")
        until(lambda: len(self.controls()) == 2, "both requests")
        self.assertEqual(self.controls(), [{"control": "set_model", "model": "opus"}, {"control": "apply_flag_settings", "settings": {"effortLevel": "high"}}])
        chat.send(c, "again")
        until(lambda: self.texts(c)[-1] == "got: again", "answer")
        self.assertEqual(c.tr.model, "opus")
        self.assertEqual(c.adapter.pid, pid)  # the same process

    def test_only_what_changed_is_sent(self) -> None:
        c = self.idle()
        chat.pick(c, "opus", "high")
        until(lambda: len(self.controls()) == 2, "both")
        chat.pick(c, "opus", "low")
        until(lambda: len(self.controls()) == 3, "the effort")
        self.assertEqual(self.controls()[-1], {"control": "apply_flag_settings", "settings": {"effortLevel": "low"}})
        chat.pick(c, "opus", "")
        until(lambda: len(self.controls()) == 4, "no effort")
        self.assertEqual(self.controls()[-1]["settings"], {"effortLevel": None})  # takes the setting away
        chat.pick(c, "", "")
        until(lambda: len(self.controls()) == 5, "the default model")
        self.assertEqual(self.controls()[-1], {"control": "set_model", "model": None})

    def test_an_effort_the_model_does_not_take_is_dropped(self) -> None:
        c = self.idle()
        chat.pick(c, "haiku", "high")
        self.assertEqual((c.model, c.effort), ("haiku", ""))
        chat.pick(c, "opus", "max")
        self.assertEqual(c.effort, "max")
        chat.pick(c, "default", "max")  # the default takes up to high
        self.assertEqual(c.effort, "")

    def test_a_model_the_agent_does_not_list_is_refused(self) -> None:
        c = self.idle()
        r = chat.pick(c, "gpt-9", "")
        self.assertEqual(r["toast"]["kind"], "err")
        self.assertIn("does not offer the model gpt-9", r["toast"]["title"])
        self.assertEqual((c.model, c.effort), ("", ""))
        self.assertEqual(self.controls(), [])

    def test_when_the_models_cannot_be_listed(self) -> None:
        c = self.start()
        with mock.patch.object(core.AGENTS["claude"], "models", side_effect=RpcError("not signed in")):
            self.assertEqual(chat.chat_models(c, False), {"models": [], "error": "Cannot list the models of Claude: not signed in"})
            r = chat.pick(c, "opus", "")
            self.assertEqual((r["toast"]["kind"], r["toast"]["title"]), ("err", "Cannot list the models of Claude: not signed in"))
        self.assertEqual(chat.CATALOG, {})  # not kept: the next ask tries again

    def test_taking_the_pick_away(self) -> None:
        c = self.idle()
        chat.pick(c, "opus", "high")
        with mock.patch.object(core.AGENTS["claude"], "models", side_effect=AssertionError("no need to list")):
            self.assertEqual(chat.pick(c, "", ""), {})  # no model to check
        self.assertEqual((c.model, c.effort), ("", ""))

    def test_the_pick_is_kept_with_the_chat(self) -> None:
        c = self.idle()
        chat.pick(c, "opus", "high")
        chat.stop()
        chat.CHATS.clear()
        chat.project_open("")
        c2 = chat.CHATS[c.id]
        self.assertEqual((c2.model, c2.effort), ("opus", "high"))
        self.assertEqual(c2.tr.model, "fake-model")  # what the agent said is the agent's, not the pick
        self.assertEqual(chat.meta(c2)["pick"], {"model": "opus", "effort": "high"})
        chat.send(c2, "more")
        until(lambda: self.texts(c2)[-1] == "got: more", "answer")
        args = next(r["args"] for r in reversed(self.runs()) if "args" in r)
        self.assertEqual((args[args.index("--model") + 1], args[args.index("--effort") + 1], args[args.index("--resume") + 1]), ("opus", "high", "fake-session-1"))

    def test_the_context_carries_the_pick(self) -> None:
        c = self.start()
        chat.pick(c, "opus", "high")
        x = chat.context(c)
        self.assertEqual((x.model, x.effort), ("opus", "high"))

    def test_efforts_an_agent_says_later_are_added_to_the_list(self) -> None:
        c = self.start()
        chat.models(c)
        chat.learn("claude", "haiku", ["low", "high"], "low")
        haiku = next(m for m in chat.CATALOG["claude"][1] if m["id"] == "haiku")
        self.assertEqual((haiku["efforts"], haiku["effort"]), (["low", "high"], "low"))
        chat.learn("claude", "unknown", ["low"], "")  # a model that is not listed, or no list yet: nothing
        chat.learn("other", "x", ["low"], "")

    def test_the_route_for_the_picker(self) -> None:
        c = self.start()
        r = chat.POST["/chat/models"]({"id": c.id})
        self.assertEqual([m["id"] for m in r["models"]], ["default", "opus", "haiku"])
        self.assertEqual(chat.POST["/chat/model"]({"id": c.id, "model": "opus", "effort": "low"}), {})
        self.assertEqual((c.model, c.effort), ("opus", "low"))
        self.assertEqual(chat.meta(c)["pick"], {"model": "opus", "effort": "low"})
        self.assertEqual(chat.POST["/chat/models"]({"id": c.id, "fresh": True})["models"][1]["id"], "opus")


class ContextTest(Base):
    """How full the agent's context window is, and what fills it (Claude Code's /context)."""

    def idle(self, prompt: str = "hi") -> chat.Chat:
        c = self.start(prompt)
        until(lambda: c.tr.state == "idle" and len(c.tr.items) == 2, "answer")
        return c

    def test_nothing_is_known_before_the_agent_runs(self) -> None:
        c = self.start()
        self.assertIsNone(chat.meta(c)["ctx"])
        self.assertEqual(chat.chat_context(c, True), {"context": None})  # no process to ask

    def test_it_is_asked_after_every_turn(self) -> None:
        c = self.idle()
        until(lambda: c.tr.context, "the context")
        x = c.tr.context
        self.assertEqual((x["used"], x["size"], x["percent"]), (21000, 400000, 5.2))
        self.assertEqual([k["id"] for k in x["categories"]], ["system_prompt", "memory_files", "messages", "tools_deferred", "autocompact_buffer", "free_space"])
        self.assertEqual([(f["type"], f["tokens"]) for f in x["files"]], [("User", 184), ("Project", 19)])
        self.assertEqual(chat.meta(c)["ctx"], {"used": 21000, "size": 400000, "percent": 5.2})  # a summary for every page
        chat.send(c, "more")
        until(lambda: c.tr.context["used"] == 22000, "the next turn's")

    def test_the_whole_picture_on_request(self) -> None:
        c = self.idle()
        r = chat.POST["/chat/context"]({"id": c.id, "fresh": True})
        self.assertEqual(r["context"]["used"], 21000)
        self.assertEqual([f["type"] for f in r["context"]["files"]], ["Dashboard", "User", "Project"])  # what the dashboard adds comes first
        self.assertIn("text", r["context"]["files"][1])  # each file carries its text, to unfold
        self.assertEqual(chat.POST["/chat/context"]({"id": c.id})["context"]["used"], 21000)  # as kept, no ask

    def test_it_is_kept_with_the_chat(self) -> None:
        c = self.idle()
        until(lambda: c.tr.context, "the context")
        chat.stop()
        chat.CHATS.clear()
        chat.project_open("")
        c2 = chat.CHATS[c.id]
        self.assertEqual(c2.tr.context["used"], 21000)
        self.assertEqual(chat.chat_context(c2, True)["context"]["files"][1]["type"], "User")  # no process: as kept

    def test_a_process_that_cannot_say(self) -> None:
        c = self.idle()
        until(lambda: c.tr.context, "the context")
        before = dict(c.tr.context)
        with mock.patch.object(c.adapter, "ask", return_value=None):
            c.adapter.refresh_context()
        self.assertEqual(c.tr.context, before)  # what it said last stays

    def test_what_claude_says_is_shown_as_set_context_takes_it(self) -> None:
        self.assertIsNone(claude_agent.context_of({}))
        self.assertIsNone(claude_agent.context_of({"totalTokens": 5}))  # no window
        got = claude_agent.context_of({"totalTokens": 10, "maxTokens": 100, "categories": [{"id": "a", "name": "A", "tokens": 10, "kind": "used"}, {"id": "b"}, "x"],
                                       "memoryFiles": [{"path": "/p", "type": "User", "tokens": 1}, {"type": "Project"}], "gridRows": [[1]]})
        self.assertEqual(got, {"used": 10, "size": 100, "categories": [{"id": "a", "name": "A", "tokens": 10, "kind": "used"}], "files": [{"path": "/p", "type": "User", "tokens": 1}]})
