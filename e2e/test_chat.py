import re

from e2e import HOME, SRC, PageTest, expect

WAIT = 15_000  # ms


def open_run(page, n: int = 0) -> None:
    """Open the n-th run of calls of the chat shown (a reply's calls are one quiet line, shut): its calls are rows under it."""
    head = page.locator(".chat:not([hidden]) .crun .rhead").nth(n)
    if "open" not in (head.get_attribute("class") or "").split():
        head.click()


class ChatTest(PageTest):
    """Chat tabs in a real browser: messages, markdown, permission questions, stop, queue, and a restart."""

    def setUp(self) -> None:
        super().setUp()
        expect(self.page.locator("[data-chat-new]")).to_be_visible()

    def new_chat(self) -> str:
        """Open a chat from the project's agent button; return its tab key. It is closed after the test."""
        self.page.click("[data-chat-new]")
        self.page.wait_for_function("view.startsWith('chat:')", timeout=WAIT)
        key = self.page.evaluate("view")
        self.addCleanup(lambda: self.post("/chat/close", {"id": int(key.split(":")[1])}))
        return key

    def say(self, text: str) -> None:
        box = self.page.locator(".chat:not([hidden]) textarea")
        box.fill(text)
        box.press("Enter")

    def chat(self, sel: str = ""):
        return self.page.locator(f".chat:not([hidden]) {sel}".strip())

    def test_tab_and_first_answer(self) -> None:
        key = self.new_chat()
        expect(self.page.locator(f"#tabs a.tab[data-v='{key}']")).to_be_visible()
        expect(self.chat("textarea")).to_be_focused()
        self.say("hello **there**")
        expect(self.chat(".ci.user .bub")).to_have_text("hello **there**")
        expect(self.chat(".ci.text b")).to_have_text("there", timeout=WAIT)  # markdown: the answer is "got: hello **there**"
        expect(self.chat(".cst")).to_have_text("idle", timeout=WAIT)
        expect(self.chat("[data-chat-stop]")).to_be_hidden()

    def test_markdown(self) -> None:
        self.new_chat()
        self.say("x\n\n# Title\n\n- one\n- two\n\n`code` and [a link](https://example.com) <script>x</script>")
        expect(self.chat(".ci.text")).to_contain_text("two", timeout=WAIT)
        html = self.page.evaluate("document.querySelector('.chat:not([hidden]) .ci.text').innerHTML")
        self.assertIn("<h1>Title</h1>", html)
        self.assertIn("<li>one</li>", html)
        self.assertIn("<code>code</code>", html)
        self.assertIn('<a href="https://example.com"', html)
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;x&lt;/script&gt;", html)  # shown as text

    def test_permission_allow(self) -> None:
        key = self.new_chat()
        self.say("tool")
        expect(self.chat(".perm")).to_contain_text("Allow Write?", timeout=WAIT)
        expect(self.page.locator(f"#tabs a.tab[data-v='{key}'] .tdot.ask")).to_be_visible()
        expect(self.chat(".cst")).to_have_text("asks you")
        self.chat("[data-chat-allow]").click()
        expect(self.chat(".ci.text")).to_have_text("written", timeout=WAIT)
        expect(self.chat(".crun .rhead")).to_have_text("Modified a.txt")  # a reply's calls are one line of what they did
        expect(self.chat(".ci.tool")).to_have_count(0)  # shut
        open_run(self.page)
        expect(self.chat(".ci.tool .ts.ok")).to_be_visible()
        expect(self.chat(".perm")).to_have_count(0)

    def test_permission_deny(self) -> None:
        self.new_chat()
        self.say("tool")
        self.chat("[data-chat-deny]").click()
        expect(self.chat(".ci.text")).to_have_text("not written", timeout=WAIT)
        expect(self.chat(".crun .rhead")).to_contain_text("1 not allowed")
        open_run(self.page)
        expect(self.chat(".ci.tool .ts.denied")).to_be_visible()

    def test_stop(self) -> None:
        self.new_chat()
        self.say("sleep")
        expect(self.chat(".crun .rhead .spin")).to_be_visible(timeout=WAIT)
        expect(self.chat(".crun .rhead")).to_contain_text("Running sleep 60")  # the call going, in the present
        expect(self.chat(".cst")).to_have_text("working")
        self.chat("[data-chat-stop]").click()
        expect(self.chat(".crun .rhead")).to_have_text("Ran sleep 60", timeout=WAIT)
        open_run(self.page)
        expect(self.chat(".ci.tool .ts.stopped")).to_be_visible()
        expect(self.chat(".cst")).to_have_text("idle", timeout=WAIT)
        expect(self.chat(".ci.note")).to_have_count(0)  # stopping is not an error
        self.say("hi")
        expect(self.chat(".ci.text")).to_have_text("got: hi", timeout=WAIT)

    def test_messages_wait_their_turn(self) -> None:
        self.new_chat()
        self.say("slow one")
        expect(self.chat(".cst")).to_have_text("working", timeout=WAIT)
        self.say("two")
        expect(self.chat(".cq .qm")).to_contain_text("two")
        expect(self.chat(".ci.user")).to_have_count(1)  # not in the chat before it is sent
        expect(self.chat(".ci.text").last).to_have_text("got: two", timeout=WAIT)
        expect(self.chat(".cq .qm")).to_have_count(0)
        expect(self.chat(".ci.user")).to_have_count(2)

    def test_a_waiting_message_can_be_taken_back(self) -> None:
        self.new_chat()
        self.say("slow one")
        expect(self.chat(".cst")).to_have_text("working", timeout=WAIT)
        self.say("two")
        self.chat("[data-chat-unq]").click()
        expect(self.chat(".cq .qm")).to_have_count(0)
        expect(self.chat(".cst")).to_have_text("idle", timeout=WAIT)
        expect(self.chat(".ci.user")).to_have_count(1)

    def test_reload_keeps_the_chat(self) -> None:
        key = self.new_chat()
        self.say("hi")
        expect(self.chat(".ci.text")).to_have_text("got: hi", timeout=WAIT)
        self.page.reload()
        expect(self.page.locator(f"#tabs a.tab[data-v='{key}']")).to_be_visible(timeout=WAIT)
        self.page.click(f"#tabs a.tab[data-v='{key}']")
        expect(self.chat(".ci.user .bub")).to_have_text("hi")
        expect(self.chat(".ci.text")).to_have_text("got: hi")

    def test_server_restart_keeps_the_chat_and_the_next_message_continues_it(self) -> None:
        key = self.new_chat()
        self.say("hi")
        expect(self.chat(".ci.text")).to_have_text("got: hi", timeout=WAIT)
        n = int(key.split(":")[1])
        self.assertTrue(self.page.evaluate(f"chats[{n}].m.alive"))
        self.post("/reload")  # the agent's process ends, the chat is kept; the page reconnects and gets it again
        self.page.wait_for_function(f"chats[{n}] && chats[{n}].m.alive === false", timeout=WAIT)
        expect(self.chat(".ci.text")).to_have_text("got: hi")
        self.say("more")
        expect(self.chat(".ci.text").last).to_have_text("got: more", timeout=WAIT)
        self.assertTrue((HOME / ".local" / "state" / "dashboard" / "chats" / "ws" / f"{n}.json").is_file())

    def test_side_panel_with_tasks_and_pages(self) -> None:
        key = self.new_chat()
        n = key.split(":")[1]
        task = self.post("/item/new", {"title": "Chat side task", "scope": "ws", "state": "doing"})["open"]
        self.addCleanup(lambda: (HOME / "Notes" / "dashboard" / "ws" / task.split("/", 1)[1]).unlink(missing_ok=True))
        page = self.post("/kb/new", {"scope": "ws", "title": "Chat side page"})["open"]
        self.addCleanup(lambda: (HOME / "Notes" / "dashboard" / "ws" / page.split("/", 1)[1]).unlink(missing_ok=True))
        expect(self.chat("[data-side=tasks]")).to_be_visible(timeout=WAIT)  # the switches at the right edge, like a terminal tab
        self.chat("[data-side=tasks]").click()
        expect(self.chat(".side")).to_contain_text("Chat side task", timeout=WAIT)
        expect(self.chat(".side h3")).to_contain_text("tasks")
        self.chat("[data-side=notes]").click()  # the pages of the project
        expect(self.chat(".side")).to_contain_text("Chat side page", timeout=WAIT)
        self.page.reload()
        self.page.click(f"#tabs a.tab[data-v='{key}']")
        expect(self.chat(".side")).to_contain_text("Chat side page", timeout=WAIT)  # kept in state.json: "c<id>"
        self.assertEqual(self.page.evaluate("side.open")[f"c{n}"], "notes")
        self.chat("[data-side=notes]").click()
        expect(self.chat(".side")).to_have_count(0)
        self.assertNotIn(f"c{n}", self.page.evaluate("getJSON('/api/side')")["open"])
        expect(self.chat("textarea")).to_be_visible()  # the chat keeps its room

    def test_rename_and_close(self) -> None:
        key = self.new_chat()
        n = int(key.split(":")[1])
        self.post("/chat/rename", {"id": n, "name": "my chat"})
        expect(self.page.locator(f"#tabs a.tab[data-v='{key}'] .tname")).to_have_text("my chat")
        self.post("/chat/close", {"id": n})
        expect(self.page.locator(f"#tabs a.tab[data-v='{key}']")).to_have_count(0)
        self.assertFalse((HOME / ".local" / "state" / "dashboard" / "chats" / "ws" / f"{n}.json").exists())

    def test_mode(self) -> None:
        self.new_chat()
        self.chat("[data-chat-mode]").select_option("plan")
        self.say("hi")
        expect(self.chat(".ci.text")).to_have_text("got: hi", timeout=WAIT)
        self.assertEqual(self.chat("[data-chat-mode]").input_value(), "plan")  # what the agent reports after the answer

    def texts(self, sel: str) -> list[str]:
        return [t.strip() for t in self.chat(f"{sel} option").all_inner_texts()]

    def test_model_and_effort(self) -> None:
        key = self.new_chat()
        n = int(key.split(":")[1])
        expect(self.chat("[data-chat-model]")).to_be_visible(timeout=WAIT)  # the agent's list: asked when the tab is shown
        self.assertEqual(self.texts("[data-chat-model]"), ["Default (recommended)", "Fake Opus", "Fake Haiku"])
        self.assertEqual(self.chat("[data-chat-model]").input_value(), "default")  # nothing picked: the agent's own
        self.assertEqual(self.texts("[data-chat-effort]"), ["default effort", "low", "medium", "high"])
        self.chat("[data-chat-model]").select_option("opus")
        expect(self.chat("[data-chat-effort] option")).to_have_count(6)  # its own efforts, and a way back to the agent's own
        self.assertEqual(self.texts("[data-chat-effort]")[1:], ["low", "medium", "high", "xhigh", "max"])
        self.chat("[data-chat-effort]").select_option("max")
        self.page.wait_for_function(f"chats[{n}].m.pick.model === 'opus' && chats[{n}].m.pick.effort === 'max'", timeout=WAIT)
        self.say("hi")
        expect(self.chat(".ci.text")).to_have_text("got: hi", timeout=WAIT)
        self.assertIn("running opus", self.chat("[data-chat-model]").get_attribute("title"))  # the agent says it runs on it
        self.assertEqual(self.chat("[data-chat-effort]").input_value(), "max")
        self.chat("[data-chat-model]").select_option("haiku")  # takes no effort: no menu, the pick is cleared
        expect(self.chat("[data-chat-effort]")).to_have_count(0)
        self.page.wait_for_function(f"chats[{n}].m.pick.model === 'haiku' && chats[{n}].m.pick.effort === ''", timeout=WAIT)
        self.chat("[data-chat-model]").select_option("opus")  # back: the effort is not kept (haiku had none)
        self.assertEqual(self.chat("[data-chat-effort]").input_value(), "")

    def test_a_new_model_keeps_the_effort_it_takes(self) -> None:
        key = self.new_chat()
        n = int(key.split(":")[1])
        expect(self.chat("[data-chat-model]")).to_be_visible(timeout=WAIT)
        self.chat("[data-chat-model]").select_option("opus")
        self.chat("[data-chat-effort]").select_option("high")
        self.page.wait_for_function(f"chats[{n}].m.pick.effort === 'high'", timeout=WAIT)
        self.chat("[data-chat-model]").select_option("default")  # takes up to high
        self.page.wait_for_function(f"chats[{n}].m.pick.model === 'default'", timeout=WAIT)
        self.assertEqual(self.chat("[data-chat-effort]").input_value(), "high")

    def test_the_pick_survives_a_reload(self) -> None:
        key = self.new_chat()
        n = int(key.split(":")[1])
        expect(self.chat("[data-chat-model]")).to_be_visible(timeout=WAIT)
        self.chat("[data-chat-model]").select_option("opus")
        self.chat("[data-chat-effort]").select_option("low")
        self.page.wait_for_function(f"chats[{n}].m.pick.effort === 'low'", timeout=WAIT)
        self.page.reload()
        self.page.click(f"#tabs a.tab[data-v='{key}']")
        expect(self.chat("[data-chat-model]")).to_have_value("opus", timeout=WAIT)
        expect(self.chat("[data-chat-effort]")).to_have_value("low")

    def test_a_pick_the_agent_does_not_offer_is_refused(self) -> None:
        key = self.new_chat()
        n = int(key.split(":")[1])
        r = self.post("/chat/model", {"id": n, "model": "gpt-9", "effort": ""})
        self.assertEqual(r["toast"]["kind"], "err")
        self.assertEqual(self.page.evaluate(f"chats[{n}].m.pick"), {"model": "", "effort": ""})

    def show(self, items: list[dict], queue: list[str] | None = None) -> int:
        """Put these items in the chat shown, as a reply that came would (no agent runs): returns its id."""
        n = int(self.page.evaluate("view").split(":")[1])
        self.page.evaluate("""([n, items, queue]) => { const t = chats[n]; let v = 9000; t.open.clear(); t.nodes = {}; t.items = {}; t.el.querySelector('.cin').innerHTML = '';
          for (const it of items) { it._v = ++v; t.items[it.id] = it; }
          if (queue) t.m.queue = queue; t.el.querySelector('.cempty')?.remove(); chatRender(t); chatFoot(t); }""", [n, items, queue])
        return n

    def test_calls_are_lines_that_say_what_they_did(self) -> None:
        self.new_chat()
        tool = lambda i, name, inp, st="ok", **kw: {"id": i, "k": "tool", "name": name, "input": inp, "status": st, **kw}  # noqa: E731
        self.show([tool("t1", "Edit", {"file_path": "/w/calc.py", "old_string": "a + b", "new_string": "a - b"}, result="File edited"), tool("t2", "Bash", {"command": "ls"}),
                   tool("t3", "Bash", {"command": "pytest -q"}, "err", result="1 failed"), {"id": "x1", "k": "text", "text": "done"},
                   tool("t4", "Read", {"file_path": "/w/a.py"}), tool("t5", "Read", {"file_path": "/w/b.py"}), tool("t6", "Grep", {"pattern": "todo"})])
        runs = self.chat(".crun .rhead")
        self.assertEqual([" ".join(t.split()) for t in runs.all_inner_texts()], ["Modified calc.py, ran 2 commands · 1 failed", "Read 2 files, searched for todo"])  # most telling first
        expect(self.chat(".ci.tool")).to_have_count(0)  # shut
        open_run(self.page)
        self.assertEqual(self.texts_of(".rbody .th .twords"), ["Modified calc.py", "Ran ls", "Ran pytest -q"])
        self.chat(".rbody .th").first.click()  # a row opens to what it did
        expect(self.chat(".tbox pre.diff")).to_contain_text("a - b")
        expect(self.chat(".tbox pre.out")).to_have_text("File edited")
        self.chat(".rbody .th").first.click()
        expect(self.chat(".tbox")).to_have_count(0)
        self.chat(".crun .rhead").first.click()  # and the line shuts it again
        expect(self.chat(".rbody")).to_have_count(0)

    def texts_of(self, sel: str) -> list[str]:
        return [t.strip() for t in self.chat(sel).all_inner_texts()]

    def test_the_plan_the_agent_keeps_is_a_box_of_steps(self) -> None:
        self.new_chat()
        todo = lambda i, steps: {"id": i, "k": "tool", "name": "TodoWrite", "status": "ok", "input": {"todos": [{"content": c, "status": s, "activeForm": c + "…"} for c, s in steps]}}  # noqa: E731
        self.show([todo("p1", [("Read", "completed")]), todo("p2", [("Read", "completed"), ("Fix it", "in_progress"), ("Test it", "pending")])])
        expect(self.chat(".plan")).to_have_count(1)  # the latest only; the older one is a line like any call
        self.assertEqual(self.texts_of(".plan .step"), ["Read", "Fix it…", "Test it"])
        expect(self.chat(".plan .step.completed")).to_have_count(1)
        self.assertEqual(self.texts_of(".crun .rhead"), ["Updated the plan"])

    def test_thinking_is_a_line_that_opens(self) -> None:
        self.new_chat()
        self.show([{"id": "k1", "k": "thinking", "text": "hmm, the test first", "live": False}, {"id": "k2", "k": "thinking", "text": "", "live": False}, {"id": "x", "k": "text", "text": "ok"}])
        expect(self.chat(".think .rhead")).to_have_text("Thinking")
        expect(self.chat(".tthink")).to_have_count(0)
        self.chat(".think .rhead").click()
        expect(self.chat(".tthink")).to_have_text("hmm, the test first")

    def test_a_question_is_a_box_with_numbered_answers(self) -> None:
        self.new_chat()
        self.show([{"id": "q", "k": "tool", "name": "AskUserQuestion", "input": {"questions": [{"header": "Store", "question": "Where?", "options": [{"label": "A file", "description": "simple"}, {"label": "A database"}]}]},
                    "perm": {"state": "pending", "req": "r1", "name": "Question", "sug": []}}])
        expect(self.chat(".perm.ask .qt")).to_have_text("Store: Where?")
        self.assertEqual(len(self.chat(".perm.ask [data-chat-pick]").all()), 2)
        self.assertEqual(self.chat(".perm.ask [data-chat-pick]").first.evaluate("e => getComputedStyle(e, '::before').content"), "counter(opt)")  # numbered
        self.chat("[data-chat-pick]").first.click()
        expect(self.chat("[data-chat-pick].on")).to_have_text("A filesimple")

    def test_a_permission_ask_is_centered_over_the_input_box(self) -> None:
        self.new_chat()
        self.say("tool")
        expect(self.chat(".perm")).to_contain_text("Allow Write?", timeout=WAIT)
        ask, col, box = self.chat(".cask .pbox").bounding_box(), self.chat(".tcol").bounding_box(), self.chat(".cbox").bounding_box()
        self.assertAlmostEqual(ask["x"] + ask["width"] / 2, col["x"] + col["width"] / 2, delta=2)  # centered
        self.assertLess(box["y"] - (ask["y"] + ask["height"]), 20)  # anchored over the box, not in the reply
        self.assertGreater(ask["y"], self.chat(".crun").bounding_box()["y"])
        self.assertGreaterEqual(self.chat(".pact button").first.bounding_box()["height"], 34)
        expect(self.chat(".crun .perm")).to_have_count(0)
        self.chat("[data-chat-allow]").click()
        expect(self.chat(".cask")).to_be_hidden()  # nothing waits: the slot is gone

    def test_notes_are_muted_lines(self) -> None:
        self.new_chat()
        self.show([{"id": "n1", "k": "note", "level": "err", "text": "It broke."}, {"id": "n2", "k": "note", "level": "warn", "text": "Careful."}])
        expect(self.chat(".ci.note.err")).to_have_text("It broke.")
        expect(self.chat(".ci.note.warn svg")).to_have_count(1)

    def test_one_round_button_sends_or_stops(self) -> None:
        self.new_chat()
        send, stop = self.chat(".csend"), self.chat("[data-chat-stop]")
        expect(send).to_be_visible()
        expect(stop).to_be_hidden()  # idle: Send
        self.say("sleep")
        expect(stop).to_be_visible(timeout=WAIT)  # working: Stop, and Send only once something is typed (it waits)
        expect(send).to_be_hidden()
        self.chat("textarea").fill("and then")
        expect(send).to_be_visible()
        self.chat("textarea").fill("")
        expect(send).to_be_hidden()
        stop.click()
        expect(stop).to_be_hidden(timeout=WAIT)
        expect(send).to_be_visible()

    def test_the_model_the_agent_asks_first_and_the_state_are_under_the_box(self) -> None:
        self.new_chat()
        expect(self.chat(".cform .cbox textarea")).to_be_visible()
        expect(self.chat(".cform .cfoot .cst")).to_contain_text("idle")
        expect(self.chat(".cfoot [data-chat-model]")).to_be_visible(timeout=WAIT)
        expect(self.chat(".cfoot [data-chat-mode]")).to_be_visible()
        expect(self.page.locator(".chat:not([hidden]) .chead")).to_have_count(0)  # no bar over the chat

    def test_context_beside_tasks_and_notes(self) -> None:
        self.new_chat()
        buttons = self.chat(".sbtns [data-side]")
        self.assertEqual([b.get_attribute("data-side") for b in buttons.all()], ["tasks", "notes", "context"])  # the third switch, on the right
        expect(self.chat("[data-side=context]")).to_have_attribute("title", "context: how full the agent's window is")
        self.say("hi")
        expect(self.chat(".ci.text")).to_have_text("got: hi", timeout=WAIT)
        expect(self.chat("[data-side=context]")).to_have_attribute("title", "context: 5.2% used (21k of 400k tokens)", timeout=WAIT)
        self.chat("[data-side=context]").click()
        expect(self.chat(".side h3")).to_contain_text("context")
        expect(self.chat(".side .cxhead b")).to_have_text("5.2%", timeout=WAIT)
        expect(self.chat(".side .cxhead")).to_contain_text("21k of 400k tokens")
        expect(self.chat(".side .cxl .cxr")).to_have_count(6, timeout=WAIT)  # the breakdown comes a moment after the total
        self.assertEqual([" ".join(t.split()) for t in self.chat(".side .cxl .cxn").all_inner_texts()],
                         ["System prompt", "Memory files", "Messages", "System tools (deferred) (loaded when used)", "Autocompact buffer", "Free space"])
        self.assertEqual([" ".join(t.split()) for t in self.chat(".side .cxf .cxn").all_inner_texts()], ["CLAUDE.md u/.claude", "CLAUDE.md w/proj"])  # the files read in
        expect(self.chat(".side .cxbar i").first).to_be_visible()
        self.say("more")  # the panel follows the chat
        expect(self.chat(".side .cxhead")).to_contain_text("22k of 400k", timeout=WAIT)
        self.page.reload()
        self.page.click(f"#tabs a.tab[data-v='{self.page.evaluate('Object.keys(TABS).find(k => k.startsWith(`chat:`))')}']")
        expect(self.chat(".side .cxhead")).to_contain_text("22k of 400k", timeout=WAIT)  # kept: it stays open
        self.chat("[data-side=context]").click()
        expect(self.chat(".side")).to_have_count(0)

    def test_the_new_line_marks_what_came_while_you_were_away(self) -> None:
        key = self.new_chat()
        self.say("first")
        expect(self.chat(".ci.text")).to_have_text("got: first", timeout=WAIT)
        expect(self.chat(".newline")).to_have_count(0)  # watched all along: nothing is new
        self.say("slow second")  # it answers in a second: leave before
        self.page.click("#bar a[data-v=settings]")
        self.page.wait_for_function("id => chats[id].m.st === 'idle' && Object.values(chats[id].items).length >= 4", arg=int(key.split(":")[1]), timeout=WAIT)
        self.page.click(f"#tabs a.tab[data-v='{key}']")
        expect(self.chat(".newline")).to_have_text("New")
        expect(self.chat(".cn:has(> .newline) + .cn .ci.text")).to_have_text("got: slow second")  # the line is over the answer that came, not over what was seen
        expect(self.chat(".newline")).to_have_count(1)
        self.page.click("#bar a[data-v=settings]")  # away again, nothing came: the line goes
        self.page.click(f"#tabs a.tab[data-v='{key}']")
        expect(self.chat(".newline")).to_have_count(0)

    def test_the_new_line_survives_a_reload(self) -> None:
        key = self.new_chat()
        self.say("first")
        expect(self.chat(".ci.text")).to_have_text("got: first", timeout=WAIT)
        self.page.click("#bar a[data-v=settings]")
        self.post("/chat/send", {"id": int(key.split(":")[1]), "text": "while away"})  # said while this page is elsewhere
        self.page.wait_for_function("id => Object.values(chats[id].items).length >= 4 && chats[id].m.st === 'idle'", arg=int(key.split(":")[1]), timeout=WAIT)
        self.page.reload()
        self.page.click(f"#tabs a.tab[data-v='{key}']")
        expect(self.chat(".cn:has(> .newline) + .cn .ci.text")).to_have_text("got: while away", timeout=WAIT)

    def test_a_code_block_has_copy(self) -> None:
        self.new_chat()
        self.say("```py\nx = 1\n```")
        expect(self.chat(".code-block pre.code")).to_contain_text("x = 1", timeout=WAIT)
        expect(self.chat(".code-block [data-chat-copy]")).to_have_count(1)


