import json
import re
import time
import uuid

from e2e import HOME, TMP, WS, PageTest, expect, tmux

# The xterm buffer as text; wrapped rows are joined (long agent command lines wrap).
SCREEN_JS = r"""const b = terms[id].term.buffer.active; let s = '';
  for (let i = 0; i < b.length; i++) { const l = b.getLine(i); s += (l.isWrapped || !i ? '' : '\n') + l.translateToString(true); }
  return s;"""
WAIT = 15_000  # ms: status comes from a 2 s tmux poll, and busy is held a moment after it ends


def server_starts() -> int:
    """How many times the server printed its address (one per start or self-reload)."""
    return (TMP / "server.log").read_text().count("http://127.0.0.1:")


class TermTest(PageTest):
    """Helpers to open tabs and read their xterm screens."""

    def setUp(self) -> None:
        super().setUp()
        expect(self.page.locator("[data-term-new=shell]")).to_be_visible()

    def tab(self, tid: str):
        """A terminal tab in the bar."""
        return self.page.locator(f"#tabs a.tab[data-v='term:{tid}']")

    def new_tab(self, act) -> str:
        """Run act(), wait for the terminal tab it makes and return its id; the tab is closed after the test."""
        before = set(self.page.evaluate("Object.keys(terms)"))
        act()
        self.page.wait_for_function(
            "n => Object.keys(terms).some(i => !n.includes(i))",
            arg=list(before),
            timeout=WAIT,
        )
        tid = next(
            i for i in self.page.evaluate("Object.keys(terms)") if i not in before
        )
        self.addCleanup(lambda: self.post("/term/close", {"id": int(tid)}))
        return tid

    def open_new(self, kind: str = "shell") -> str:
        """Open a shell or agent tab from the bar; wait until it is shown."""
        tid = self.new_tab(lambda: self.page.click(f"[data-term-new={kind}]"))
        self.page.wait_for_function("k => view === k", arg=f"term:{tid}")
        return tid

    def screen(self, tid: str) -> str:
        return self.page.evaluate(f"id => {{ {SCREEN_JS} }}", tid)

    def wait_screen(self, tid: str, text: str, timeout: int = WAIT) -> None:
        self.page.wait_for_function(
            f"([id, want]) => terms[id] && (() => {{ {SCREEN_JS} }})().includes(want)",
            arg=[tid, text],
            timeout=timeout,
        )

    def wait_state(self, tid: str, state: str, timeout: int = WAIT) -> None:
        """Wait until the tab says it is in this state (idle, working, asks you, ...)."""
        self.page.wait_for_function(
            "([id, s]) => terms[id]?.state() === s", arg=[tid, state], timeout=timeout
        )

    def type_line(self, tid: str, text: str) -> None:
        self.page.evaluate("id => terms[id].term.focus()", tid)
        self.page.keyboard.type(text)
        self.page.keyboard.press("Enter")

    def session(self, tid: str) -> str:
        return f"tab-{tid}"

    def menu(self, tid: str, item: str) -> None:
        """Pick an item of a tab's right-click menu."""
        self.tab(tid).click(button="right")
        self.page.locator("#menu button", has_text=item).click()


