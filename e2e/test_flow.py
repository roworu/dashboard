from e2e import DATA, PageTest, expect

WAIT = 20_000  # ms


class FlowTest(PageTest):
    """The Flow tab of a project: chart, widgets, editing, saving, a run with a gate, roles and flows."""

    def setUp(self) -> None:
        super().setUp()
        (DATA / "flow.json").unlink(missing_ok=True)  # the default chart: a button trigger and one agent
        self.page.hover("#tabs .proj[data-proj=ws] .ph")
        self.page.click("#tabs [data-flow-open]")
        expect(self.flow(".fnode")).to_have_count(2)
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
        expect(self.flow(".fwg")).to_have_count(6)
        expect(self.flow(".fwl")).to_have_count(2)  # the prompt widgets reach the one agent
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
        self.assertEqual({k: v["open"] for k, v in doc["widgets"].items()}, {"prompt": True, "notes": True, "agents": True, "mcp": True, "repos": True, "storage": True})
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
