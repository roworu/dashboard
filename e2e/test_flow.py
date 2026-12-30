import json
import re
from pathlib import Path

from e2e import DATA, WS, PageTest, expect, write

WAIT = 20_000  # ms
WIDGETS = ["prompt", "notes", "agents", "mcp", "repos", "storage", "tabs", "term", "look", "tasks", "kb", "chats", "links", "proj"]
TASKS = DATA / "tasks"


class FlowTest(PageTest):
    """The Flow tab of a project: chart, widgets, editing, saving, a run with a gate, roles and flows."""

    def setUp(self) -> None:
        super().setUp()
        (DATA / "flow.json").unlink(missing_ok=True)  # the default chart: a button trigger and one agent
        self.page.hover("#tabs .proj[data-proj=ws] .ph")
        self.page.click("#tabs [data-flow-open]")
        expect(self.flow(".fnode")).to_have_count(2)
        self.flow("[data-fa=zoom][data-fv=fit]").click()  # the first view of a narrow window leaves the farther widget column out
        self.addCleanup((DATA / "flow.json").unlink, missing_ok=True)

    def flow(self, sel: str = "", **kw):
        """Something in the Flow tab that is shown."""
        return self.page.locator(f".flowtab:not([hidden]) {sel}".strip(), **kw)

    def saved(self) -> dict:
        """Wait until the page has saved; return the chart the server holds."""
        expect(self.flow(".fsave")).to_have_text("Saved", timeout=WAIT)
        return self.page.evaluate("getJSON('/flow?project=ws').then(d => d.doc)")

    def center(self, sel: str) -> tuple[float, float]:
        """The middle of an element on the screen."""
        b = self.flow(sel).bounding_box()
        return b["x"] + b["width"] / 2, b["y"] + b["height"] / 2

    def drag(self, a: tuple[float, float], b: tuple[float, float]) -> None:
        """Press at a, move to b, release."""
        self.page.mouse.move(*a)
        self.page.mouse.down()
        self.page.mouse.move(*b, steps=8)
        self.page.mouse.up()

    def open_widget(self, name: str) -> None:
        """Fit the chart in the view (the cards are clipped, not scrolled), then open a widget on its header."""
        self.flow("[data-fa=zoom][data-fv=fit]").click()
        self.flow(f".fwg[data-w={name}] .fwh").click()

    def widget(self, name: str, sel: str = "", **kw):
        """Something in a widget."""
        return self.flow(f".fwg[data-w={name}] {sel}".strip(), **kw)

    def unfold(self, name: str) -> None:
        """Open a widget (its header), pan to it, and wait for its body to load."""
        self.widget(name, ".fwh").click()
        expect(self.widget(name)).to_have_class(re.compile(r"\bopen\b"))
        expect(self.widget(name, ".fwb p.dim, .fwb textarea, .fwb input, .fwb select, .fwb .fwcl").first).to_be_visible(timeout=WAIT)

    def close_chats(self) -> None:
        """End the chats the runs started."""
        for r in self.page.evaluate("FL.ws.runs"):
            for s in r["steps"].values():
                if s["chat"]:
                    self.post("/chat/close", {"id": s["chat"]})

    def test_tab_canvas_and_widgets(self) -> None:
        expect(self.page.locator("#tabs a.tab[data-v='flow:ws']")).to_have_class("tab on")
        expect(self.flow(".fnode.ft-trigger .fti")).to_have_text("Button (manual)")
        expect(self.flow(".fnode.ft-agent .fti")).to_have_text("Developer")
        expect(self.flow(".fedges .eg")).to_have_count(1)
        expect(self.flow(".fwg")).to_have_count(len(WIDGETS))
        expect(self.flow(".fwg:not([hidden])")).to_have_count(len(WIDGETS))
        expect(self.flow("svg .fwl")).to_have_count(2)  # the prompt widgets reach the one agent
        z = self.flow(".fz").inner_text()
        self.flow(".fvp").dispatch_event("wheel", {"ctrlKey": True, "deltaY": -40, "clientX": 700, "clientY": 400})
        self.assertNotEqual(self.flow(".fz").inner_text(), z)
        # a widget opens on its header and loads; the main prompt is a text with a default badge
        self.open_widget("prompt")
        expect(self.flow(".fwg[data-w=prompt] textarea")).not_to_have_value("", timeout=WAIT)
        expect(self.flow(".fwg[data-w=prompt] .fwh .badge")).to_have_text("machine")
        expect(self.flow(".fwg[data-w=prompt] .fwa .badge")).to_have_text("default")
        self.open_widget("notes")
        self.flow(".fwg[data-w=notes] textarea").fill("The e2e team is small.")
        self.flow(".fwg[data-w=notes] [data-wa='notes.save']").click()
        expect(self.page.locator("#msg")).to_contain_text("Saved the notes", timeout=WAIT)
        self.assertEqual((DATA / "agent-notes.md").read_text().strip(), "The e2e team is small.")
        self.addCleanup((DATA / "agent-notes.md").unlink, missing_ok=True)
        for w in ("agents", "mcp", "repos", "storage"):
            self.open_widget(w)
        expect(self.flow(".fwg[data-w=storage] input.fwc")).to_be_visible(timeout=WAIT)
        expect(self.flow(".fwg[data-w=repos] .fwbar")).to_have_count(4)
        expect(self.flow(".fwg[data-w=agents] input[type=radio]:checked")).to_have_count(1)
        expect(self.flow(".fwg[data-w=mcp]")).to_contain_text("dashboard")
        doc = self.saved()
        self.assertEqual({k for k, v in doc["widgets"].items() if v["open"]}, {"prompt", "notes", "agents", "mcp", "repos", "storage"})
        self.assertEqual(set(doc["widgets"]), set(WIDGETS))
        self.page.reload()  # the tab and the open widgets come back
        expect(self.flow(".fwg.open")).to_have_count(6)

    def test_edit_link_run_gate(self) -> None:
        self.flow(".fpi", has_text="Developer").click()  # a second agent node
        expect(self.flow(".fnode")).to_have_count(3)
        expect(self.flow(".finsp")).to_be_visible()
        self.page.keyboard.press("Delete")
        expect(self.flow(".fnode")).to_have_count(2)
        self.flow(".fpi", has_text="Approval gate").click()
        expect(self.flow(".fnode.ft-gate")).to_have_count(1)
        x, y = self.center(".fnode.ft-gate .ftx")
        self.drag((x, y), (x, y + 130))  # out from under the other nodes
        self.flow(".fvp").click(position={"x": 5, "y": 5})
        expect(self.flow(".finsp")).to_be_hidden()
        self.drag(self.center(".fnode.ft-agent .fport.out"), self.center(".fnode.ft-gate"))
        expect(self.flow(".fedges .eg")).to_have_count(2)
        # a link back would make a circle: refused
        self.drag(self.center(".fnode.ft-gate .fport.out"), self.center(".fnode.ft-agent"))
        expect(self.flow(".fedges .eg")).to_have_count(2)
        doc = self.saved()
        f = doc["flows"][0]
        self.assertEqual(sorted(n["type"] for n in f["nodes"]), ["agent", "gate", "trigger"])
        self.assertEqual(len(f["edges"]), 2)
        self.addCleanup(self.close_chats)
        self.flow("[data-fa=run]").click()
        expect(self.flow(".fnode.ft-agent")).to_have_class("fnode ft-agent ok", timeout=WAIT)
        expect(self.flow(".fnode.ft-gate.waiting")).to_have_count(1, timeout=WAIT)
        expect(self.flow(".fnode.ft-gate [data-fv=allow]")).to_be_visible()
        expect(self.flow(".fnode.ft-gate [data-fv=deny]")).to_be_visible()
        expect(self.flow(".frr .badge").first).to_have_text("waiting")
        self.flow(".fnode.ft-gate [data-fv=allow]").click()
        expect(self.flow(".fnode.ft-gate.ok")).to_have_count(1, timeout=WAIT)
        expect(self.flow(".frr .badge").first).to_have_text("ok", timeout=WAIT)
        expect(self.flow(".frd")).to_contain_text("got: Say hello")  # the agent's last text, in the run's detail
        expect(self.flow("[data-fa=run]")).to_have_text("Run")
        # a second run, denied at the gate
        self.flow("[data-fa=run]").click()
        expect(self.flow(".fnode.ft-gate [data-fv=deny]")).to_be_visible(timeout=WAIT)
        self.flow(".fnode.ft-gate [data-fv=deny]").click()
        expect(self.flow(".frr .badge").first).to_have_text("stopped", timeout=WAIT)
        expect(self.flow(".fnode.ft-gate")).to_have_class("fnode ft-gate denied")
        self.assertEqual(len(self.page.evaluate("FL.ws.runs")), 2)
        self.flow(".frd [data-fa=chat]").first.click()  # the agent step's chat is a tab of its own
        self.page.wait_for_function("view.startsWith('chat:')", timeout=WAIT)

    def test_roles_and_flows(self) -> None:
        self.flow(".fpi", has_text="New role").click()
        expect(self.flow(".fih .fkind")).to_have_text("Role")
        self.flow("[data-b='role.name']").fill("Reviewer")
        expect(self.flow(".fpi", has_text="Reviewer")).to_be_visible()
        expect(self.flow(".fmodels select[data-b='role.model'] option")).not_to_have_count(0, timeout=WAIT)  # the model list of the agent
        expect(self.flow(".frtools input[data-rtool='dashboard']")).to_be_visible(timeout=WAIT)
        self.flow(".frtools input[data-rtool='']").uncheck()  # some servers only
        self.flow(".frtools input[data-rtool='dashboard']").uncheck()
        doc = self.saved()
        role = next(r for r in doc["roles"] if r["name"] == "Reviewer")
        self.assertEqual(role["tools"], [])
        # an agent node takes a role from a list
        self.flow(".fpi", has_text="Reviewer").first.click()
        expect(self.flow(".fnode.ft-agent .fti", has_text="Reviewer")).to_have_count(1)
        # flows: new, rename, switch on, delete
        self.flow("[data-fa=new]").click()
        expect(self.flow(".ftab")).to_have_count(2)
        expect(self.flow(".fnode")).to_have_count(1)
        self.flow(".ftab.on .nm").dblclick()
        self.page.keyboard.type("Nightly")
        self.page.keyboard.press("Enter")
        expect(self.flow(".ftab.on .nm")).to_have_text("Nightly")
        self.flow(".ftab.on .sw").click()
        doc = self.saved()
        self.assertEqual([(f["name"], f["on"]) for f in doc["flows"]], [("Flow 1", False), ("Nightly", True)])
        self.page.once("dialog", lambda d: d.accept())
        self.flow(".ftab.on [data-fa=delflow]").click()
        expect(self.flow(".ftab")).to_have_count(1)
        self.assertEqual(len(self.saved()["flows"]), 1)

    def test_widgets_menu_and_tidy(self) -> None:
        self.flow("[data-fa=wmenu]").click()
        expect(self.flow(".fwmenu input[data-fa=wshow]")).to_have_count(len(WIDGETS))
        expect(self.flow(".fwmenu input[data-fa=wshow]:checked")).to_have_count(len(WIDGETS))
        self.flow(".fwmenu input[data-fv=links]").uncheck()  # a hidden card is not drawn
        expect(self.widget("links")).to_be_hidden()
        expect(self.flow(".fwg:not([hidden])")).to_have_count(len(WIDGETS) - 1)
        self.widget("prompt", ".fwh").click()  # open, then hide: it must not be fetched after a reload
        expect(self.widget("prompt", "textarea")).not_to_have_value("", timeout=WAIT)
        self.flow("[data-fa=wmenu]").click()  # a click on the chart closed the menu
        self.flow(".fwmenu input[data-fv=prompt]").uncheck()
        expect(self.flow("svg .fwl")).to_have_count(1)  # the notes still reach the agent
        doc = self.saved()
        self.assertEqual({k for k, v in doc["widgets"].items() if v["hidden"]}, {"links", "prompt"})
        self.page.reload()
        expect(self.flow(".fwg:not([hidden])")).to_have_count(len(WIDGETS) - 2)
        self.assertIn("loading", self.widget("prompt", ".fwb").text_content())  # hidden and open: not fetched
        self.flow("[data-fa=wmenu]").click()
        expect(self.flow(".fwmenu input[data-fv=links]")).not_to_be_checked()
        self.flow(".fwmenu input[data-fv=prompt]").check()
        expect(self.widget("prompt", "textarea")).not_to_have_value("", timeout=WAIT)  # shown again: it loads
        self.flow("[data-fa=wall][data-fv=hide]").click()
        expect(self.flow(".fwg:not([hidden])")).to_have_count(0)
        self.flow("[data-fa=wall][data-fv=show]").click()
        expect(self.flow(".fwg:not([hidden])")).to_have_count(len(WIDGETS))
        # Tidy: the grid again, in two columns left of the nodes, after a card was dragged away
        w = self.page.evaluate("FL.ws.doc.widgets")
        self.assertEqual({v["x"] for v in w.values()} - {-860, -420}, set())
        self.page.evaluate("flPut(FL.ws, 'tasks', 500, 500); flPut(FL.ws, 'kb', 500, 500)")
        self.flow("[data-fa=tidy]").click()
        w = self.saved()["widgets"]
        self.assertEqual((w["prompt"]["x"], w["prompt"]["y"], w["notes"]["x"], w["notes"]["y"]), (-860, 0, -420, 0))
        self.assertEqual({v["x"] for v in w.values()}, {-860, -420})
        for col in (-860, -420):  # no card sits on another
            ys = sorted(v["y"] for v in w.values() if v["x"] == col)
            self.assertEqual(len(ys), len(set(ys)))
            self.assertTrue(all(b - a >= 42 for a, b in zip(ys, ys[1:])))
        # fit still works with every card shown
        self.flow("[data-fa=zoom][data-fv=fit]").click()
        box, vp = self.widget("links").bounding_box(), self.flow(".fvp").bounding_box()
        self.assertGreaterEqual(box["x"], vp["x"] - 1)
        self.assertLessEqual(box["y"] + box["height"], vp["y"] + vp["height"] + 1)

    def test_fold_pushes_the_column_under_it(self) -> None:
        y = lambda n: self.widget(n).evaluate("e => e.offsetTop")  # noqa: E731
        under, other = y("agents"), y("notes")  # prompt and agents share a column, notes sits in the other
        self.widget("prompt", ".fwh").click()
        expect(self.widget("prompt", "textarea")).not_to_have_value("", timeout=WAIT)
        self.assertGreater(y("agents"), under + 100)
        self.assertEqual(y("notes"), other)
        self.widget("prompt", ".fwh").click()
        expect(self.widget("prompt", ".fwb")).to_be_hidden()
        self.assertEqual(y("agents"), under)

    def test_prompts_picker(self) -> None:
        self.addCleanup(self.post, "/prompts", {"name": "task.md", "text": ""})
        self.unfold("prompt")
        expect(self.widget("prompt", "textarea")).not_to_have_value("", timeout=WAIT)
        self.assertEqual(self.widget("prompt", "option").all_inner_texts()[0], "AGENTS.md")
        expect(self.flow("svg .fwl")).to_have_count(2)
        self.widget("prompt", "select").select_option("task.md")
        expect(self.widget("prompt", ".fwb p.dim")).not_to_contain_text("every agent tab")
        expect(self.flow("svg .fwl")).to_have_count(1)  # the dashed line is for the main prompt only
        self.widget("prompt", "textarea").fill("Work on $path with care.")
        self.widget("prompt", "[data-wa='prompt.save']").click()
        expect(self.widget("prompt", ".fwa .badge")).to_have_text("custom", timeout=WAIT)
        expect(self.widget("prompt", "select")).to_have_value("task.md")
        self.assertEqual((DATA.parent / "prompts" / "task.md").read_text().strip(), "Work on $path with care.")
        self.assertNotEqual((DATA.parent / "prompts" / "AGENTS.md").read_text().strip(), "Work on $path with care.")
        self.widget("prompt", "[data-wa='prompt.reset']").click()
        expect(self.widget("prompt", ".fwa .badge")).to_have_text("default", timeout=WAIT)
        self.assertNotIn("with care", (DATA.parent / "prompts" / "task.md").read_text())
        self.widget("prompt", "select").select_option("AGENTS.md")
        expect(self.flow("svg .fwl")).to_have_count(2)

    def test_tasks_widget(self) -> None:
        self.addCleanup(lambda: [f.unlink() for d in ("open", "done") for f in (TASKS / d).glob("*chart-task*")])
        self.unfold("tasks")
        rows = self.widget("tasks", ".fwr:has(select[data-wa='tasks.move'])")
        expect(rows).to_have_count(0)
        self.widget("tasks", "input.fwc").fill("Chart task")
        self.widget("tasks", "select.fwcol").select_option("doing")
        self.widget("tasks", "[data-wa='tasks.new']").click()
        expect(rows).to_have_count(1, timeout=WAIT)
        expect(self.widget("tasks", ".fwtl")).to_contain_text("Chart task")
        expect(self.widget("tasks", ".badge", has_text="doing 1")).to_be_visible()
        self.assertEqual(self.page.evaluate("view"), "flow:ws")  # a new task does not take the page to the editor
        item = next(i for i in self.page.evaluate("getJSON('/api/items')") if i["title"] == "Chart task")
        self.assertEqual((item["state"], item["scope"]), ("doing", "ws"))
        self.widget("tasks", "select[data-wa='tasks.move']").select_option("done")
        expect(self.widget("tasks", ".badge", has_text="done 1")).to_be_visible(timeout=WAIT)
        expect(self.widget("tasks", ".badge", has_text="doing 0")).to_be_visible()
        self.assertEqual([f.name for f in (TASKS / "done").glob("*chart-task*")], [Path(item["path"]).name])
        self.assertFalse(list((TASKS / "open").glob("*chart-task*")))
        # a file changing on disk shows up by itself ('work' event)
        write(TASKS / "open" / "2026-12-01_chart-task-two.md", "---\nstatus: todo\n---\n# Second chart task\n\n- [ ] a\n")
        expect(self.widget("tasks", ".fwtl", has_text="Second chart task")).to_be_visible(timeout=WAIT)
        self.widget("tasks", ".fwtl", has_text="Second chart task").click()  # the title opens it on the Tasks board
        self.page.wait_for_function("view === 'tasks'", timeout=WAIT)
        expect(self.page.locator("#view details.card[open]", has_text="Second chart task")).to_be_visible(timeout=WAIT)

    def test_kb_widget(self) -> None:
        self.addCleanup(lambda: [f.unlink() for f in (DATA / "docs").glob("*chart-page*")])
        self.unfold("kb")
        self.widget("kb", "input.fwc").fill("Chart page")
        self.widget("kb", "input.fwc").press("Enter")
        expect(self.widget("kb", ".fwtl", has_text="Chart page")).to_be_visible(timeout=WAIT)
        self.assertEqual(self.page.evaluate("view"), "flow:ws")
        self.widget("kb", ".fwtl", has_text="Chart page").click()
        self.page.wait_for_function("view === 'pages'", timeout=WAIT)
        expect(self.page.locator("#view article .path")).to_have_text("ws/docs/chart-page.md", timeout=WAIT)

    def test_agent_chats_widget(self) -> None:
        self.addCleanup(lambda: [self.post("/chat/close", {"id": int(i)}) for i in self.page.evaluate("Object.keys(chats)")])
        self.unfold("chats")
        expect(self.widget("chats", ".fwcl")).to_contain_text("No chat is open")
        self.assertEqual(self.widget("chats", "select.fwag option").all_inner_texts()[0], "Claude")
        self.widget("chats", "[data-wa='chats.new']").click()
        row = self.widget("chats", ".fwcl .fwr")
        expect(row).to_have_count(1, timeout=WAIT)
        self.assertEqual(self.page.evaluate("view"), "flow:ws")
        expect(row.locator(".badge")).to_have_text("idle", timeout=WAIT)
        self.post("/chat/send", {"id": int(self.page.evaluate("Object.keys(chats)[0]")), "text": "Say hello"})
        expect(row.locator(".fwtt")).to_have_text("claude", ignore_case=True)  # its title: the agent's name
        row.locator("[data-wa='chats.open']").click()
        self.page.wait_for_function("view.startsWith('chat:')", timeout=WAIT)
        self.page.click("#tabs a.tab[data-v='flow:ws']")
        self.page.once("dialog", lambda d: d.accept())  # a chat with a conversation asks before it goes
        row.locator("[data-wa='chats.close']").click()
        expect(self.widget("chats", ".fwcl .fwr")).to_have_count(0, timeout=WAIT)
        expect(self.widget("chats", ".fwcl")).to_contain_text("No chat is open")
        self.assertEqual(self.page.evaluate("Object.keys(chats).length"), 0)

    def test_links_widget(self) -> None:
        self.addCleanup((DATA.parent / "links.json").unlink, missing_ok=True)
        self.unfold("links")
        inputs = self.widget("links", "input")
        inputs.nth(0).fill("Docs")
        inputs.nth(1).fill("nope")  # not an address: refused, nothing is added
        inputs.nth(2).fill("the docs")
        self.widget("links", "[data-wa='links.add']").click()
        expect(self.page.locator("#msg")).to_contain_text("Link not added", timeout=WAIT)
        self.assertFalse((DATA.parent / "links.json").exists())
        self.widget("links", "input").nth(1).fill("https://example.com/docs")
        self.widget("links", "[data-wa='links.add']").click()
        expect(self.widget("links", "a.fwtl")).to_have_text("Docs", timeout=WAIT)
        expect(self.widget("links", "a.fwtl")).to_have_attribute("href", "https://example.com/docs")
        self.assertEqual(json.loads((DATA.parent / "links.json").read_text())["items"][0]["url"], "https://example.com/docs")
        expect(self.widget("links", "input").nth(1)).to_have_value("")  # the form is empty again
        self.widget("links", "[data-wa='links.del']").click()
        expect(self.widget("links", "a.fwtl")).to_have_count(0, timeout=WAIT)
        self.assertEqual(json.loads((DATA.parent / "links.json").read_text())["items"], [])

    def test_settings_of_this_browser(self) -> None:
        for w in ("tabs", "term", "look"):
            self.unfold(w)
            expect(self.widget(w, ".fwh .badge")).to_have_text("machine")
        self.widget("look", "select").select_option("dark")  # the page changes at once; Settings → Appearance holds the same
        self.page.wait_for_function("document.documentElement.dataset.theme === 'dark'")
        self.widget("look", "select").select_option("")
        self.widget("tabs", "input[type=checkbox]").check()
        self.widget("term", "input[data-fv=size]").fill("15")
        self.widget("term", "input[data-fv=size]").press("Tab")
        self.widget("term", "select[data-fv=cursorStyle]").select_option("bar")
        self.assertEqual(self.page.evaluate("[SET.worktree, SET.term.size, SET.term.cursorStyle]"), [True, 15, "bar"])
        self.assertEqual(self.page.evaluate("JSON.parse(localStorage.liteSettings).term.size"), 15)
        self.widget("term", "[data-wa='term.reset']").click()
        expect(self.widget("term", "input[data-fv=size]")).to_have_value("13")
        self.assertEqual(self.page.evaluate("SET.term.cursorStyle"), "block")

    def test_project_widget(self) -> None:
        self.unfold("proj")
        expect(self.widget("proj", ".fwkv")).to_contain_text(str(DATA / "flow.json"))
        expect(self.widget("proj", ".fwkv")).to_contain_text(str(WS))
        self.page.once("dialog", lambda d: d.dismiss())  # Close asks first; no is no
        self.widget("proj", "[data-wa='proj.close']").click()
        self.assertTrue(next(p for p in self.page.evaluate("PROJECTS") if p["slug"] == "ws")["open"])

    # ---- logic and data: If, Switch, Set, expressions, the data pane ----

    def build(self, nodes: list[dict], edges: list[list]) -> None:
        """Keep a chart whose first flow has these nodes and edges (the way a saved one comes), and load it."""
        doc = self.page.evaluate("getJSON('/flow?project=ws').then(d => d.doc)")
        doc["flows"][0] |= {"nodes": nodes, "edges": edges}
        self.assertIn("doc", self.post("/flow/save", {"project": "ws", "doc": doc}))
        self.page.reload()
        expect(self.flow(".fnode")).to_have_count(len(nodes), timeout=WAIT)

    def run_flow(self) -> None:
        """Press Run and wait until the run has ended well."""
        self.flow("[data-fa=run]").click()
        expect(self.flow(".frr .badge").first).to_have_text("ok", timeout=WAIT)

    def node(self, id: str):
        """A node card of the chart."""
        return self.flow(f".fnode[data-id={id}]")

    def pick(self, id: str) -> None:
        """Select a node (its card may be under the inspector or a widget card, as the chart is not panned for each test)."""
        self.page.evaluate("id => flSelect(FL.ws, {t: 'node', id})", id)

    def data_tab(self, tab: str) -> None:
        """Open a tab of the picked node: cfg (settings), in or out."""
        self.flow(f"[data-fa=dtab][data-fv={tab}]").click()

    @staticmethod
    def n(id: str, type: str, x: int, y: int, **kw) -> dict:
        """A node of a chart."""
        return {"id": id, "type": type, "x": x, "y": y} | kw

    def notify(self, id: str, y: int, title: str = "") -> dict:
        """A node that shows a toast."""
        return self.n(id, "action", 700, y, kind="notify", title=title or id)

    def test_if_branches_ports_and_data_pane(self) -> None:
        rule = {"left": "{{ trigger.json.n }}", "op": "gt", "right": "3"}
        self.build([self.n("n1", "trigger", 80, 200, kind="manual", data='{"n": 5}'), self.n("i1", "if", 340, 200, rules=[rule], all=True),
                    self.notify("t1", 100, "big"), self.notify("f1", 320, "small")], [["n1", "i1", ""], ["i1", "t1", "", "true"]])
        self.assertEqual(self.page.evaluate("FL.ws.doc.flows[0].edges.map(e => e.length)"), [4, 4])  # an old edge of three has a port too
        expect(self.node("i1").locator(".fpl")).to_have_text(["true", "false"])
        self.assertEqual(self.node("i1").evaluate("e => e.offsetHeight"), 64)
        self.drag(self.center(".fnode[data-id=i1] .fport[data-port=false]"), self.center(".fnode[data-id=f1]"))  # out of the false port
        expect(self.flow(".fedges .eg")).to_have_count(3)
        self.assertEqual(self.saved()["flows"][0]["edges"], [["n1", "i1", "", ""], ["i1", "t1", "", "true"], ["i1", "f1", "", "false"]])
        self.run_flow()
        expect(self.node("t1")).to_have_class(re.compile(r"\bok\b"))
        expect(self.node("f1")).to_have_class(re.compile(r"\bskipped\b"))  # the branch not taken is dimmed, not red
        expect(self.node("f1").locator(".fsu")).to_have_text("not taken")
        self.assertLess(float(self.node("f1").evaluate("e => getComputedStyle(e).opacity")), 1)
        expect(self.flow(".fedges .eg.done")).to_have_count(2)
        expect(self.flow(".fedges .eg.off")).to_have_count(1)
        self.pick("i1")  # the data pane: input (the comparisons), output (the result)
        self.data_tab("out")
        expect(self.flow(".firun .fout")).to_contain_text('"result": true')
        self.data_tab("in")
        expect(self.flow(".firun .fout")).to_contain_text('"op": "gt"')
        self.pick("f1")
        expect(self.flow(".firun")).to_contain_text("Not taken")
        self.flow(".fdrawer .fstep.dimmed").first.scroll_into_view_if_needed()

    def test_switch_cases_and_else(self) -> None:
        cases = [{"op": "eq", "right": "a", "label": "A"}, {"op": "eq", "right": "b", "label": ""}]
        self.build([self.n("n1", "trigger", 80, 200, kind="manual", data='{"s": "b"}'), self.n("s1", "switch", 340, 200, value="{{ trigger.json.s }}", cases=cases),
                    self.notify("a", 60), self.notify("b", 200), self.notify("e", 340)],
                   [["n1", "s1", ""], ["s1", "a", "", "0"], ["s1", "b", "", "1"], ["s1", "e", "", "else"]])
        expect(self.node("s1").locator(".fpl")).to_have_text(["A", "b", "else"])  # a label, else the value, else
        self.assertEqual(self.node("s1").evaluate("e => e.offsetHeight"), 82)  # one port past two: 18 px more
        self.run_flow()
        expect(self.node("b")).to_have_class(re.compile(r"\bok\b"))
        expect(self.node("a")).to_have_class(re.compile(r"\bskipped\b"))
        expect(self.node("e")).to_have_class(re.compile(r"\bskipped\b"))
        self.pick("s1")
        self.data_tab("out")
        expect(self.flow(".firun .fout")).to_contain_text('"case": "1"')

    def test_set_output_and_expression_list_from_the_run(self) -> None:
        fields = [{"name": "title", "value": "Hello {{ trigger.json.n }}"}, {"name": "obj", "value": "{{ trigger.json }}"}, {"name": "bad", "value": "{{ foo(1) }}"}]
        self.build([self.n("n1", "trigger", 80, 200, kind="manual", data='{"n": 5}'), self.n("s1", "set", 340, 200, fields=fields, keep=False), self.notify("t1", 200)],
                   [["n1", "s1", ""], ["s1", "t1", ""]])
        expect(self.node("s1").locator(".fsu")).to_have_text("3 fields")
        self.run_flow()
        self.pick("s1")
        self.data_tab("out")
        expect(self.flow(".firun .fout")).to_contain_text('"title": "Hello 5"')
        expect(self.flow(".firun .fout")).to_contain_text('"obj": {')  # a lone {{ }} keeps the object
        expect(self.flow(".firun .fwarn")).to_contain_text("could not work out")
        self.data_tab("in")
        expect(self.flow(".firun .fout")).to_contain_text('"title": "Hello 5"')
        self.data_tab("cfg")
        expect(self.flow("[data-b='node.fields.0.name']")).to_be_visible()
        self.pick("t1")  # the list of data of the next node holds real values of the run
        self.flow(".fx .fxb").first.click()
        item = self.flow(".fxd button[data-fv='s1.json.title']")
        expect(item).to_contain_text("Hello 5")
        expect(self.flow(".fxd button[data-fv='prev.json.obj']")).to_be_visible()
        expect(self.flow(".fxd button[data-fv='trigger.json.n']")).to_be_visible()
        expect(self.flow(".fxd button[data-fv='lower(x)']")).to_be_visible()
        item.click()
        expect(self.flow("[data-b='node.title']")).to_have_value("t1{{ s1.json.title }}")
        self.assertEqual(next(n for n in self.saved()["flows"][0]["nodes"] if n["id"] == "t1")["title"], "t1{{ s1.json.title }}")

    def test_expression_helper_inserts_at_the_caret(self) -> None:
        self.flow(".fnode.ft-agent .fti").click()
        task = self.flow("[data-b='node.task']")
        task.fill("ab")
        task.evaluate("e => { e.focus(); e.setSelectionRange(1, 1); }")
        self.flow(".fx .fxb").first.click()
        expect(self.flow(".fxd h6", has_text="prev")).to_be_visible()  # before a run: what each kind of node gives
        self.flow(".fxd button[data-fv='prev.json']").click()
        expect(task).to_have_value("a{{ prev.json }}b")
        expect(self.flow(".fxd")).to_have_count(0)
        self.flow(".fxhint [data-fa=xhelp]").click()  # the helper functions, in words
        expect(self.flow(".fxhint .fxh")).to_contain_text("re_find(text, pattern, group)")
        self.assertEqual(next(n for n in self.saved()["flows"][0]["nodes"] if n["id"] == "n2")["task"], "a{{ prev.json }}b")
        self.flow("[data-b='node.output']").select_option("json")  # an agent hands on text or a JSON object
        self.assertEqual(next(n for n in self.saved()["flows"][0]["nodes"] if n["id"] == "n2")["output"], "json")

    def test_trigger_test_data_hint_and_run_refusal(self) -> None:
        self.flow(".fnode.ft-trigger .fti").click()
        data = self.flow("[data-b='node.data']")
        expect(self.flow(".fjv")).to_contain_text("Empty")
        data.fill('{"a": 1}')
        expect(self.flow(".fjv.ok")).to_contain_text("Valid JSON")
        data.fill('{"a": ')
        expect(self.flow(".fjv.err")).to_contain_text("Not valid JSON")
        self.saved()
        self.flow("[data-fa=run]").click()
        expect(self.page.locator("#msg")).to_contain_text("not valid JSON", timeout=WAIT)

    def test_editors_and_switch_case_delete_renumbers_edges(self) -> None:
        for name, ports in (("If", 2), ("Switch", 2), ("Set", 1)):  # the palette makes them; a click on a node shows its editor
            self.flow(".fpi", has_text=re.compile(f"^{name}$")).click()
            expect(self.flow(f".fnode.ft-{name.lower()} .fport.out")).to_have_count(ports)
        self.pick(self.page.evaluate("FL.ws.doc.flows[0].nodes.find(n => n.type === 'if').id"))
        self.flow("[data-fa=radd][data-fv=rules]").click()
        expect(self.flow(".frule")).to_have_count(2)
        self.flow("[data-fa=mode][data-fv=any]").click()
        self.flow("[data-b='node.rules.1.op']").select_option("empty")
        expect(self.flow("[data-b='node.rules.1.right']")).to_have_count(0)  # no right value for "is empty"
        self.flow("[data-b='node.rules.0.left']").fill("{{ prev.text }}")
        self.flow("[data-fa=rdel][data-fv='rules.1']").click()
        expect(self.flow(".frule")).to_have_count(1)
        rules = next(n for n in self.saved()["flows"][0]["nodes"] if n["type"] == "if")
        self.assertEqual((rules["all"], rules["rules"]), (False, [{"left": "{{ prev.text }}", "op": "eq", "right": ""}]))
        self.pick(self.page.evaluate("FL.ws.doc.flows[0].nodes.find(n => n.type === 'set').id"))
        self.flow("[data-b='node.fields.0.name']").fill("k")
        self.flow("[data-b='node.fields.0.value']").fill("v")
        self.flow("input[data-fa=keep]").check()
        set_ = next(n for n in self.saved()["flows"][0]["nodes"] if n["type"] == "set")
        self.assertEqual((set_["fields"], set_["keep"]), ([{"name": "k", "value": "v"}], True))
        # three cases and their edges: dropping the first drops its edge and moves the others up one port
        cases = [{"op": "eq", "right": c, "label": ""} for c in "abc"]
        self.build([self.n("n1", "trigger", 80, 200, kind="manual"), self.n("s1", "switch", 340, 200, value="x", cases=cases), self.notify("a", 40), self.notify("b", 160),
                    self.notify("c", 280), self.notify("e", 400)],
                   [["n1", "s1", ""], ["s1", "a", "", "0"], ["s1", "b", "", "1"], ["s1", "c", "", "2"], ["s1", "e", "", "else"]])
        self.pick("s1")
        self.flow("[data-fa=rdel][data-fv='cases.0']").click()
        expect(self.node("s1").locator(".fpl")).to_have_text(["b", "c", "else"])
        edges = self.saved()["flows"][0]["edges"]
        self.assertEqual([e[1:] for e in edges if e[0] == "s1"], [["b", "", "0"], ["c", "", "1"], ["e", "", "else"]])
        self.flow("[data-fa=radd][data-fv=cases]").click()  # a new case is a new port; else stays
        expect(self.node("s1").locator(".fpl")).to_have_text(["b", "c", "case 3", "else"])
        self.assertEqual(self.node("s1").evaluate("e => e.offsetHeight"), 100)

    def test_reset_puts_the_default_chart_back(self) -> None:
        self.flow(".fpi", has_text="Approval gate").click()
        expect(self.flow(".fnode")).to_have_count(3)
        self.flow(".ftab.on .nm").dblclick()
        self.page.keyboard.type("Nightly")
        self.page.keyboard.press("Enter")
        self.open_widget("notes")
        expect(self.flow(".fwg.open")).to_have_count(1)
        self.saved()
        self.page.once("dialog", lambda d: d.dismiss())  # no is no
        self.flow("[data-fa=reset]").click()
        expect(self.flow(".fnode")).to_have_count(3)
        expect(self.flow(".ftab .nm")).to_have_text("Nightly")
        messages = []
        self.page.once("dialog", lambda d: (messages.append(d.message), d.accept()))
        self.flow("[data-fa=reset]").click()
        expect(self.flow(".fnode")).to_have_count(2)
        self.assertIn("Runs and the project's other settings are kept", messages[0])
        expect(self.flow(".ftab .nm")).to_have_text("Flow 1")
        expect(self.flow(".fwg.open")).to_have_count(0)  # the widgets are folded and placed as on a first open
        expect(self.flow(".finsp")).to_be_hidden()
        doc = self.saved()
        self.assertEqual([(f["name"], len(f["nodes"]), len(f["edges"])) for f in doc["flows"]], [("Flow 1", 2, 1)])
        self.assertEqual({v["x"] for v in doc["widgets"].values()}, {-860, -420})
        self.assertFalse(any(v["open"] for v in doc["widgets"].values()))

    def test_first_view_shows_the_nodes_and_no_card_half_cut(self) -> None:
        self.page.reload()
        expect(self.flow(".fnode")).to_have_count(2)
        vp = self.flow(".fvp").bounding_box()
        inside = lambda b: b["x"] >= vp["x"] and b["x"] + b["width"] <= vp["x"] + vp["width"] and b["y"] >= vp["y"] and b["y"] + b["height"] <= vp["y"] + vp["height"]  # noqa: E731
        for n in self.flow(".fnode").all():
            self.assertTrue(inside(n.bounding_box()))
        nodes = [n.bounding_box() for n in self.flow(".fnode").all()]
        for w in self.flow(".fwg").all():  # a widget card is whole in the view or out of it, and never on a node
            b = w.bounding_box()
            self.assertTrue(inside(b) or b["x"] + b["width"] <= vp["x"] or b["x"] >= vp["x"] + vp["width"], b)
            for n in nodes:
                self.assertTrue(b["x"] + b["width"] <= n["x"] or n["x"] + n["width"] <= b["x"] or b["y"] + b["height"] <= n["y"] or n["y"] + n["height"] <= b["y"])