class ShellTabTest(TermTest):
    """Shell tabs: open, type, rename, close, exit, resize, page reload."""

    def test_open_type_rename(self) -> None:
        """A shell runs in tmux; Rename sets the tab name in tmux too."""
        tid = self.open_new()
        self.assertEqual(tmux("has-session", "-t", self.session(tid)).returncode, 0)
        self.type_line(tid, "echo e2e-$((6*7))")
        self.wait_screen(tid, "e2e-42")
        name = f"named-{uuid.uuid4().hex[:6]}"
        self.page.once("dialog", lambda d: d.accept(name))
        self.menu(tid, "Rename…")
        expect(self.tab(tid)).to_contain_text(name)
        self.assertEqual(
            tmux("show-options", "-v", "-t", self.session(tid), "@name").stdout.strip(),
            name,
        )

    def test_close_asks(self) -> None:
        """The bar's close button asks first; No keeps the tab, Yes ends it."""
        tid = self.open_new()
        self.page.once("dialog", lambda d: d.dismiss())
        self.tab(tid).locator(".tclose").click()
        self.page.wait_for_timeout(300)
        expect(self.tab(tid)).to_have_count(1)
        self.page.once("dialog", lambda d: d.accept())
        self.tab(tid).locator(".tclose").click()
        expect(self.tab(tid)).to_have_count(0)
        self.assertNotEqual(tmux("has-session", "-t", self.session(tid)).returncode, 0)

    def test_exit_marks_done(self) -> None:
        """A shell that exits shows done and closes without asking."""
        tid = self.open_new()
        self.type_line(tid, "exit")
        expect(self.tab(tid).locator(".tdot")).to_have_class(
            re.compile(r"\bdone\b"), timeout=WAIT
        )
        self.wait_screen(tid, "[exited with code")
        self.tab(tid).locator(".tclose").click()
        expect(self.tab(tid)).to_have_count(0)

    def test_resize_follows_window(self) -> None:
        """The tmux window takes the size of the terminal in the page."""
        tid = self.open_new()
        size = lambda: tmux(
            "display-message",
            "-p",
            "-t",
            self.session(tid),
            "#{window_width}x#{window_height}",
        ).stdout.strip()
        want = lambda: self.page.evaluate(
            "id => terms[id].term.cols + 'x' + terms[id].term.rows", tid
        )

        def settle() -> None:
            end = time.time() + 10
            while size() != want() and time.time() < end:
                time.sleep(0.1)  # tmux gets the size from the attach client's PTY
            self.assertEqual(size(), want())

        self.page.wait_for_function("id => terms[id].term.cols > 0", arg=tid)
        settle()
        first = size()
        self.page.set_viewport_size({"width": 900, "height": 600})
        self.page.wait_for_function(
            "([id, f]) => terms[id].term.cols + 'x' + terms[id].term.rows !== f", arg=[tid, first]
        )  # the page fits first; until then both still match the old size
        settle()
        self.assertNotEqual(size(), first)

    def test_tab_survives_page_reload(self) -> None:
        """After a page reload the tab comes back with its screen."""
        tid = self.open_new()
        self.type_line(tid, "echo before-$((40+2))")
        self.wait_screen(tid, "before-42")
        self.page.reload()
        expect(self.tab(tid)).to_have_count(1)
        self.tab(tid).click()
        self.wait_screen(tid, "before-42")  # tmux repaints the screen on redraw
        self.type_line(tid, "echo after-$((40+3))")
        self.wait_screen(tid, "after-43")


class AgentTabTest(TermTest):
    """Agent tabs: command line, status from the screen, a notice when it asks while you look elsewhere."""

    def test_args(self) -> None:
        """The agent gets the system prompt file (the main prompt, then the project's notes), and no name: Claude Code then titles the session."""
        rules = HOME / ".local" / "state" / "dashboard" / "agent-prompts" / "ws.md"
        self.post("/project/notes", {"slug": "ws", "text": "Our notes."})
        self.addCleanup(lambda: self.post("/project/notes", {"slug": "ws", "text": ""}))
        tid = self.open_new("agent")
        self.wait_screen(tid, "fake-agent")
        line = next(l for l in self.screen(tid).splitlines() if "fake-agent" in l)
        self.assertIn(f"--append-system-prompt-file {rules}", line)
        self.assertNotIn(" -n ", line)
        text = rules.read_text()
        self.assertTrue(text.startswith("# ws project"))
        self.assertTrue(text.endswith("## Notes for this project\n\nOur notes.\n"))
        self.assertEqual(sorted(p.name for p in WS.iterdir()), ["README.md"])  # nothing in the project

    def test_status(self) -> None:
        """idle, working, asks you, idle again: in the tab's dot and right-click menu."""
        tid = self.open_new("agent")
        dot = self.tab(tid).locator(".tdot")
        self.wait_screen(tid, "fake-agent")
        self.wait_state(tid, "idle")
        self.type_line(tid, "busy")
        self.wait_state(tid, "working")
        expect(dot).to_have_class(re.compile(r"\bbusy\b"))
        self.tab(tid).click(button="right")
        expect(self.page.locator("#menu .tinfo")).to_contain_text("Claude · working")
        self.page.evaluate("menu.hidden = true")
        self.wait_state(tid, "idle")
        self.type_line(tid, "ask")
        self.wait_state(tid, "asks you")
        expect(dot).to_have_class(re.compile(r"\bask\b"))
        expect(self.tab(tid)).to_have_class(re.compile(r"\bneeds\b"))
        self.type_line(tid, "fine")
        self.wait_state(tid, "idle")

    def test_ask_while_away_notifies(self) -> None:
        """An agent that asks while another view shows: a notice that opens its tab."""
        tid = self.open_new("agent")
        self.wait_screen(tid, "fake-agent")
        self.page.evaluate("id => terms[id].term.focus()", tid)
        self.page.keyboard.type("ask")
        self.page.click("#bar a[data-v=tasks]")  # look elsewhere, then the agent asks
        self.page.evaluate(
            "id => post('/term/input', {id: +id, data: '\\r', cid: CID})", tid
        )
        msg = self.page.locator(f"#msg[data-tab='term:{tid}']")
        expect(msg).to_contain_text("asks you", timeout=WAIT)
        msg.click()
        self.page.wait_for_function("k => view === k", arg=f"term:{tid}")
        expect(msg).to_be_hidden()


