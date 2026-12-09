import json
import os
import re
import shutil
import types
import unittest
import urllib.parse
from unittest import mock

from dash import boards, core, page
from tests import WS


class HelpersTest(unittest.TestCase):
    """glyph_css, icon, neutral_vars, scale_fonts, hbtn."""

    def test_glyph_css(self) -> None:
        css = page.glyph_css({"grip": "M1 1", "x": "M2 2"})
        grip, x = re.findall(
            r'\.i-(\w+)\{--i:url\("data:image/svg\+xml,([^"]+)"\)\}', css
        )
        self.assertEqual(grip[0], "grip")
        self.assertIn("stroke-width='3'", urllib.parse.unquote(grip[1]))
        self.assertIn("<path d='M1 1'/>", urllib.parse.unquote(grip[1]))
        self.assertIn("stroke-width='2'", urllib.parse.unquote(x[1]))
        self.assertNotIn(" ", grip[1])
        self.assertEqual(page.glyph_css({}), "")

    def test_icon(self) -> None:
        self.assertIn(f"<path d='{page.ICONS['power']}'/>", page.icon("power"))
        self.assertIn(f"<path d='{page.ICONS['layout']}'/>", page.icon("nope"))

    def test_neutral_vars(self) -> None:
        self.assertEqual(
            page.neutral_vars("color:#F8FAFC;b:#111827"),
            "color:var(--n50);b:var(--n900)",
        )
        self.assertEqual(page.neutral_vars("color:#abcdef"), "color:#abcdef")
        self.assertEqual(page.neutral_vars("color:#f8fafc80"), "color:#f8fafc80")
        self.assertEqual(
            page.neutral_vars("background:#fff;x:1"), "background:var(--surface);x:1"
        )
        self.assertEqual(
            page.neutral_vars("background:#ffffff}"), "background:var(--surface)}"
        )
        self.assertEqual(page.neutral_vars("background:#fff8"), "background:#fff8")
        self.assertEqual(page.neutral_vars("color:#fff"), "color:#fff")

    def test_scale_fonts(self) -> None:
        self.assertEqual(
            page.scale_fonts("font-size:12px"), "font-size:calc(12px*var(--fs))"
        )
        self.assertEqual(
            page.scale_fonts("font:600 13.5px/1.4 x"),
            "font:600 calc(13.5px*var(--fs))/1.4 x",
        )
        self.assertEqual(
            page.scale_fonts("padding:12px;width:3px"), "padding:12px;width:3px"
        )
        self.assertEqual(page.scale_fonts("font-weight:600"), "font-weight:600")

    def test_hbtn(self) -> None:
        b = page.hbtn("help", "Help", "tip", "id=x", "ghost")
        self.assertEqual(
            b,
            f"<button class='hbtn ghost' title='tip' id=x><svg viewBox='0 0 24 24'><path d='{page.ICONS['help']}'/></svg><span class=lbl>Help</span></button>",
        )
        with self.assertRaises(KeyError):
            page.hbtn("nope", "", "")


class WebTest(unittest.TestCase):
    """Page files: [ui] dir first, then web/."""

    def test_override_and_fallback(self) -> None:
        ui = WS / "ui-copy"
        ui.mkdir(exist_ok=True)
        self.addCleanup(shutil.rmtree, ui)
        (ui / "links.js").write_text("// copy")
        with mock.patch.object(core, "WEB_DIRS", [ui, core.TOOLS / "web"]):
            self.assertEqual(page.web("links.js"), "// copy")
            self.assertIn("hooks.viz.repos", page.web("repos.js"))  # not in the copy: from web/
            self.assertEqual(page.web("nope.js"), "")
            t = float(core.web_build()) + 5
            os.utime(ui / "links.js", (t, t))
            self.assertEqual(core.web_build(), str(t))


