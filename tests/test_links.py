import unittest
from unittest import mock

from dash.ext import links
from tests import WS  # noqa: F401  (harness first)


class LinksTest(unittest.TestCase):
    """Links data and its source."""

    def test_empty(self) -> None:
        with mock.patch.object(links, "LINKS", []):
            self.assertEqual(links.links(), {"items": []})

    def test_source(self) -> None:
        with mock.patch.object(links, "LINKS", [("a.ico", "A", "https://a.test", "n")]):
            d = links.SOURCES["links"].fn({})
        self.assertEqual(d, {"items": [{"icon": "a.ico", "name": "A", "url": "https://a.test", "note": "n"}]})
        self.assertEqual(links.SOURCES["links"].viz, "links")
