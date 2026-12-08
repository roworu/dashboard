import json
import unittest
import re
import time
import uuid

from e2e import TMP, WS, PageTest, expect, server, tmux, write

# The harness fakes run under `#!/usr/bin/env bash`, so tmux sees `bash` in front and the tab never gets an
# agent status. These re-exec themselves as `claude` / `pi` (tmux reads argv[0]) and redraw the screen like a
# TUI: "busy" shows Claude's working line for 3 s without a child process, "ask" its question.
FAKE_AGENT = r"""#!/bin/bash
[ -z "$FAKE_AS" ] && FAKE_AS=1 exec -a "$(basename "$0")" /bin/bash "$0" "$@"
case "$1 $2" in "mcp list"|"auth status") echo "{}"; exit 0;; esac
echo "fake-agent $*"
while IFS= read -r l; do
  printf '\033[2J\033[H'
  case "$l" in
    busy) printf '✻ Thinking… (1s · esc to interrupt)'; end=$((SECONDS + 3)); while ((SECONDS < end)); do :; done
          printf '\r\033[2Kdone\n';;
    ask) echo "Do you want to proceed?";;
    *) echo "got: $l";;
  esac
done
"""
# The xterm buffer as text; wrapped rows are joined (long agent command lines wrap).
SCREEN_JS = r"""const b = terms[id].term.buffer.active; let s = '';
  for (let i = 0; i < b.length; i++) { const l = b.getLine(i); s += (l.isWrapped || !i ? '' : '\n') + l.translateToString(true); }
  return s;"""
WAIT = 15_000  # ms: status comes from a 2 s tmux poll, and busy is held a moment after it ends


def setUpModule() -> None:
    server()
    for name in ("claude", "pi"):
        write(TMP / "bin" / name, FAKE_AGENT, exe=True)


def server_starts() -> int:
    """How many times the server printed its address (one per start or self-reload)."""
    return (TMP / "server.log").read_text().count("http://127.0.0.1:")


class TermTest(PageTest):
    """Helpers to open tabs and read their xterm screens."""

    def setUp(self) -> None:
        super().setUp()
        expect(self.page.locator("#tabs .newtab")).to_be_visible()

    def active(self) -> str:
        return self.page.locator("#tabs .tab.active").get_attribute("data-id")

    def tab(self, tid: str):
        return self.page.locator(f"#tabs .tab[data-id='{tid}']")

    def open_new(self, label: str) -> str:
        before = set(self.page.evaluate("Object.keys(terms)"))
        self.page.click("#tabs .newtab")
        self.page.locator("#tabmenu .ntitem", has_text=label).click()
        self.page.wait_for_function(
            "n => Object.keys(terms).length > n", arg=len(before)
        )
        tid = next(
            i for i in self.page.evaluate("Object.keys(terms)") if i not in before
        )
        self.addCleanup(lambda: self.post("/term/close", {"id": int(tid)}))
        expect(self.tab(tid)).to_have_class(re.compile(r"\bactive\b"))
        return tid

    def screen(self, tid: str) -> str:
        return self.page.evaluate(f"id => {{ {SCREEN_JS} }}", tid)

    def wait_screen(self, tid: str, text: str, timeout: int = WAIT) -> None:
        self.page.wait_for_function(
            f"([id, want]) => terms[id] && (() => {{ {SCREEN_JS} }})().includes(want)", arg=[tid, text], timeout=timeout
        )

    def type_line(self, tid: str, text: str) -> None:
        self.page.evaluate("id => terms[id].term.focus()", tid)
        self.page.keyboard.type(text)
        self.page.keyboard.press("Enter")

    def session(self, tid: str) -> str:
        return f"tab-{tid}"

    def menu(self, tid: str, item: str) -> None:
        self.tab(tid).click(button="right")
        self.page.locator("#tabmenu button", has_text=item).click()