class ShellTest(unittest.TestCase):
    """shell_html."""

    def setUp(self) -> None:
        for p in (
            mock.patch.object(core, "version", return_value="abc 2026-12-08"),
            mock.patch.dict(page.ICONS),
        ):
            p.start()
            self.addCleanup(p.stop)

    def test_page(self) -> None:
        html = page.shell_html()
        self.assertTrue(
            html.startswith("<!doctype html><html><head><meta charset=utf-8>")
        )
        self.assertIn(f"<title>{core.NAME}</title>", html)
        self.assertIn("<link rel=stylesheet href=/vendor/gridstack.min.css>", html)
        self.assertIn("<script src=/vendor/xterm.js></script>", html)
        self.assertIn(">abc 2026-12-08</button>", html)
        self.assertIn(f"let TOKEN = {json.dumps(core.TOKEN)};", html)
        self.assertIn(f"let ROOT = {json.dumps(str(WS))};", html)
        self.assertIn('let BASE = "";', html)
        self.assertIn('const B = ""; if (!B) return;', html)
        self.assertIn("var(--n", html)
        self.assertIn("calc(", html)
        self.assertIn(".i-up{", html)  # a glyph from an extension
        self.assertTrue(html.endswith("</script></body></html>"))

    def test_tabs(self) -> None:
        html = page.shell_html()
        tabs = re.findall(r"<button class='tab fixed([^']*)' data-id=(\S+) ", html)
        ids = [t[1] for t in tabs]
        self.assertEqual(ids[ids.index("dash") + 1 :][-1], "settings")
        self.assertLess(ids.index("dash"), ids.index("settings"))
        self.assertIn("active", {i: c for c, i in tabs}["dash"])
        self.assertIn("lastfixed", tabs[-1][0])
        self.assertEqual(sum("lastfixed" in c for c, _ in tabs), 1)
        self.assertIn(
            "<main id=dash class=board><div class=grid-stack></div></main>", html
        )
        self.assertIn("<main id=settings hidden>", html)

    def test_first_page_and_boards(self) -> None:
        first = types.SimpleNamespace(
            __name__="dash.ext.first",
            PAGE={
                "id": "pfirst",
                "icon": "zap",
                "label": "First",
                "html": "<p>f</p>",
                "first": True,
            },
            ICONS={"zap": "M0 0"},
        )
        bl = [
            {"id": "b1", "title": "One</script>", "panels": []},
            {"id": "b2", "title": "Two", "icon": "power", "panels": []},
        ]
        with (
            mock.patch.object(core, "EXTS", [*core.EXTS, first]),
            mock.patch.object(boards, "load", return_value=bl),
        ):
            html = page.shell_html()
        ids = re.findall(r"<button class='tab fixed[^']*' data-id=(\S+) ", html)
        self.assertEqual(ids[:3], ["pfirst", "b1", "b2"])
        self.assertIn("<path d='M0 0'/>", html)
        self.assertIn("One&lt;/script&gt;", html)
        self.assertIn('"One<\\/script>"', html)
        self.assertNotIn("One</script>", html)
        self.assertIn("<main id=b2 class=board hidden>", html)
        self.assertIn("<main id=b1 class=board>", html)
        self.assertIn("data-id=b1 title='One&lt;/script&gt;'", html)

    def test_base(self) -> None:
        html = page.shell_html("/ws-1")
        self.assertIn("<link rel=stylesheet href=/ws-1/vendor/gridstack.min.css>", html)
        self.assertIn("<script src=/ws-1/vendor/gridstack-all.js></script>", html)
        self.assertIn('const B = "/ws-1";', html)
        self.assertIn('let BASE = "/ws-1";', html)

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
        self.assertIn(f"let BOARDS = {json.dumps(boards.load())};", html)
        self.assertIn(f"let HUB = {core.hub.HUB_PORT};", html)
        help_rows = json.loads(re.search(r"let HELP = (\[.*?\]\]);", html)[1])
        self.assertIn(
            ["Search the tasks board or the knowledge base", "/", "/"], help_rows
        )


if __name__ == "__main__":
    unittest.main()
