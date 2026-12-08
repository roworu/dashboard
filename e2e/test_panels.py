import json
import os
import re
import subprocess
import threading
import time
import unittest
import uuid
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from e2e import TMP, WS, PageTest, expect, write
from e2e.own import Dash, OwnPageTest, code_with, offline

# A test-only extension (only in a code copy): sources in every data shape and every option type.
PROBE = '''"""Probe: test-only sources for the e2e panel tests."""

import json

from dash.core import Source, toast

CALLS = {"n": 0}


def items(o: dict) -> dict:
    """List rows of every kind, plus the options it got and a call counter."""
    CALLS["n"] += 1
    return {"items": [
        {"lvl": "ok", "name": "plain", "value": "v1", "hint": "a hint", "title": "the title"},
        {"pct": 95, "name": "pct bad", "text": "95%"},
        {"pct": 80, "name": "pct warn"},
        {"name": "fix me", "cmd": "gh auth login", "lvl": "bad"},
        {"name": "click me", "value": "runs", "post": ["/probe/hit", {"x": 1}]},
        {"name": "opts", "value": json.dumps(o, sort_keys=True)},
        {"name": "calls", "value": str(CALLS["n"])},
    ]}


def boom(o: dict) -> dict:
    """A source that breaks."""
    raise RuntimeError("probe exploded")


OPTS = {"mode": "a", "flag": True, "limit": 5, "tags": ["x", "y"], "note": "hi"}
SOURCES = {
    "list": Source("Probe list", items, "list", "", 6, 7, every=30, options=OPTS, about="rows of every kind"),
    "table": Source("Probe table", lambda o: {"cols": ["A", "B"], "rows": [[{"dot": "ok"}, "b1"], ["a2", None]]}, "table", "", 4, 4, every=30),
    "empty": Source("Probe empty", lambda o: {"items": [], "none": "nothing here"}, "list", "", 3, 3, every=30),
    "blank": Source("Probe blank", lambda o: {}, "list", "", 3, 3, every=30),
    "error": Source("Probe error", lambda o: {"error": "probe broke", "act": "<b class=pact>act</b>"}, "list", "", 3, 3, every=30),
    "wait": Source("Probe wait", lambda o: {"empty": "no data yet"}, "list", "", 3, 3, every=30),
    "own": Source("Probe own", lambda o: {}, "nosuchviz", "", 3, 3, every=0),
    "boom": Source("Probe boom", boom, "list", "", 3, 3, every=30),
}
POST = {"/probe/hit": lambda q: toast("ok", "probe hit", json.dumps(q))}
JS = "CHOICES.mode = [['a', 'Alpha'], ['b', 'Beta']]; LABELS.mode = 'Mode'; LABELS.limit = 'Limit';"
'''
EXTS = [
    "work",
    "repos",
    "github",
    "jira",
    "links",
    "claude",
    "pi",
    "terminals",
    "vscode",
    "ssh",
    "ai",
    "settings",
    "probe",
]
PANELS = [
    {"id": "p-list", "src": "probe.list", "x": 0, "y": 0, "w": 6, "h": 7, "opts": {}},
    {
        "id": "p-list2",
        "src": "probe.list",
        "title": "Odd mode",
        "x": 6,
        "y": 0,
        "w": 6,
        "h": 7,
        "opts": {"mode": "zzz"},
    },
    {"id": "p-table", "src": "probe.table", "x": 0, "y": 7, "w": 3, "h": 3, "opts": {}},
    {"id": "p-empty", "src": "probe.empty", "x": 3, "y": 7, "w": 3, "h": 3, "opts": {}},
    {"id": "p-blank", "src": "probe.blank", "x": 6, "y": 7, "w": 3, "h": 3, "opts": {}},
    {"id": "p-error", "src": "probe.error", "x": 9, "y": 7, "w": 3, "h": 3, "opts": {}},
    {"id": "p-wait", "src": "probe.wait", "x": 0, "y": 10, "w": 3, "h": 3, "opts": {}},
    {"id": "p-own", "src": "probe.own", "x": 3, "y": 10, "w": 3, "h": 3, "opts": {}},
    {"id": "p-boom", "src": "probe.boom", "x": 6, "y": 10, "w": 3, "h": 3, "opts": {}},
    {"id": "p-gone", "src": "gone.source", "x": 9, "y": 10, "w": 3, "h": 3, "opts": {}},
]