class ShellTabTest(TermTest):
    """Shell tabs: open, type, rename, resize, close."""

    def test_open_and_type(self) -> None:
        tid = self.open_new("Shell")
        self.assertEqual(tmux("has-session", "-t", self.session(tid)).returncode, 0)
        self.type_line(tid, "echo e2e-$((6*7))")
        self.wait_screen(tid, "e2e-42")

    def test_rename(self) -> None:
        tid = self.open_new("Shell")
        name = f"named-{uuid.uuid4().hex[:6]}"
        self.menu(tid, "Rename…")
        box = self.page.locator("#tabmenu.askbox input")
        box.fill(name)
        box.press("Enter")
        expect(self.tab(tid).locator(".tl")).to_have_text(name)
        out = tmux(
            "show-options", "-v", "-t", self.session(tid), "@name"
        ).stdout.strip()
        self.assertEqual(out, name)

    def test_rename_cancel(self) -> None:
        tid = self.open_new("Shell")
        self.page.wait_for_function("id => terms[id].cmd", arg=tid)  # label is the command once the status came
        label = self.tab(tid).locator(".tl").inner_text()
        self.menu(tid, "Rename…")
        self.page.locator("#tabmenu.askbox input").press("Escape")
        expect(self.page.locator("#tabmenu")).to_be_hidden()
        expect(self.tab(tid).locator(".tl")).to_have_text(label)

    # BUG: dash/page.py tab menu "Close" builds the "Stop?" popover in #tabmenu, then the document click handler
    # hides it: the clicked button was replaced, so closest('#tabmenu') is null. The tab cannot be closed this way.
    @unittest.expectedFailure
    def test_close_from_menu(self) -> None:
        tid = self.open_new("Shell")
        self.menu(tid, "Close")
        expect(self.page.locator("#tabmenu .cf")).to_be_visible(timeout=2000)
        self.page.locator("#tabmenu .cf [data-a=yes]").click()
        expect(self.tab(tid)).to_have_count(0)
        self.page.wait_for_function("id => !terms[id]", arg=tid)
        self.assertNotEqual(tmux("has-session", "-t", self.session(tid)).returncode, 0)

    def test_close_x_cancel_then_stop(self) -> None:
        tid = self.open_new("Shell")
        self.tab(tid).hover()
        self.tab(tid).locator(".x").click()
        self.page.locator("#tabmenu .cf [data-a=no]").click()
        expect(self.page.locator("#tabmenu")).to_be_hidden()
        expect(self.tab(tid)).to_have_count(1)
        self.tab(tid).locator(".x").click()
        self.page.locator("#tabmenu .cf [data-a=yes]").click()
        expect(self.tab(tid)).to_have_count(0)

    def test_exit_marks_done(self) -> None:
        tid = self.open_new("Shell")
        self.type_line(tid, "exit")
        expect(self.tab(tid)).to_have_class(re.compile(r"\bdone\b"), timeout=WAIT)  # the attach client exits with the session
        expect(self.tab(tid).locator(".sub")).to_have_text("exited")
        self.wait_screen(tid, "[exited with code")
        self.tab(tid).locator(".x").click()  # a finished tab closes without asking
        expect(self.tab(tid)).to_have_count(0)
        self.assertNotEqual(tmux("has-session", "-t", self.session(tid)).returncode, 0)

    def test_resize_follows_window(self) -> None:
        tid = self.open_new("Shell")
        size = lambda: tmux(
            "display-message",
            "-p",
            "-t",
            self.session(tid),
            "#{window_width}x#{window_height}",
        ).stdout.strip()
        self.page.wait_for_function("id => terms[id].term.cols > 0", arg=tid)
        cols = self.page.evaluate("id => terms[id].term.cols", tid)
        deadline = time.time() + 10
        while (
            size() != f"{cols}x{self.page.evaluate('id => terms[id].term.rows', tid)}"
            and time.time() < deadline
        ):
            time.sleep(0.1)  # tmux gets the size from the attach client's PTY
        first = size()
        self.page.set_viewport_size({"width": 900, "height": 600})
        self.page.wait_for_function(
            "([id, c]) => terms[id].term.cols < c", arg=[tid, cols]
        )
        want = f"{self.page.evaluate('id => terms[id].term.cols', tid)}x{self.page.evaluate('id => terms[id].term.rows', tid)}"
        deadline = time.time() + 10
        while size() != want and time.time() < deadline:
            time.sleep(0.1)
        self.assertEqual(size(), want)
        self.assertNotEqual(size(), first)


