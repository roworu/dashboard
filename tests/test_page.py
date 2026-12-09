import json
import os
import re
import shutil
import unittest
from unittest import mock

from dash import core, page
from tests import WS


class WebTest(unittest.TestCase):
    """Page files: [ui] dir first, then web/."""

    def test_override_and_fallback(self) -> None:
        ui = WS / "ui-copy"
        ui.mkdir(exist_ok=True)
        self.addCleanup(shutil.rmtree, ui)
        (ui / "links.js").write_text("// copy")
        with mock.patch.object(core, "WEB_DIRS", [ui, core.TOOLS / "web"]):
            self.assertEqual(page.web("links.js"), "// copy")
            self.assertIn(
                "VIEWS.push", page.web("repos.js")
            )  # not in the copy: from web/
            self.assertEqual(page.web("nope.js"), "")
            t = float(core.web_build()) + 5
            os.utime(ui / "links.js", (t, t))
            self.assertEqual(core.web_build(), str(t))

    def test_folder_page(self) -> None:
        ui = WS / "ui-own"
        ui.mkdir(exist_ok=True)
        self.addCleanup(shutil.rmtree, ui)
        (ui / "index.html").write_text(
            "<head>{{head}}</head><style>{{a.css}}</style>{{nope.js}}{{..}}{{ext.js}}"
        )
        (ui / "a.css").write_text("b{} {{head}}")
        (ui / "links.js").write_text("// own links")
        with mock.patch.object(core, "WEB_DIRS", [ui, core.TOOLS / "web"]):
            html = page.shell_html("/ws-1")
        self.assertIn("<script src=/ws-1/vendor/xterm.js></script>", html)
        self.assertIn("<link rel=stylesheet href=/ws-1/vendor/xterm.css>", html)
        self.assertIn(f"let TOKEN = {json.dumps(core.TOKEN)};", html)
        self.assertIn('const B = "/ws-1";', html)
        self.assertIn('let BASE = "/ws-1";', html)
        self.assertIn(
            "</head><style>b{} {{head}}</style>", html
        )  # one pass: a file's {{...}} stays
        self.assertIn("// own links", html)
        self.assertIn(
            "VIEWS.push({id: 'repos'", html
        )  # other extension files fall back to web/


class ShellTest(unittest.TestCase):
    """shell_html with web/index.html."""

    def setUp(self) -> None:
        p = mock.patch.object(core, "version", return_value="abc 2026-12-08")
        p.start()
        self.addCleanup(p.stop)

    def test_page(self) -> None:
        html = page.shell_html()
        self.assertTrue(
            html.startswith("<!doctype html><html><head><meta charset=utf-8>")
        )
        self.assertIn("<script src=/vendor/xterm.js></script>", html)
        self.assertIn('let VERSION = "abc 2026-12-08";', html)
        self.assertIn(f"let ROOT = {json.dumps(str(WS))};", html)
        self.assertIn('let BASE = "";', html)
        self.assertIn('const B = ""; if (!B) return;', html)
        self.assertNotIn(
            "{{", html.split("<script>", 3)[-1][:0] + html.split("</head>")[0]
        )
        self.assertNotIn("gridstack", html)
        self.assertTrue(html.rstrip().endswith("</html>"))

    def test_agents(self) -> None:
        html = page.shell_html()
        agents = json.loads(re.search(r"let AGENTS = (\{.*?\});let ", html)[1])
        self.assertEqual(set(agents), set(core.AGENTS))
        self.assertEqual(agents["claude"]["commands"], ["claude"])
        self.assertIn('let AGENT = {"name": "claude", "label": "Claude"};', html)
        with mock.patch.object(core, "agent", return_value=None):
            self.assertIn("let AGENT = null;", page.shell_html())

    def test_consts(self) -> None:
        html = page.shell_html()
        exts = json.loads(re.search(r"let EXT = (\[.*?\]);", html)[1])
        self.assertEqual(exts, core.CFG["extensions"])
        self.assertIn(f"let HUB = {core.hub.HUB_PORT};", html)
        help_rows = json.loads(re.search(r"let HELP = (\[.*?\]\]);", html)[1])
        self.assertIn(
            ["New line in an agent", "Shift + Enter", "Shift + Enter"], help_rows
        )
        with mock.patch.object(core, "NAME", "a</script>"):
            self.assertIn('let NAME = "a<\\/script>";', page.shell_html())


if __name__ == "__main__":
    unittest.main()