class AgentPickerTest(TermTest):
    """Settings picks the agent; it is saved in state.json, starts the next tab and other pages follow."""

    def setUp(self) -> None:
        super().setUp()
        self.addCleanup(lambda: self.post("/agent/use", {"agent": "claude"}))

    def test_pick_pi(self) -> None:
        """The pi card makes pi the agent of the project's agent button and of new tabs."""
        other = self.ctx.new_page()
        other.goto(self.srv.url + "/")
        agent = self.page.locator("[data-term-new=agent]")
        expect(agent).to_have_attribute("title", "new Claude tab in this project")
        self.page.click("#bar a[data-v=settings]")
        self.page.click(".aiag[data-aiag=pi]")
        expect(self.page.locator(".aiag.on")).to_have_attribute(
            "data-aiag", "pi", timeout=WAIT
        )
        expect(agent).to_have_attribute("title", "new pi tab in this project")
        expect(other.locator("[data-term-new=agent]")).to_have_attribute("title", "new pi tab in this project")
        state = json.loads((HOME / ".local" / "state" / "dashboard" / "state.json").read_text())
        self.assertEqual(state["agent"], "pi")
        self.page.reload()
        expect(agent).to_have_attribute("title", "new pi tab in this project")
        tid = self.open_new("agent")
        self.wait_screen(tid, "fake-agent")
        line = next(l for l in self.screen(tid).splitlines() if "fake-agent" in l)
        self.assertIn("--append-system-prompt", line)
        self.assertIn("-n pi", line)
        self.assertEqual(self.page.evaluate("id => terms[id].agent", tid), "pi")


class ReloadTest(TermTest):
    """Restart in Settings restarts the server; tmux keeps the tabs and the page reconnects."""

    def test_tabs_survive_restart(self) -> None:
        tid = self.open_new()
        self.type_line(tid, "echo pre-$((50+5))")
        self.wait_screen(tid, "pre-55")
        starts = server_starts()
        self.page.click("#bar a[data-v=settings]")
        self.page.click("[data-setpane=about]")
        self.page.locator("button[data-post='/reload']").click()
        expect(self.page.locator("#msg")).to_contain_text("Restarting dashboard…")
        deadline = time.time() + 30
        while server_starts() == starts and time.time() < deadline:
            time.sleep(0.2)  # the new process prints its address once it serves
        self.assertGreater(server_starts(), starts)
        self.assertEqual(tmux("has-session", "-t", self.session(tid)).returncode, 0)
        self.tab(tid).click()
        self.wait_screen(
            tid, "pre-55", timeout=30_000
        )  # reattached by adopt(), repainted on redraw
        self.type_line(tid, "echo post-$((50+6))")
        self.wait_screen(tid, "post-56", timeout=WAIT)
        expect(self.tab(tid)).to_have_count(1)