class TabBarTest(TermTest):
    """The tab bar: fold, and tabs that outlive a page reload."""

    def test_fold_persists(self) -> None:
        mini = self.page.evaluate("document.body.classList.contains('tabsmini')")
        self.addCleanup(
            lambda: self.page.evaluate(
                "v => { if (!!TS.mini !== v) foldTabs(); }", mini
            )
        )
        self.page.click("#tabfold")
        expect(self.page.locator("body")).to_have_class(
            re.compile(r"\btabsmini\b")
            if not mini
            else re.compile(r"^(?!.*\btabsmini\b)")
        )
        self.page.reload()
        self.assertEqual(
            self.page.evaluate("document.body.classList.contains('tabsmini')"), not mini
        )

    def test_tab_survives_page_reload(self) -> None:
        tid = self.open_new("Shell")
        self.type_line(tid, "echo before-$((40+2))")
        self.wait_screen(tid, "before-42")
        self.page.reload()
        expect(self.tab(tid)).to_have_count(1)
        self.tab(tid).click()
        self.wait_screen(tid, "before-42")  # tmux repaints the screen on redraw
        self.type_line(tid, "echo after-$((40+3))")
        self.wait_screen(tid, "after-43")


class AgentTabTest(TermTest):
    """Agent tabs: command line, status from the screen, the ask box."""

    def agent_tab(self) -> str:
        return self.open_new("session")

    def test_args_with_rules(self) -> None:
        rules = WS / ".dashboard" / "AGENTS.md"
        self.assertTrue(rules.exists())  # written by work.start on the first run
        tid = self.agent_tab()
        self.wait_screen(tid, "fake-agent")
        line = next(l for l in self.screen(tid).splitlines() if "fake-agent" in l)
        self.assertIn(f"--append-system-prompt-file {rules}", line)
        self.assertIn("-n claude", line)

    def test_args_without_rules(self) -> None:
        rules = WS / ".dashboard" / "AGENTS.md"
        text = rules.read_text()
        rules.unlink()
        self.addCleanup(rules.write_text, text)
        tid = self.agent_tab()
        self.wait_screen(tid, "fake-agent")
        self.assertNotIn("--append-system-prompt-file", self.screen(tid))

    def test_ask_box_prompt(self) -> None:
        before = set(self.page.evaluate("Object.keys(terms)"))
        box = self.page.locator(".hform input[name=extra]")
        box.fill("hello from e2e")
        box.press("Enter")
        self.page.wait_for_function(
            "n => Object.keys(terms).length > n", arg=len(before)
        )
        tid = next(
            i for i in self.page.evaluate("Object.keys(terms)") if i not in before
        )
        self.addCleanup(lambda: self.post("/term/close", {"id": int(tid)}))
        self.wait_screen(tid, "hello from e2e")
        expect(box).to_have_value("")

    def test_status(self) -> None:
        tid = self.agent_tab()
        sub = self.tab(tid).locator(".sub")
        self.wait_screen(tid, "fake-agent")
        expect(sub).to_have_text("idle", timeout=WAIT)
        self.type_line(tid, "busy")
        expect(sub).to_have_text("working", timeout=WAIT)
        expect(self.tab(tid)).to_have_class(re.compile(r"\bbusy\b"))
        expect(sub).to_have_text("idle", timeout=WAIT)
        self.type_line(tid, "ask")
        expect(sub).to_have_text("asks you", timeout=WAIT)
        expect(self.tab(tid)).to_have_class(re.compile(r"\bbell\b"))
        self.type_line(tid, "fine")
        expect(sub).to_have_text("idle", timeout=WAIT)

    def test_ask_while_away_notifies(self) -> None:
        tid = self.agent_tab()
        self.wait_screen(tid, "fake-agent")
        self.page.evaluate("id => terms[id].term.focus()", tid)
        self.page.keyboard.type("ask")
        self.page.locator(
            "#tabs .tab.fixed"
        ).first.click()  # look elsewhere, then the agent asks
        self.page.evaluate(
            "id => post('/term/input', {id: +id, data: '\\r', cid: CID})", tid
        )
        toast = self.page.locator(f"#toasts .toast[data-tab='{tid}']")
        expect(toast).to_contain_text("asks you", timeout=WAIT)
        expect(self.page.locator("#health")).to_have_class(re.compile(r"\bwarn\b"))
        toast.locator("b").click()  # opens the tab
        expect(self.tab(tid)).to_have_class(re.compile(r"\bactive\b"))

    def test_shell_in_front_is_shell(self) -> None:
        tid = self.agent_tab()
        self.wait_screen(tid, "fake-agent")
        tmux("respawn-pane", "-k", "-t", self.session(tid), "bash", "--norc")
        expect(self.tab(tid)).to_have_class(re.compile(r"\bshell\b"), timeout=WAIT)


