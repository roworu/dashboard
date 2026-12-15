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
            html = page.shell_html()
        self.assertIn("<script src=/vendor/xterm.js></script>", html)
        self.assertIn("<link rel=stylesheet href=/vendor/xterm.css>", html)
        self.assertIn(f"let TOKEN = {json.dumps(core.TOKEN)};", html)
        self.assertIn(
            "</head><style>b{} {{head}}</style>", html
        )  # one pass: a file's {{...}} stays
        self.assertIn("// own links", html)
        self.assertIn(
            "VIEWS.push({id: 'repos'", html
        )  # other extension files fall back to web/


class DataNamesTest(unittest.TestCase):
    """Each data-* name in web/*.js belongs to one module, so page-wide click handlers never catch another's elements."""

    CORE = {"dirty", "form", "k", "proj", "set", "v"}  # page.js contracts other modules use (see dash/ext/__init__.py)

    def test_one_module_each(self) -> None:
        owners: dict[str, set[str]] = {}
        for f in sorted((core.TOOLS / "web").glob("*.js")):
            s = f.read_text()
            names = set(re.findall(r"data-([a-z][a-z0-9-]*)", s))
            names |= {re.sub(r"[A-Z]", lambda m: "-" + m[0].lower(), x) for x in re.findall(r"dataset\.([a-zA-Z0-9]+)", s)}
            for n in names - self.CORE:
                owners.setdefault(n, set()).add(f.name)
        self.assertEqual({n: sorted(fs) for n, fs in owners.items() if len(fs) > 1}, {})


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
        for k in ("ROOT", "NAME", "BASE", "HUB"):  # one page for every project: no workspace or hub constants
            self.assertNotIn(f"let {k} = ", html)
        self.assertNotIn("const B = ", html)  # no prefix script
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
        help_rows = json.loads(re.search(r"let HELP = (\[.*?\]\]);", html)[1])
        self.assertIn(
            ["New line in an agent", "Shift + Enter", "Shift + Enter"], help_rows
        )
        projects = [{"slug": "p", "name": "a</script>", "path": "/x", "open": True, "short": "/x", "exists": True}]
        with mock.patch("dash.projects.listing", return_value=projects):
            html = page.shell_html()
        self.assertIn(f"let PROJECTS = {json.dumps(projects)};".replace("</", "<\\/"), html)
        self.assertNotIn("a</script>", html)


if __name__ == "__main__":
    unittest.main()
