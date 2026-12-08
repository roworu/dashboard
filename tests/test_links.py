import unittest
from unittest import mock

from dash.ext import links
from tests import WS  # noqa: F401  (harness first)


class LinksTest(unittest.TestCase):
    """Links block HTML and its source."""

    def test_empty(self) -> None:
        with mock.patch.object(links, "LINKS", []):
            self.assertEqual(links.links_html(), "<ul class=links></ul>")

    def test_rows_escaped(self) -> None:
        items = [("gh.ico", "Git<Hub>", "https://x.test/?a=1&b='2'", "note & more")]
        with mock.patch.object(links, "LINKS", items):
            out = links.links_html()
        self.assertIn("src=/vendor/icons/gh.ico", out)
        self.assertIn("Git&lt;Hub&gt;", out)
        self.assertIn("href='https://x.test/?a=1&amp;b=&#x27;2&#x27;'", out)
        self.assertIn("note &amp; more", out)

    def test_source(self) -> None:
        with mock.patch.object(links, "LINKS", [("", "A", "https://a.test", "")]):
            d = links.SOURCES["links"].fn({})
        self.assertIn("https://a.test", d["html"])
        self.assertEqual(links.SOURCES["links"].viz, "html")
