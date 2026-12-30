import json
import time
import unittest
from pathlib import Path
from unittest import mock

from tests import WS  # noqa: F401 (harness first)
from tests.test_chat import Base, until

from dash import expr
from dash.ext import chat, flow, work


def node(i: str, t: str, **kw) -> dict:
    return {"id": i, "type": t, "x": 0, "y": 0} | kw


def doc(nodes: list[dict], edges: list[list], roles: list[dict] | None = None) -> dict:
    role = {"id": "r1", "name": "Dev", "program": "claude", "prompt": "Be brief."}
    return {"roles": roles if roles is not None else [role], "flows": [{"id": "f1", "name": "F", "on": True, "nodes": nodes, "edges": edges}], "widgets": {}}


class Clean(unittest.TestCase):
    def test_default_is_valid(self) -> None:
        d = flow.clean(flow.default())
        self.assertEqual((len(d["roles"]), len(d["flows"][0]["nodes"])), (1, 2))

    def test_circle_refused(self) -> None:
        d = doc([node("a", "action"), node("b", "action")], [["a", "b", ""], ["b", "a", ""]])
        with self.assertRaisesRegex(ValueError, "circle"):
            flow.clean(d)

    def test_unknown_things_refused(self) -> None:
        with self.assertRaises(ValueError):
            flow.clean(doc([node("a", "magic")], []))
        with self.assertRaises(ValueError):
            flow.clean(doc([node("a", "action")], [["a", "zzz", ""]]))
        with self.assertRaises(ValueError):
            flow.clean(doc([node("a", "action"), node("a", "action")], []))
        with self.assertRaisesRegex(ValueError, "prompt"):
            flow.clean(doc([node("a", "action"), node("p", "prompt")], [["a", "p", ""]]))
        with self.assertRaises(TypeError):
            flow.clean([])

    def test_values_are_cut_to_what_is_known(self) -> None:
        d = flow.clean(doc([node("a", "trigger", kind="x", time="99:99", x=10**9)], []))
        n = d["flows"][0]["nodes"][0]
        self.assertEqual((n["kind"], n["time"], n["x"]), ("manual", "09:00", 20000))

    def test_render(self) -> None:
        v = {"trigger": {"task": {"title": "Fix it"}}, "prev": {"text": "ok"}}
        self.assertEqual(flow.render("{{trigger.task.title}}: {{ prev.text }} {{nope.x}}|", v), "Fix it: ok |")


class Expr(unittest.TestCase):
    DATA = {"trigger": {"task": {"title": "Fix"}, "json": {"n": 3}}, "prev": {"text": 'ok ```json\n{"a": [1, 2]}\n``` end', "json": {"k": "v"}}, "n-1": {"text": "dash"}}

    def render(self, src: str):
        return expr.render(src, self.DATA)

    def test_values_and_text(self) -> None:
        self.assertEqual(self.render("{{trigger.task.title}}!"), "Fix!")
        self.assertEqual(self.render("{{ prev.json }}"), {"k": "v"})  # one {{ }} keeps the data
        self.assertEqual(self.render("{{ json(prev.text).a[1] }}"), 2)
        self.assertEqual(self.render("{{ trigger.json.n > 2 }}"), True)
        self.assertEqual(self.render("{{n-1.text}}"), "dash")
        self.assertEqual(self.render("{{ lower(prev.json.k) + '1' }}"), "v1")
        self.assertEqual(self.render("{{ default(nope, 'z') }}"), "z")
        self.assertEqual(self.render("{{ re_find('PR-42 x', 'PR-(\\\\d+)', 1) }}"), "42")

    def test_what_is_missing_is_empty(self) -> None:
        self.assertEqual(self.render("[{{ nope.x.y }}]"), "[]")
        self.assertEqual(self.render("{{ prev.json.zzz[3] }}"), None)

    def test_nothing_unsafe_runs(self) -> None:
        for bad in ("().__class__", "open('x')", "'a' * 9", "'x'.format()", "__import__('os')", "[x for x in prev]", "2 ** 9", "lambda: 1"):
            errs: list[str] = []
            self.assertIn(expr.render("{{ " + bad + " }}", self.DATA, errs), (None, ""), bad)
            self.assertEqual(len(errs), 1, bad)