class OtherAgentsTest(PageTest):
    """The same chat tab for an ACP agent (the fake in place of `opencode`) and for Codex (the fake `codex`): what they say and do,
    and the permissions they ask for, come as the same items."""

    def start(self, agent: str, text: str) -> str:
        """Start a chat with the agent, its first message `text`; return its tab key (shown, and closed after the test)."""
        cid = self.page.evaluate("([a, t]) => post('/agent', {kind: 'root', project: 'ws', agent: a, extra: t}).then(r => (handle(r), r.chat))", [agent, text])
        self.addCleanup(lambda: self.post("/chat/close", {"id": cid}))
        self.page.wait_for_function("k => view === k", arg=f"chat:{cid}", timeout=WAIT)
        return f"chat:{cid}"

    def chat(self, sel: str = ""):
        return self.page.locator(f".chat:not([hidden]) {sel}".strip())

    def acp(self) -> None:
        self.fake("opencode", (SRC / "tests" / "fake_acp.py").read_text())
        self.page.reload()  # the agent list is read when the page loads

    def test_an_acp_agent_answers(self) -> None:
        self.acp()
        self.start("opencode-cli", "hi")
        expect(self.chat(".ci.text")).to_have_text("got: hi", timeout=WAIT)
        expect(self.chat(".cst")).to_have_text("idle", timeout=WAIT)
        expect(self.chat("[data-chat-model]")).to_have_value("fake/model")  # the model it reports, in the picker the agent's list fills
        expect(self.chat("[data-chat-mode]")).to_have_count(0)  # an agent without permission modes has no menu
        self.chat("textarea").fill("more")
        self.chat("textarea").press("Enter")
        expect(self.chat(".ci.text").last).to_have_text("got: more", timeout=WAIT)  # the session goes on in a new server

    def test_an_acp_agent_asks_permission(self) -> None:
        self.acp()
        self.start("opencode-cli", "tool")
        expect(self.chat(".perm")).to_contain_text("Allow Run command?", timeout=WAIT)
        expect(self.chat(".cst")).to_have_text("asks you")
        expect(self.chat("[data-chat-always]")).to_be_visible()  # the agent has an option for good
        self.chat("[data-chat-allow]").click()
        expect(self.chat(".ci.text").last).to_have_text("done", timeout=WAIT)
        open_run(self.page)
        expect(self.chat(".ci.tool .ts.ok")).to_be_visible()
        expect(self.chat(".ci.tool .tsum")).to_have_text("ls")

    def test_an_acp_agent_denied_and_stopped(self) -> None:
        self.acp()
        self.start("opencode-cli", "tool")
        self.chat("[data-chat-deny]").click()
        expect(self.chat(".ci.text").last).to_have_text("not run", timeout=WAIT)
        open_run(self.page)
        expect(self.chat(".ci.tool .ts.denied")).to_be_visible()
        self.chat("textarea").fill("sleep")
        self.chat("textarea").press("Enter")
        expect(self.chat(".crun .rhead .spin")).to_be_visible(timeout=WAIT)
        self.chat("[data-chat-stop]").click()
        expect(self.chat(".cst")).to_have_text("idle", timeout=WAIT)
        expect(self.chat(".ci.note")).to_have_count(0)

    def test_codex_answers_and_asks(self) -> None:
        self.start("codex", "tool")
        expect(self.chat(".perm")).to_contain_text("Allow Run command?", timeout=WAIT)
        expect(self.chat("[data-chat-always]")).to_have_count(0)  # Codex has no way to allow for good here
        self.chat("[data-chat-allow]").click()
        expect(self.chat(".ci.text").last).to_have_text("done", timeout=WAIT)
        open_run(self.page)
        expect(self.chat(".ci.tool .tsum")).to_have_text("ls")
        self.chat("textarea").fill("hi")
        self.chat("textarea").press("Enter")
        expect(self.chat(".ci.text").last).to_have_text("got: hi", timeout=WAIT)

    def test_each_agent_shows_in_the_menu_and_settings(self) -> None:
        self.acp()
        self.page.click("#bar a[data-v=settings]")
        for a in ("claude", "codex", "opencode-cli"):
            expect(self.page.locator(f".aiag[data-aiag={a}]")).to_be_visible()
        expect(self.page.locator(".aiag[data-aiag=opencode-cli]")).to_contain_text("ready")

    def test_an_acp_agent_model_and_effort(self) -> None:
        self.acp()
        self.start("opencode-cli", "hi")
        expect(self.chat(".ci.text")).to_have_text("got: hi", timeout=WAIT)
        expect(self.chat("[data-chat-model]")).to_have_value("fake/model", timeout=WAIT)
        self.assertEqual([t.strip() for t in self.chat("[data-chat-model] option").all_inner_texts()], ["fake model", "big model"])
        self.assertEqual([t.strip() for t in self.chat("[data-chat-effort] option").all_inner_texts()], ["low", "medium", "high"])  # the model it is on
        expect(self.chat("[data-chat-effort]")).to_have_value("medium")  # the agent's own
        self.chat("[data-chat-model]").select_option("fake/big")
        expect(self.chat("[data-chat-effort]")).to_have_count(0)  # the agent says them for the model a session is on: not known yet
        self.chat("textarea").fill("again")
        self.chat("textarea").press("Enter")
        expect(self.chat(".ci.text").last).to_have_text("got: again", timeout=WAIT)
        expect(self.chat("[data-chat-effort]")).to_be_visible(timeout=WAIT)  # learned from the turn
        self.assertEqual([t.strip() for t in self.chat("[data-chat-effort] option").all_inner_texts()], ["default effort", "low", "high"])
        self.chat("[data-chat-effort]").select_option("high")
        self.chat("textarea").fill("third")
        self.chat("textarea").press("Enter")
        expect(self.chat(".ci.text").last).to_have_text("got: third", timeout=WAIT)
        expect(self.chat("[data-chat-model]")).to_have_value("fake/big")
        expect(self.chat("[data-chat-effort]")).to_have_value("high")

    def test_codex_model_and_effort(self) -> None:
        self.start("codex", "hi")
        expect(self.chat(".ci.text")).to_have_text("got: hi", timeout=WAIT)
        expect(self.chat("[data-chat-model]")).to_have_value("fake-5", timeout=WAIT)  # its default, as Codex lists it
        self.assertEqual([t.strip() for t in self.chat("[data-chat-model] option").all_inner_texts()], ["Fake 5", "Fake Mini"])
        expect(self.chat("[data-chat-effort]")).to_have_value("medium")  # the model's own effort
        self.assertEqual([t.strip() for t in self.chat("[data-chat-effort] option").all_inner_texts()], ["low", "medium", "high"])
        self.chat("[data-chat-model]").select_option("fake-mini")
        expect(self.chat("[data-chat-effort] option")).to_have_count(1)
        expect(self.chat("[data-chat-effort]")).to_have_value("low")
        self.chat("textarea").fill("again")
        self.chat("textarea").press("Enter")
        expect(self.chat(".ci.text").last).to_have_text("got: again", timeout=WAIT)
        expect(self.chat("[data-chat-model]")).to_have_value("fake-mini")

    def test_codex_and_acp_agents_say_the_total(self) -> None:
        for agent, used in (("codex", "5k of 128k"), ("opencode-cli", "1.2k of 200k")):
            if agent == "opencode-cli":
                self.acp()
            self.start(agent, "hi")
            expect(self.chat(".ci.text")).to_have_text("got: hi", timeout=WAIT)
            expect(self.chat("[data-side=context]")).to_have_attribute("title", re.compile(r"context: .*% used"), timeout=WAIT)
            self.chat("[data-side=context]").click()
            expect(self.chat(".side .cxhead")).to_contain_text(used, timeout=WAIT)
            expect(self.chat(".side")).to_contain_text("says only how much of its window is used")
            expect(self.chat(".side .cxf")).to_have_count(0)  # no files to list