class ProbeTest(OwnPageTest):
    """Panels with list and table data, every state, the panel editor with each option type, Copy, remove."""

    @classmethod
    def setUpClass(cls) -> None:
        code = code_with("probe", {"dash/ext/probe.py": PROBE})

        def boards(d: Dash) -> None:
            write(
                d.ws / ".dashboard" / "boards.json",
                json.dumps(
                    {
                        "boards": [
                            {
                                "id": "probe",
                                "title": "Probe",
                                "icon": "layout",
                                "panels": PANELS,
                            }
                        ]
                    }
                ),
            )

        cls.dash = Dash(
            "probe", f"extensions = {json.dumps(EXTS)}\n", code=code, setup=boards
        )
        cls.file = cls.dash.ws / ".dashboard" / "boards.json"
        cls.orig = cls.file.read_text()

    def setUp(self) -> None:
        self.file.write_text(self.orig)
        super().setUp()

    def panel(self, pid: str):
        return self.page.locator(f".grid-stack-item[gs-id={pid}]")

    def saved(self, pid: str) -> dict | None:
        return next(
            (
                p
                for p in json.loads(self.file.read_text())["boards"][0]["panels"]
                if p["id"] == pid
            ),
            None,
        )

    def until(self, fn, timeout: float = 5) -> object:
        end = time.time() + timeout
        while not (v := fn()) and time.time() < end:
            time.sleep(0.1)
        return v

    def test_list_rows(self) -> None:
        li = self.panel("p-list").locator(".kv li")
        expect(li).to_have_count(7)
        expect(li.nth(0).locator(".dot")).to_have_class("dot ok")
        expect(li.nth(0).locator(".nm")).to_contain_text("plain")
        expect(li.nth(0).locator(".nm .meta")).to_have_text("a hint")
        self.assertEqual(
            li.nth(0).locator(".nm").evaluate("e => e.title || e.dataset.tip"),
            "the title",
        )
        expect(li.nth(0).locator("> .meta")).to_have_text("v1")
        expect(li.nth(1).locator(".dot")).to_have_class("dot bad")  # from pct
        expect(li.nth(1).locator("> .meta")).to_have_text("95%")
        expect(li.nth(2).locator(".dot")).to_have_class("dot warn")
        expect(li.nth(3).locator("code.fixcmd")).to_have_text("gh auth login")
        expect(li.nth(4)).to_have_class("click")

    # BUG: dash/page.py:300 esc() does not escape quotes, so a row's data-body="{"x": 1}" (page.py:755) breaks the
    # attribute: clicking a list row with a post action throws a JSON error and runs nothing. data-copy and title have it too.
    @unittest.expectedFailure
    def test_list_row_action(self) -> None:
        self.panel("p-list").locator(".kv li.click").click()
        try:
            t = self.page.locator("#toasts .toast.ok")
            expect(t).to_contain_text("probe hit", timeout=3000)
            expect(t).to_contain_text('{"x": 1}')
        finally:
            errors, self.errors[:] = list(self.errors), []
        self.assertEqual(errors, [])

    def test_other_shapes_and_states(self) -> None:
        tb = self.panel("p-table")
        expect(tb.locator("th")).to_have_text(["A", "B"])
        expect(tb.locator("td .dot.ok")).to_have_count(1)
        expect(tb.locator("tr").nth(2).locator("td")).to_have_text(["a2", ""])
        expect(self.panel("p-empty").locator(".sb")).to_have_text("nothing here")
        expect(self.panel("p-blank").locator(".sb")).to_have_text("nothing")
        expect(self.panel("p-error").locator(".sb .err")).to_have_text("probe broke")
        expect(self.panel("p-error").locator(".sact .pact")).to_have_text("act")
        expect(self.panel("p-wait").locator(".sb")).to_have_text("no data yet")
        expect(self.panel("p-own").locator(".sb .err")).to_have_text(
            "unknown visualization: nosuchviz"
        )
        expect(self.panel("p-boom").locator(".sb .err")).to_contain_text(
            "probe exploded"
        )
        expect(self.panel("p-gone").locator(".sb .err")).to_have_text(
            "No source gone.source: its extension is not enabled."
        )
        expect(self.panel("p-gone").locator("h2")).to_have_text("gone.source")

    def test_copy(self) -> None:
        self.ctx.grant_permissions(["clipboard-read", "clipboard-write"])
        b = self.panel("p-list").locator("[data-copy]")
        b.click()
        expect(b).to_have_text("Copied")
        self.assertEqual(
            self.page.evaluate("navigator.clipboard.readText()"), "gh auth login"
        )
        expect(b).to_have_text("Copy", timeout=4000)

    def test_copy_without_clipboard_api(self) -> None:
        # no clipboard access (e.g. not a secure page): the command is selected and copied the old way
        self.page.evaluate(
            "() => { navigator.clipboard.writeText = () => Promise.reject(new Error('denied')); }"
        )
        b = self.panel("p-list").locator("[data-copy]")
        b.click()
        expect(b).to_have_text("Copied")
        self.assertEqual(
            self.page.evaluate("getSelection().toString()"), "gh auth login"
        )
        self.page.evaluate("() => { document.execCommand = () => false; }")
        self.page.wait_for_timeout(1600)  # back to "Copy" first
        b.click()
        expect(b).to_have_text("Press Cmd+C")

    def edit(self, pid: str):
        p = self.panel(pid)
        p.locator(".more").click()
        self.page.click("#tabmenu button[data-a=edit]")
        d = self.page.locator("#pedlg")
        expect(d).to_be_visible()
        return d

    def test_editor_every_input(self) -> None:
        d = self.edit("p-list")
        expect(d.locator("p.meta")).to_have_text("Probe list · rows of every kind")
        expect(d.locator("[data-k=title]")).to_have_attribute(
            "placeholder", "Probe list"
        )
        expect(d.locator("[data-k=viz] option")).to_have_text(["List", "Table"])
        expect(d.locator("[data-k=every]")).to_have_value("30")
        expect(d.locator("label", has_text="Mode").locator("select")).to_have_value("a")
        expect(d.locator("label", has_text="Limit").locator("input")).to_have_value("5")
        expect(d.locator("[data-o=flag]")).to_be_checked()
        expect(d.locator("[data-o=tags]")).to_have_value("x, y")
        expect(d.locator("[data-o=note]")).to_have_value("hi")
        d.locator("[data-k=title]").fill("My list")
        d.locator("[data-k=viz]").select_option("table")
        d.locator("[data-k=every]").fill("7")
        d.locator("[data-o=mode]").select_option("b")
        d.locator("[data-o=flag]").uncheck()
        d.locator("[data-o=limit]").fill("9")
        d.locator("[data-o=tags]").fill("q, r ,")
        d.locator("[data-a=save]").click()
        expect(d).to_be_hidden()
        p = self.panel("p-list")
        expect(p.locator("h2")).to_have_text("My list")
        expect(p.locator("table.vt th")).to_have_text(["", "Name", "Value"])
        expect(p.locator("table.vt")).to_contain_text(
            "gh auth login"
        )  # table rows from list items: cmd as value
        expect(p.locator("table.vt")).to_contain_text(
            '"limit": 9'
        )  # the new options reach the source
        s = self.until(lambda: (x := self.saved("p-list")) and x.get("title") and x)
        self.assertEqual(s["title"], "My list")
        self.assertEqual(s["viz"], "table")
        self.assertEqual(s["every"], 7)
        self.assertEqual(
            s["opts"], {"mode": "b", "flag": False, "limit": 9, "tags": ["q", "r"]}
        )  # unchanged ones are not saved
        d = self.edit("p-list")  # back to the defaults: the keys go away
        d.locator("[data-k=title]").fill("")
        d.locator("[data-k=viz]").select_option("list")
        d.locator("[data-k=every]").fill("30")
        d.locator("[data-o=mode]").select_option("a")
        d.locator("[data-o=flag]").check()
        d.locator("[data-o=limit]").fill("5")
        d.locator("[data-o=tags]").fill("x,y")
        d.locator("[data-a=save]").click()
        expect(p.locator("h2")).to_have_text("Probe list")
        expect(p.locator(".kv li")).to_have_count(7)
        s = self.until(lambda: (x := self.saved("p-list")) and "title" not in x and x)
        self.assertNotIn("viz", s)
        self.assertNotIn("every", s)
        self.assertEqual(s["opts"], {})

    def test_editor_cancel_and_unknown_choice(self) -> None:
        d = self.edit("p-list2")
        expect(d.locator("[data-o=mode]")).to_have_value(
            "zzz"
        )  # a saved value not in the choices stays selectable
        d.locator("[data-k=title]").fill("Changed")
        d.locator("[data-a=cancel]").click()
        expect(d).to_be_hidden()
        expect(self.panel("p-list2").locator("h2")).to_have_text("Odd mode")
        self.assertEqual(self.saved("p-list2")["title"], "Odd mode")

    def test_editor_without_options(self) -> None:
        d = self.edit("p-table")
        expect(d.locator("[data-k=viz]")).to_have_count(
            0
        )  # a table has no other visualization
        expect(d.locator("[data-o]")).to_have_count(0)
        d.locator("[data-k=every]").fill("0")  # not a valid interval: the default stays
        d.locator("[data-a=save]").click()
        self.page.wait_for_timeout(600)  # saves 400 ms later
        self.assertNotIn("every", self.saved("p-table"))
        d = self.edit("p-own")  # loads its own data: no interval
        expect(d.locator("[data-k=every]")).to_have_count(0)
        d.locator("[data-a=cancel]").click()
        d = self.edit("p-gone")  # its extension is off: the editor still opens
        expect(d.locator("p.meta")).to_have_text("gone.source")
        d.locator("[data-a=cancel]").click()

    def test_interval_refresh(self) -> None:
        d = self.edit("p-list")
        d.locator("[data-k=every]").fill("1")
        d.locator("[data-a=save]").click()
        calls = self.panel("p-list").locator(".kv li").nth(6).locator("> .meta")
        expect(calls).to_have_text(re.compile(r"\d+"))
        n = int(calls.text_content())
        expect(calls).not_to_have_text(str(n), timeout=4000)  # refreshed on its own

    def test_menu_refresh(self) -> None:
        calls = self.panel("p-list2").locator(".kv li").nth(6).locator("> .meta")
        expect(calls).to_have_text(re.compile(r"\d+"))
        n = calls.text_content()
        self.panel("p-list2").locator(".more").click()
        self.page.click("#tabmenu button[data-a=refresh]")
        expect(calls).not_to_have_text(n)

    def test_remove_panel(self) -> None:
        self.panel("p-wait").locator(".more").click()
        self.page.click("#tabmenu button[data-a=remove]")
        box = self.page.locator("#tabmenu.askbox")
        expect(box.locator(".askt")).to_have_text('Remove the panel "Probe wait"?')
        box.locator("[data-a=yes]").click()
        expect(self.panel("p-wait")).to_have_count(0)
        self.assertTrue(self.until(lambda: self.saved("p-wait") is None))

    def test_bad_data_requests(self) -> None:
        # what a stale or hand-made page could send: bad options, a bad board shape
        r = self.page.evaluate(
            "fetch('/data?src=probe.list&opts=not-json').then(r => r.json())"
        )
        self.assertIn("items", r)
        r = self.page.evaluate(
            "fetch('/data?src=probe.list&opts=[1]').then(r => r.json())"
        )
        self.assertIn("items", r)
        r = self.post(
            "/boards/save", {"boards": [{"id": "Bad Id", "title": "x", "panels": []}]}
        )
        self.assertEqual(r["toast"]["title"], "Boards not saved")


