import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from dash import boards, core
from tests import WS


def src(board: str = "", order: int = 50, **kw) -> core.Source:
    return core.Source("T", lambda o: {"o": o}, board=board, order=order, **kw)


def board(bid: str = "dash", panels: list | None = None) -> dict:
    return {
        "id": bid,
        "title": "T",
        "panels": [{"id": "p1", "src": "a.b"}] if panels is None else panels,
    }


class DefaultsTest(unittest.TestCase):
    """default_panels, defaults and catalog."""

    def setUp(self) -> None:
        p = mock.patch.dict(core.SOURCES, clear=True)
        p.start()
        self.addCleanup(p.stop)
        core.SOURCES.update(
            {
                "x.late": src("dash", order=90, w=6, h=3),
                "x.early": src("dash", order=10),
                "x.other": src("other"),
                "x.none": src(""),
            }
        )

    def test_default_panels(self) -> None:
        self.assertEqual(
            boards.default_panels("dash"),
            [
                {"id": "x-early", "src": "x.early", "w": 4, "h": 6, "opts": {}},
                {"id": "x-late", "src": "x.late", "w": 6, "h": 3, "opts": {}},
            ],
        )
        self.assertEqual(boards.default_panels("nope"), [])

    def test_defaults(self) -> None:
        d = boards.defaults()
        self.assertEqual(
            [(b["id"], b["title"], b["icon"]) for b in d],
            [("dash", "Dashboard", "layout")],
        )
        self.assertEqual([p["src"] for p in d[0]["panels"]], ["x.early", "x.late"])
        self.assertTrue(boards.valid(d))

    def test_catalog(self) -> None:
        core.SOURCES["y.z"] = core.Source(
            "Z",
            lambda o: {},
            viz="table",
            every=0,
            options={"n": 1},
            about="a",
            single=True,
        )
        c = boards.catalog()
        self.assertEqual(
            c["y.z"],
            {
                "title": "Z",
                "viz": "table",
                "w": 4,
                "h": 6,
                "every": 0,
                "options": {"n": 1},
                "about": "a",
                "single": True,
                "group": "y",
            },
        )
        self.assertEqual(set(c), {"x.late", "x.early", "x.other", "x.none", "y.z"})


class ValidTest(unittest.TestCase):
    """valid."""

    def test_good(self) -> None:
        self.assertTrue(boards.valid([board(), board("b-2_x", [])]))

    def test_bad(self) -> None:
        for b in (
            None,
            {},
            [],
            [1],
            [board("Dash")],
            [board("1a")],
            [board("a" * 42)],
            [board("a b")],
            [{"id": "a", "panels": []}],
            [{"id": "a", "title": "T", "panels": {}}],
            [board(panels=[1])],
            [board(panels=[{"id": "p"}])],
            [board(panels=[{"id": "P", "src": "a"}])],
            [board(panels=[{"id": "p", "src": 1}])],
            [board(), board()],
        ):
            self.assertFalse(boards.valid(b), b)

    def test_id_length(self) -> None:
        self.assertTrue(boards.valid([board("a" * 41)]))


class FileTest(unittest.TestCase):
    """load and save."""

    def setUp(self) -> None:
        d = Path(tempfile.mkdtemp(dir=WS))
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        self.file = d / "sub" / "boards.json"
        p = mock.patch.object(boards, "FILE", self.file)
        p.start()
        self.addCleanup(p.stop)

    def test_load_missing(self) -> None:
        self.assertEqual(boards.load(), boards.defaults())

    def test_load_renamed_source(self) -> None:
        self.file.parent.mkdir()
        self.file.write_text('{"boards": [{"id": "dash", "title": "D", "panels": [{"id": "claude-mcp", "src": "claude.mcp"}]}]}')
        self.assertEqual(boards.load()[0]["panels"][0], {"id": "claude-mcp", "src": "ai.mcp"})

    def test_load_bad(self) -> None:
        self.file.parent.mkdir()
        for text in (
            "{bad",
            "[]",
            '{"x": 1}',
            '{"boards": null}',
            '{"boards": [{"id": "A"}]}',
        ):
            self.file.write_text(text)
            self.assertEqual(boards.load(), boards.defaults(), text)

    def test_save_load(self) -> None:
        bl = [board(), board("two", [])]
        self.assertEqual(boards.save(bl), {})
        self.assertEqual(json.loads(self.file.read_text()), {"boards": bl})
        self.assertFalse(self.file.with_suffix(".tmp").exists())
        self.assertEqual(boards.load(), bl)

    def test_save_invalid(self) -> None:
        r = boards.save([board("BAD")])
        self.assertEqual(
            r["toast"],
            {"kind": "err", "title": "Boards not saved", "body": "unexpected shape"},
        )
        self.assertFalse(self.file.exists())

    def test_post_route(self) -> None:
        self.assertEqual(boards.POST["/boards/save"]({"boards": [board()]}), {})
        self.assertEqual(boards.POST["/boards/save"]({})["toast"]["kind"], "err")


class DataTest(unittest.TestCase):
    """data (GET /data)."""

    def setUp(self) -> None:
        for p in (
            mock.patch.dict(
                core.SOURCES,
                {"x.y": core.Source("T", lambda o: {"o": o}, options={"n": 1})},
            ),
            mock.patch.dict(core._data_cache, clear=True),
        ):
            p.start()
            self.addCleanup(p.stop)

    def test_data(self) -> None:
        self.assertEqual(
            boards.data({"src": ["x.y"], "opts": ['{"n": "3"}']}),
            {"o": {"n": 3, "fresh": False}},
        )
        self.assertEqual(
            boards.GET["/data"]({"src": ["x.y"], "opts": ['{"n": 4}'], "fresh": ["1"]}),
            {"o": {"n": 4, "fresh": True}},
        )

    def test_bad_opts(self) -> None:
        self.assertEqual(
            boards.data({"src": ["x.y"], "opts": ["{bad"]}),
            {"o": {"n": 1, "fresh": False}},
        )
        core._data_cache.clear()
        self.assertEqual(
            boards.data({"src": ["x.y"], "opts": ["[1]"]}),
            {"o": {"n": 1, "fresh": False}},
        )
        core._data_cache.clear()
        self.assertEqual(boards.data({"src": ["x.y"]}), {"o": {"n": 1, "fresh": False}})

    def test_no_src(self) -> None:
        self.assertEqual(boards.data({}), {"error": "unknown source "})


if __name__ == "__main__":
    unittest.main()