class Runs(Base):
    def setUp(self) -> None:
        super().setUp()
        self.addCleanup(flow.RUNS.clear)
        self.dir = Path(self.log).parent
        for p in (mock.patch.object(flow, "RUNS_DIR", self.dir / "flows"), mock.patch.object(flow, "path_of", lambda project: self.dir / "flow.json")):
            p.start()
        flow.RUNS.clear()
        flow._cache.clear()

    def keep(self, d: dict) -> None:
        flow.save_doc("", flow.clean(d))

    def finish(self, secs: float = 15) -> dict:
        until(lambda: flow.runs_of("") and flow.runs_of("")[0]["state"] in ("ok", "failed", "stopped"), "the run", secs)
        return flow.runs_of("")[0]

    def test_trigger_prompt_agent_action(self) -> None:
        self.keep(doc([node("t", "trigger", kind="manual"), node("p", "prompt", text="Context A"), node("a", "agent", role="r1", task="Do {{trigger.kind}}"),
                       node("n", "action", kind="notify", title="done: {{a.text}}")], [["t", "a", ""], ["p", "a", ""], ["a", "n", ""]]))
        self.assertEqual(flow.start_run("", "f1"), {})
        run = self.finish()
        self.assertEqual((run["state"], {k: s["state"] for k, s in run["steps"].items()}), ("ok", {"t": "ok", "p": "ok", "a": "ok", "n": "ok"}))
        c = chat.CHATS[run["steps"]["a"]["chat"]]
        self.assertEqual(self.texts(c)[0], "Context A\n\nDo manual")
        self.assertEqual(c.role, "Be brief.")
        self.assertIn("got: Context A", json.loads(run["steps"]["a"]["out"])["text"])
        self.assertTrue(chat.role_file(c).read_text().endswith("Be brief.\n"))
        self.assertTrue(flow.runs_file("").is_file())
        chat.close(c)
        self.assertFalse(chat.role_file(c).exists())

    def steps(self, run: dict) -> dict:
        return {k: s["state"] for k, s in run["steps"].items()}

    def test_if_takes_one_branch_and_the_branches_meet(self) -> None:
        for value, took, other in (("5", "yes", "no"), ("1", "no", "yes")):
            flow.RUNS.clear()
            self.keep(doc([node("t", "trigger", data=json.dumps({"n": value})), node("i", "if", rules=[{"left": "{{ trigger.json.n }}", "op": "gt", "right": "3"}]),
                           node("yes", "action", kind="notify", title="big"), node("no", "action", kind="notify", title="small"), node("end", "action", kind="notify", title="{{prev.text}}")],
                          [["t", "i", ""], ["i", "yes", "", "true"], ["i", "no", "", "false"], ["yes", "end", ""], ["no", "end", ""]]))
            flow.start_run("", "f1")
            run = self.finish()
            self.assertEqual(run["state"], "ok")
            self.assertEqual((run["steps"][took]["state"], run["steps"][other]["state"], run["steps"]["end"]["state"]), ("ok", "skipped", "ok"))
            self.assertIn("big" if took == "yes" else "small", json.loads(run["steps"]["end"]["out"])["text"])

    def test_if_any_and_empty(self) -> None:
        self.keep(doc([node("t", "trigger"), node("i", "if", all=False, rules=[{"left": "a", "op": "eq", "right": "b"}, {"left": "x", "op": "contains", "right": "x"}]),
                       node("e", "if", rules=[]), node("n", "action", kind="notify")], [["t", "i", ""], ["i", "e", "", "true"], ["e", "n", "", "true"]]))
        flow.start_run("", "f1")
        run = self.finish()
        self.assertEqual((run["state"], run["steps"]["n"]["state"]), ("ok", "ok"))

    def test_switch_takes_the_first_case_that_fits_else_else(self) -> None:
        cases = [{"op": "eq", "right": "red", "label": "R"}, {"op": "contains", "right": "re", "label": "RE"}]
        for val, took in (("red", "0"), ("green", "1"), ("blue", "else")):
            flow.RUNS.clear()
            self.keep(doc([node("t", "trigger", data=json.dumps({"c": val})), node("s", "switch", value="{{ trigger.json.c }}", cases=cases),
                           node("a", "action", kind="notify"), node("b", "action", kind="notify"), node("z", "action", kind="notify")],
                          [["t", "s", ""], ["s", "a", "", "0"], ["s", "b", "", "1"], ["s", "z", "", "else"]]))
            flow.start_run("", "f1")
            run = self.finish()
            self.assertEqual({k: v for k, v in self.steps(run).items() if k in "abz"}, {k: "ok" if k == {"0": "a", "1": "b", "else": "z"}[took] else "skipped" for k in "abz"})

    def test_set_makes_data_and_later_steps_read_it(self) -> None:
        self.keep(doc([node("t", "trigger", data='{"title": "Fix it", "tags": ["a", "b"]}'), node("s", "set", keep=True, fields=[{"name": "n", "value": "{{ len(trigger.json.tags) }}"}, {"name": "up", "value": "{{ upper(trigger.json.title) }}"}]),
                       node("a", "action", kind="notify", title="{{ prev.json.title }}/{{ s.n }}/{{ prev.up }}")], [["t", "s", ""], ["s", "a", ""]]))
        flow.start_run("", "f1")
        run = self.finish()
        self.assertEqual(json.loads(run["steps"]["s"]["out"])["json"], {"title": "Fix it", "tags": ["a", "b"], "n": 2, "up": "FIX IT"})
        self.assertEqual(json.loads(run["steps"]["a"]["in"])["title"], "Fix it/2/FIX IT")

    def test_an_agent_can_hand_on_json(self) -> None:
        self.keep(doc([node("t", "trigger"), node("a", "agent", role="r1", task='Reply {"a": 1}', output="json"), node("n", "action", kind="notify", title="{{ a.json.a }}")], [["t", "a", ""], ["a", "n", ""]]))
        flow.start_run("", "f1")
        run = self.finish()
        self.assertEqual((run["state"], json.loads(run["steps"]["a"]["out"])["json"]), ("ok", {"a": 1}))
        self.assertEqual(json.loads(run["steps"]["n"]["in"])["title"], "1")

    def test_an_agent_that_does_not_give_json_fails_the_step(self) -> None:
        self.keep(doc([node("t", "trigger"), node("a", "agent", role="r1", task="no braces here", output="json"), node("n", "action", kind="notify")], [["t", "a", ""], ["a", "n", ""]]))
        flow.start_run("", "f1")
        run = self.finish()
        self.assertEqual((run["state"], self.steps(run)["a"], self.steps(run)["n"]), ("failed", "failed", "skipped"))

    def test_bad_expressions_warn_and_go_on(self) -> None:
        self.keep(doc([node("t", "trigger"), node("a", "action", kind="notify", title="x{{ open('f') }}y")], [["t", "a", ""]]))
        flow.start_run("", "f1")
        run = self.finish()
        self.assertEqual((run["state"], json.loads(run["steps"]["a"]["in"])["title"]), ("ok", "xy"))
        self.assertIn("only the helpers", run["steps"]["a"]["warn"])

    def test_a_manual_trigger_with_bad_data_does_not_start(self) -> None:
        self.keep(doc([node("t", "trigger", data="{oops")], []))
        self.assertEqual(flow.start_run("", "f1")["toast"]["kind"], "err")

    def test_ports_are_cleaned(self) -> None:
        d = flow.clean(doc([node("t", "trigger"), node("i", "if"), node("n", "action")], [["t", "i", ""], ["i", "n", "", "maybe"]]))
        self.assertEqual(d["flows"][0]["edges"][1][3], "")

    def test_a_missing_role_fails_and_skips_the_rest(self) -> None:
        self.keep(doc([node("t", "trigger"), node("a", "agent", role="zzz", task="x"), node("n", "action", kind="notify")], [["t", "a", ""], ["a", "n", ""]]))
        flow.start_run("", "f1")
        run = self.finish()
        self.assertEqual((run["state"], run["steps"]["a"]["state"], run["steps"]["n"]["state"]), ("failed", "failed", "skipped"))

    def test_gate_allows_and_denies(self) -> None:
        self.keep(doc([node("t", "trigger"), node("g", "gate", text="ok?"), node("n", "action", kind="notify", title="x")], [["t", "g", ""], ["g", "n", ""]]))
        for allow, state, step in ((True, "ok", "ok"), (False, "stopped", "skipped")):
            flow.RUNS.clear()
            flow.start_run("", "f1")
            until(lambda: flow.GATES, "the gate")
            self.assertEqual(flow.runs_of("")[0]["state"], "waiting")
            flow.gate("", flow.runs_of("")[0]["id"], "g", allow)
            run = self.finish()
            self.assertEqual((run["state"], run["steps"]["n"]["state"]), (state, step))

    def test_stop_ends_a_waiting_run(self) -> None:
        self.keep(doc([node("t", "trigger"), node("g", "gate")], [["t", "g", ""]]))
        flow.start_run("", "f1")
        until(lambda: flow.GATES, "the gate")
        flow.stop_run("", flow.runs_of("")[0]["id"])
        self.assertEqual(self.finish()["state"], "stopped")

    def test_task_action_moves_a_task(self) -> None:
        r = work.item_new("Move me", "", "todo")
        self.keep(doc([node("t", "trigger"), node("m", "action", kind="task_status", state="doing", path=r["open"])], [["t", "m", ""]]))
        flow.start_run("", "f1")
        run = self.finish()
        self.assertEqual(run["state"], "ok")
        self.assertEqual(next(i for i in work.items_json() if i["path"] == r["open"])["state"], "doing")

    def test_task_trigger_fires_on_a_move_into_the_column(self) -> None:
        a, b = work.item_new("Alpha", "", "todo")["open"], work.item_new("Beta", "", "todo")["open"]
        self.keep(doc([node("t", "trigger", kind="task", column="doing"), node("n", "action", kind="notify", title="{{trigger.task.title}}")], [["t", "n", ""]]))
        known: dict = {}
        with mock.patch.object(flow, "start_run") as start:
            flow.fire_tasks(known)  # the first look only learns
            self.assertEqual(start.call_count, 0)
            work.item_status(a, "doing")
            flow.fire_tasks(known)
            self.assertEqual([c.args[3]["task"]["title"] for c in start.call_args_list], ["Alpha"])
            flow.fire_tasks(known)  # nothing moved
            self.assertEqual(start.call_count, 1)
            work.item_status(b, "backlog")
            flow.fire_tasks(known)
            self.assertEqual(start.call_count, 1)

    def test_a_move_made_by_a_flow_does_not_fire_it_again(self) -> None:
        a = work.item_new("Gamma", "", "todo")["open"]
        self.keep(doc([node("t", "trigger", kind="task", column="doing"), node("n", "action", kind="notify")], [["t", "n", ""]]))
        known: dict = {}
        with mock.patch.object(flow, "start_run") as start:
            flow.fire_tasks(known)
            flow.MUTED["", Path(a).name] = ("doing", time.time())
            work.item_status(a, "doing")
            flow.fire_tasks(known)
            self.assertEqual(start.call_count, 0)

    def test_schedule_fires_once_a_minute(self) -> None:
        self.keep(doc([node("t", "trigger", kind="schedule", time="09:30", days="weekdays"), node("n", "action", kind="notify")], [["t", "n", ""]]))
        mon, sat = time.strptime("2026-12-28 09:30", "%Y-%m-%d %H:%M"), time.strptime("2026-12-26 09:30", "%Y-%m-%d %H:%M")
        fired: set = set()
        with mock.patch.object(flow, "start_run") as start:
            flow.fire_clock(fired, sat)
            self.assertEqual(start.call_count, 0)
            flow.fire_clock(fired, mon)
            flow.fire_clock(fired, mon)
            self.assertEqual(start.call_count, 1)

    def test_old_running_runs_are_stopped_when_read(self) -> None:
        flow.RUNS_DIR.mkdir(parents=True)
        flow.runs_file("").write_text(json.dumps({"runs": [{"id": "1", "state": "running", "rev": 0, "steps": {"a": {"state": "running"}}}]}))
        r = flow.runs_of("")[0]
        self.assertEqual((r["state"], r["steps"]["a"]["state"]), ("stopped", "stopped"))

    def test_save_route_keeps_a_clean_chart(self) -> None:
        r = flow.save({"project": "", "doc": doc([node("t", "trigger")], [])})
        self.assertIn("doc", r)
        self.assertEqual(flow.load("")["flows"][0]["nodes"][0]["id"], "t")
        self.assertEqual(flow.save({"project": "", "doc": {"flows": [{"id": "f", "nodes": [{"id": "a", "type": "x"}]}]}})["toast"]["kind"], "err")
        self.assertEqual(flow.chart({"project": [""]})["doc"]["flows"][0]["id"], "f1")


if __name__ == "__main__":
    unittest.main()