class FakeHub:
    """A page standing in for the hub (on the dashboard's hub port)."""

    def __init__(self, folder: Path) -> None:
        write(folder / "index.html", "<h1>fake hub</h1>")
        self.srv = ThreadingHTTPServer(
            ("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(folder))
        )
        self.srv.RequestHandlerClass.log_message = lambda *a: None
        self.port = self.srv.server_port
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()


def stop_spawned(path: Path, home: Path) -> None:
    """Stop a dashboard the hub code started for a folder (its port is in the list), and its tmux server."""
    lst = home / ".config" / "dashboard" / "workspaces.json"
    for w in json.loads(lst.read_text())["workspaces"] if lst.exists() else []:
        if w["path"] == str(path):
            subprocess.run(
                ["pkill", "-f", f"dashboard.py {path} {w['port']}"], check=False
            )
    sock = "dashboard-" + re.sub(r"[^a-z0-9]+", "-", path.name.lower()).strip("-")
    subprocess.run(
        ["tmux", "-L", sock, "kill-server"], capture_output=True, check=False
    )
    Path(f"/tmp/tmux-{os.getuid()}/{sock}").unlink(missing_ok=True)


class WsMenuTest(OwnPageTest):
    """Workspace menu: open another folder, go to it, remove it from the list, back to the hub."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.hub = FakeHub(TMP / "fakehub")
        cls.dash = Dash("wsm", hub_port=cls.hub.port)
        cls.other = cls.dash.root / f"other{uuid.uuid4().hex[:6]}"
        cls.other.mkdir()

    @classmethod
    def tearDownClass(cls) -> None:
        stop_spawned(cls.other, cls.dash.home)
        super().tearDownClass()
        cls.hub.srv.shutdown()

    def menu(self):
        self.page.click("#wsname")
        m = self.page.locator("#tabmenu")
        expect(m.locator(".menu-h")).to_have_text("Dashboards")
        return m

    def test_open_go_forget(self) -> None:
        m = self.menu()
        m.locator(".wsopen input").fill(str(self.other))
        m.locator(".wsopen input").press("Enter")
        expect(self.page.locator("#toasts")).to_contain_text(
            "Opening " + str(self.other)
        )
        self.page.wait_for_url(lambda u: u != self.dash.url + "/" and u.endswith("/"), timeout=30000)
        self.assertNotEqual(self.page.url, self.dash.url + "/")
        expect(self.page.locator("#wsname")).to_have_text(self.other.name)
        m = self.menu()  # from the other one: a click on the first row goes back
        row = m.locator(".wsrow", has=self.page.locator(f"[data-id='{self.dash.ws}']"))
        row.locator("[data-a=go]").click()
        self.page.wait_for_url(self.dash.url + "/")
        m = self.menu()
        row = m.locator(".wsrow", has=self.page.locator(f"[data-id='{self.other}']"))
        expect(row.locator(".wdot.on")).to_have_count(1)
        row.locator("[data-a=forget]").click()
        expect(self.page.locator("#toasts .toast.ok")).to_contain_text(
            f"Removed {self.other.name}"
        )
        m = self.menu()
        expect(m.locator(f"[data-id='{self.other}']")).to_have_count(0)

    def test_current_row_stays(self) -> None:
        m = self.menu()
        m.locator(".wsgo.cur").click()
        self.page.wait_for_timeout(300)  # nothing happens: it is this page
        self.assertEqual(self.page.url, self.dash.url + "/")

    def test_stop_other_not_running(self) -> None:
        lst = self.dash.home / ".config" / "dashboard" / "workspaces.json"
        d = json.loads(lst.read_text())
        ghost = str(self.dash.root / "ghost")
        d["workspaces"].append({"path": ghost, "port": 1})
        lst.write_text(json.dumps(d))
        m = self.menu()
        row = m.locator(".wsrow", has=self.page.locator(f"[data-id='{ghost}']"))
        expect(row.locator("[data-a=stop]")).to_have_count(
            0
        )  # not running: no stop button
        row.locator("[data-a=forget]").click()
        expect(self.page.locator("#toasts .toast.ok")).to_contain_text("Removed ghost")

    def test_all_dashboards(self) -> None:
        m = self.menu()
        m.locator("button[data-a=hub]").click()
        self.page.wait_for_url(f"http://127.0.0.1:{self.hub.port}/")
        expect(self.page.locator("h1")).to_have_text("fake hub")


class WsStopSelfTest(OwnPageTest):
    """Stopping this dashboard from its own menu ends it and goes to the hub."""

    @classmethod
    def setUpClass(cls) -> None:

        cls.hub = FakeHub(TMP / "fakehub2")
        cls.dash = Dash("wsstop", hub_port=cls.hub.port)

    @classmethod
    def tearDownClass(cls) -> None:
        super().tearDownClass()
        cls.hub.srv.shutdown()

    def test_stop_self(self) -> None:
        self.page.click("#wsname")
        row = self.page.locator("#tabmenu .wsrow", has=self.page.locator(".wsgo.cur"))
        row.locator("[data-a=stop]").click()
        self.page.wait_for_url(f"http://127.0.0.1:{self.hub.port}/")
        expect(self.page.locator("h1")).to_have_text("fake hub")
        self.assertEqual(self.dash.proc.wait(10), 0)  # SIGTERM: a clean exit


class KbHoverTest(PageTest):
    """A [[link]] to a page shows a preview on hover and hides it when the mouse leaves."""

    def setUp(self) -> None:
        tag = uuid.uuid4().hex[:6]
        self.a, self.b = f"hover-a-{tag}", f"hover-b-{tag}"
        docs = WS / ".dashboard" / "docs"
        write(
            docs / f"{self.a}.md",
            f"---\ntags: [x]\n---\n# Hover A\n\nSee [[{self.b}]].\n",
        )
        write(
            docs / f"{self.b}.md",
            "---\ntags: [x]\nedited: 2026-12-01 10:00\n---\n# Hover B\n\nThe preview body.\n\n## Part\n",
        )
        self.addCleanup((docs / f"{self.a}.md").unlink)
        self.addCleanup((docs / f"{self.b}.md").unlink)
        super().setUp()
        offline(self.ctx)

    def test_preview(self) -> None:
        self.page.click(".tab.fixed[data-id=kb]")
        self.page.locator("#nsearch, #kb input[type=search]").first.fill(self.a)
        self.page.locator("#nlist .kr", has_text="Hover A").click()
        link = self.page.locator(f"#nread a[data-kb$='{self.b}.md']")
        link.hover()
        pop = self.page.locator("#kbpop")
        expect(pop).to_be_visible()
        expect(pop.locator(".pt")).to_have_text("Hover B")
        expect(pop.locator(".pm")).to_contain_text("edited")
        expect(pop.locator(".pb")).to_contain_text("The preview body.")
        self.page.mouse.move(5, 5)
        expect(pop).to_be_hidden()
        link.hover()  # the second time from the cache
        expect(pop).to_be_visible()
        link.click()
        expect(pop).to_be_hidden()
        expect(self.page.locator("#nread")).to_contain_text("The preview body.")


class RemoteRepoTest(OwnPageTest):
    """Repos under repos/ with the background fetch every second: checking, fetch failed, pull and switch errors.
    The dashboard has neither agents nor VS Code, so rows have no buttons."""

    @classmethod
    def setUpClass(cls) -> None:
        def repos(d: Dash) -> None:
            r = d.ws / "repos"
            git = [
                "git",
                "-c",
                "user.name=T",
                "-c",
                "user.email=t@x.io",
                "-c",
                "init.defaultBranch=main",
            ]
            origin = d.root / "origin.git"
            subprocess.run([*git, "init", "-q", "--bare", str(origin)], check=True)
            seed = d.root / "seed"
            subprocess.run(
                [*git, "clone", "-q", str(origin), str(seed)],
                check=True,
                capture_output=True,
            )
            write(seed / "a.txt", "1\n")
            subprocess.run([*git, "-C", str(seed), "add", "."], check=True)
            subprocess.run([*git, "-C", str(seed), "commit", "-qm", "one"], check=True)
            subprocess.run([*git, "-C", str(seed), "branch", "other"], check=True)
            subprocess.run(
                [*git, "-C", str(seed), "push", "-q", "origin", "main", "other"],
                check=True,
                capture_output=True,
            )
            for name in ("gone", "split", "plain"):
                subprocess.run(
                    [*git, "clone", "-q", str(origin), str(r / name)],
                    check=True,
                    capture_output=True,
                )
            subprocess.run(
                [
                    "git",
                    "-C",
                    str(r / "gone"),
                    "remote",
                    "set-url",
                    "origin",
                    str(d.root / "missing.git"),
                ],
                check=True,
            )
            # split: a local commit and a new remote one: behind, but a fast-forward pull fails
            write(r / "split" / "a.txt", "local\n")
            subprocess.run(
                [*git, "-C", str(r / "split"), "commit", "-qam", "local"], check=True
            )
            write(seed / "a.txt", "remote\n")
            subprocess.run([*git, "-C", str(seed), "commit", "-qam", "two"], check=True)
            subprocess.run(
                [*git, "-C", str(seed), "push", "-q"], check=True, capture_output=True
            )
            # plain: an untracked file that the other branch tracks blocks a switch
            subprocess.run(
                [*git, "-C", str(seed), "checkout", "-q", "other"], check=True
            )
            write(seed / "b.txt", "tracked on other\n")
            subprocess.run([*git, "-C", str(seed), "add", "."], check=True)
            subprocess.run([*git, "-C", str(seed), "commit", "-qm", "b"], check=True)
            subprocess.run(
                [*git, "-C", str(seed), "push", "-q", "origin", "other"], check=True, capture_output=True
            )
            subprocess.run(["git", "-C", str(r / "plain"), "fetch", "-q"], check=True)
            subprocess.run(
                [*git, "-C", str(r / "plain"), "branch", "-q", "other", "origin/other"],
                check=True,
            )
            write(r / "plain" / "b.txt", "untracked here\n")
            subprocess.run([*git, "-C", str(seed), "checkout", "-q", "main"], check=True)
            subprocess.run([*git, "clone", "-q", str(origin), str(r / "fresh")], check=True, capture_output=True)

        exts = ["work", "repos", "links", "settings"]
        cls.dash = Dash(
            "repos",
            f"extensions = {json.dumps(exts)}\n[repos]\nfetch_every = 1\n",
            setup=repos,
        )

    def panel(self):
        return self.page.locator(".grid-stack-item[gs-id=repos-repos]")

    def row(self, name: str):
        return self.panel().locator(
            "table.repos tr", has=self.page.locator(f"b.rn:text-is('{name}')")
        )

    def test_fetch_states(self) -> None:
        expect(self.row("gone").locator(".badge.bad")).to_have_text(
            "fetch failed", timeout=15000
        )
        expect(self.row("gone").locator(".rdot")).to_have_class("rdot bad")
        expect(self.panel().locator(".sact")).to_contain_text(
            re.compile("remotes checked|checking remotes")
        )
        expect(self.row("plain").locator("form[action='/agent'], form[action='/code']")).to_have_count(
            0
        )  # no agent, no VS Code

    def test_pull_fails(self) -> None:
        row = self.row("split")
        expect(row.locator("summary.badge")).to_have_text(
            re.compile(r"↓ 1 behind"), timeout=15000
        )
        expect(row.locator(".badge.warn")).to_contain_text("↑ 1 ahead")
        row.locator("form[action='/pull'] button").click()
        t = self.page.locator("#toasts .toast.err")
        expect(t).to_contain_text("split: pull failed")

    def test_switch_fails(self) -> None:
        sel = self.row("plain").locator("select.branch")
        sel.select_option("other")
        expect(self.page.locator("#toasts .toast.err")).to_contain_text(
            "plain: switch failed"
        )

    def test_edge_requests(self) -> None:
        # a stale page: the repo is gone, already pulled, already on the branch
        self.assertEqual(
            self.post("/pull", {"repo": "nope"})["toast"]["title"], "unknown repo: nope"
        )
        self.assertEqual(
            self.post("/checkout", {"repo": "nope", "branch": "x"})["toast"]["title"],
            "unknown repo: nope",
        )
        self.assertEqual(
            self.post("/pull", {"repo": "fresh"})["toast"]["title"],
            "fresh: already up to date",
        )
        self.assertEqual(
            self.post("/checkout", {"repo": "fresh", "branch": "main"})["toast"][
                "title"
            ],
            "fresh: already on main",
        )


class BoardsFileTest(PageTest):
    """A broken or odd boards.json falls back to the default boards; bad requests are refused."""

    def setUp(self) -> None:
        self.file = WS / ".dashboard" / "boards.json"
        old = self.file.read_text() if self.file.exists() else None
        self.addCleanup(lambda: self.file.write_text(old) if old is not None else self.file.unlink(missing_ok=True))
        super().setUp()

    def test_fallbacks(self) -> None:
        for bad in ("{not json", json.dumps({"boards": []}), json.dumps({"boards": [{"id": "Bad Id", "title": "x", "panels": []}]}),
                    json.dumps({"boards": [{"id": "a", "title": "A", "panels": []}, {"id": "a", "title": "B", "panels": []}]})):
            self.file.write_text(bad)
            self.page.reload()
            expect(self.page.locator(".tab.fixed[data-id=dash]")).to_have_text("Dashboard")
            expect(self.page.locator("main#dash .grid-stack-item[gs-id=github-prs]")).to_have_count(1)

    def test_bad_requests(self) -> None:
        r = self.page.evaluate("fetch('/data?src=links.links&opts=%7Bbad').then(r => r.json())")
        self.assertIn("html", r)
        r = self.post("/boards/save", {"boards": "nope"})
        self.assertEqual(r["toast"]["title"], "Boards not saved")
