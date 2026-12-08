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
        self.assertIn("hooks.settings", settings.JS)
        self.assertIn("main#settings", settings.CSS)
        self.assertIn(settings, core.EXTS)

    def test_rendered(self) -> None:
        from dash import page

        html = page.shell_html()
        self.assertIn("id=setpage", html)


if __name__ == "__main__":
    unittest.main()
