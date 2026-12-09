import unittest

import tests  # noqa: F401 (harness first)
from dash import core
from dash.ext import settings


class Page(unittest.TestCase):
    """The Settings tab definition."""

    def test_page(self) -> None:
        self.assertEqual(settings.PAGE["id"], "settings")
        self.assertEqual(settings.PAGE["label"], "Settings")
        self.assertIn("id=setpage", settings.PAGE["html"])
        from dash import page

        self.assertIn("hooks.settings", page.web("settings.js"))
        self.assertIn("main#settings", page.web("settings.css"))
        self.assertIn(settings, core.EXTS)

    def test_rendered(self) -> None:
        from dash import page

        html = page.shell_html()
        self.assertIn("id=setpage", html)


if __name__ == "__main__":
    unittest.main()
