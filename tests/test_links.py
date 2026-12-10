import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from dash.ext import links
from tests import WS  # (harness first)


class LinksTest(unittest.TestCase):
    """Links from the config and from the page (links.json in the store)."""

    def setUp(self) -> None:
        d = Path(tempfile.mkdtemp(dir=WS))
        self.addCleanup(shutil.rmtree, d)
        p = mock.patch.object(links, "store", return_value=str(d))
        p.start()
        self.addCleanup(p.stop)
        self.file = d / "links.json"

    def test_empty(self) -> None:
        with mock.patch.object(links, "LINKS", []):
            self.assertEqual(links.links(), {"items": [], "file": str(self.file)})

    def test_source(self) -> None:
        with mock.patch.object(links, "LINKS", [("a.ico", "A", "https://a.test", "n")]):
            d = links.SOURCES["links"].fn({})
        self.assertEqual(d["items"], [{"icon": "a.ico", "name": "A", "url": "https://a.test", "note": "n"}])

    def test_add_remove(self) -> None:
        with mock.patch.object(links, "LINKS", [("a.ico", "A", "https://a.test", "n")]):
            self.assertEqual(links.add({"url": "https://b.test/x", "note": "b"}), {})
            self.assertEqual(links.add({"name": "C", "url": "https://c.test"}), {})
            self.assertEqual(links.add({"url": "c.test"})["toast"]["kind"], "err")
            items = links.links()["items"]
            self.assertEqual([(x["name"], x.get("own")) for x in items], [("A", None), ("b.test", 0), ("C", 1)])
            self.assertEqual(links.remove({"own": 0}), {})
            self.assertEqual(links.remove({"own": 5})["toast"]["kind"], "err")
        self.assertEqual(json.loads(self.file.read_text())["items"], [{"name": "C", "url": "https://c.test", "note": ""}])
        self.file.write_text("bad")
        self.assertEqual(links.own(), [])