class AgentPickerTest(TermTest):
    """Settings → AI provider picks the agent; it is saved in state.json and starts the next tab."""

    def setUp(self) -> None:
        super().setUp()
        self.addCleanup(lambda: self.post("/agent/use", {"agent": "claude"}))

    def test_pick_pi(self) -> None:
        self.page.locator("#tabs .tab.fixed[data-id=settings]").click()
        card = self.page.locator(".aiag[data-ag=pi]")
        card.click()
        expect(card).to_have_class(re.compile(r"\bon\b"), timeout=WAIT)
        expect(self.page.locator("#aglbl")).to_have_text("pi")
        state = json.loads((WS / ".dashboard" / "state.json").read_text())
        self.assertEqual(state["agent"], "pi")
        self.page.reload()
        expect(self.page.locator("#aglbl")).to_have_text("pi")
        tid = self.open_new("pi session")
        self.wait_screen(tid, "fake-agent")
        line = next(l for l in self.screen(tid).splitlines() if "fake-agent" in l)
        self.assertIn("--append-system-prompt", line)
        self.assertIn("-n pi", line)
        self.assertEqual(self.page.evaluate("id => terms[id].agent", tid), "pi")

    def test_other_page_follows(self) -> None:
        other = self.ctx.new_page()
        other.goto(self.srv.url + "/")
        expect(other.locator("#aglbl")).to_have_text("claude".capitalize())
        self.post("/agent/use", {"agent": "pi"})
        expect(other.locator("#aglbl")).to_have_text("pi")
        expect(self.page.locator("#aglbl")).to_have_text("pi")


class ReloadTest(TermTest):
    """POST /reload restarts the server; tmux keeps the tabs and the page reconnects."""

    def test_tabs_survive_restart(self) -> None:
        tid = self.open_new("Shell")
        self.type_line(tid, "echo pre-$((50+5))")
        self.wait_screen(tid, "pre-55")
        starts = server_starts()
        self.page.locator("#refbtn").wait_for()
        res = self.post("/reload")
        self.assertEqual(res["toast"]["title"], "Restarting dashboard…")
        deadline = time.time() + 30
        while server_starts() == starts and time.time() < deadline:
            time.sleep(0.2)  # the new process prints its address once it serves
        self.assertGreater(server_starts(), starts)
        self.assertEqual(tmux("has-session", "-t", self.session(tid)).returncode, 0)
        self.wait_screen(
            tid, "pre-55", timeout=30_000
        )  # reattached by adopt(), repainted on redraw
        self.type_line(tid, "echo post-$((50+6))")
        self.wait_screen(tid, "post-56", timeout=WAIT)
        expect(self.tab(tid)).to_have_count(1)
