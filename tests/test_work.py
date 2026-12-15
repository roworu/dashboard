import base64
import os
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from dash import core
from dash.ext import repos as repos_mod
from dash.ext import work
from tests import HOME, WS

T = "data/tasks"  # under the store folder; the tests make the project its own store folder
D = "data/docs"
R = "data/repos"


class Base(unittest.TestCase):
    """A fresh project per test (single mode), with work.py pointed at it."""

    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="work-", dir=WS))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        for name, val in {
            "TASKS": T,
            "DOCS": D,
            "REPO_DIR": R,
        }.items():
            p = mock.patch.object(work, name, val)
            p.start()
            self.addCleanup(p.stop)
        for d in (core.PROJECTS, core.HOMES):  # the project is its own store folder here: data paths stay in it
            p = mock.patch.dict(d, {"": self.root}, clear=True)
            p.start()
            self.addCleanup(p.stop)

    def write(self, rel: str, text: str = "") -> Path:
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        return p

    def repo(self, name: str) -> Path:
        p = self.root / "repos" / name
        (p / ".git").mkdir(parents=True)
        return p


class Scopes(Base):
    """scopes, item_scope, item_path, doc_dirs and doc_scope."""

    def test_workspace_only(self) -> None:
        self.assertEqual(work.scopes(), {"": T})

    def test_repos_and_repo_dirs(self) -> None:
        self.repo("b")
        (self.root / R / "a").mkdir(parents=True)
        (self.root / "repos" / "nogit").mkdir(parents=True)
        self.assertEqual(list(work.scopes()), ["", "a", "b"])
        self.assertEqual(work.scopes()["b"], f"{R}/b/tasks")
        self.assertEqual(
            work.doc_dirs(), {"": D, "a": f"{R}/a/docs", "b": f"{R}/b/docs"}
        )

    def test_item_scope(self) -> None:
        self.repo("r")
        self.assertEqual(work.item_scope(f"{T}/open/x.md"), "")
        self.assertEqual(work.item_scope(f"{R}/r/tasks/done/x.md"), "r")
        self.assertIsNone(work.item_scope(f"{T}/other/x.md"))
        self.assertIsNone(work.item_scope("elsewhere/open/x.md"))
        self.assertIsNone(work.item_scope(""))
        self.assertIsNone(work.item_scope(None))

    def test_item_path(self) -> None:
        self.write(f"{T}/open/a.md", "# A")
        self.write(f"{D}/p.md", "# P")
        self.write(f"{D}/f.txt", "x")
        self.assertEqual(work.item_path(f"{T}/open/a.md"), self.root / T / "open/a.md")
        self.assertEqual(work.item_path(f"{D}/p.md"), self.root / D / "p.md")
        self.assertIsNone(work.item_path(f"{D}/f.txt"))
        self.assertIsNone(work.item_path(f"{T}/open/missing.md"))
        self.assertIsNone(work.item_path("../x/open/a.md"))

    def test_doc_scope(self) -> None:
        self.repo("r")
        self.assertEqual(work.doc_scope(f"{D}/a.md"), "")
        self.assertEqual(work.doc_scope(f"{D}/sub/a.pdf"), "")
        self.assertEqual(work.doc_scope(f"{R}/r/docs/a.md"), "r")
        for bad in (
            "",
            "/etc/passwd",
            f"{D}/../x.md",
            f"{D}/.hidden.md",
            f"{D}/.git/x",
            "other/a.md",
            D,
        ):
            self.assertIsNone(work.doc_scope(bad), bad)


class PageMeta(Base):
    """page_meta parses frontmatter, title, summary, tags and links."""

    def test_full(self) -> None:
        text = (
            "---\ntags: [a, b ,]\ncreated: x\nempty:\n---\n# Title\n\n- list\nThe summary.\n"
            "See [[other]], [[p#sec]], [[q|label]] and [x](y.md#h).\n```\n[[incode]]\n```\n`[[tick]]`\n"
        )
        m = work.page_meta(text)
        self.assertEqual(m["title"], "Title")
        self.assertEqual(m["summary"], "The summary.")
        self.assertEqual(m["tags"], ["a", "b"])
        self.assertEqual(m["links"], ["other", "p", "q", "y.md"])
        self.assertIn("the summary.", m["text"])

    def test_plain(self) -> None:
        m = work.page_meta("just text")
        self.assertEqual(
            (m["title"], m["summary"], m["tags"], m["links"]), ("", "just text", [], [])
        )

    def test_empty_and_unclosed(self) -> None:
        self.assertEqual(work.page_meta("")["title"], "")
        m = work.page_meta("---\ntags: [x]\n# T\n")  # no closing ---: read as frontmatter (as tasks), whole text is body
        self.assertEqual((m["tags"], m["title"]), (["x"], "T"))

    def test_long_summary_and_big_text(self) -> None:
        m = work.page_meta("a" * 300)
        self.assertEqual(len(m["summary"]), 200)
        self.assertEqual(work.page_meta("x" * 300_001)["text"], "")

    def test_secret_lines_left_out_of_text(self) -> None:
        self.assertNotIn(
            "hunter2", work.page_meta("ok\npassword: hunter22222\n")["text"]
        )


class Docs(Base):
    """docs_json, page_new, doc_view, doc_file, doc_upload, doc_remove and doc_target."""

    def test_docs_json(self) -> None:
        self.repo("r")
        self.write(f"{D}/a.md", "# A\n\nsum\n")
        self.write(f"{D}/sub/b.pdf", "pdf")
        self.write(f"{D}/.hidden", "x")
        self.write(f"{R}/r/docs/c.TXT", "c")
        out = {d["path"]: d for d in work.docs_json()}
        self.assertEqual(set(out), {f"{D}/a.md", f"{D}/sub/b.pdf", f"{R}/r/docs/c.TXT"})
        a = out[f"{D}/a.md"]
        self.assertEqual(
            (a["scope"], a["name"], a["ext"], a["title"], a["size"]),
            ("", "a.md", ".md", "A", 9),
        )
        self.assertEqual(out[f"{D}/sub/b.pdf"]["name"], "sub/b.pdf")
        self.assertNotIn("title", out[f"{D}/sub/b.pdf"])
        self.assertEqual(out[f"{R}/r/docs/c.TXT"]["ext"], ".txt")

    def test_docs_json_empty(self) -> None:
        self.assertEqual(work.docs_json(), [])

    def test_page_new(self) -> None:
        r = work.page_new("", "  My Page! ")
        self.assertEqual(r, {"docs": True, "open": f"{D}/my-page.md", "edit": True})
        text = (self.root / D / "my-page.md").read_text()
        self.assertIn("# My Page!\n", text)
        self.assertTrue(text.startswith("---\ntags: []\ncreated: "))
        self.assertEqual(work.page_new("", "my page")["toast"]["kind"], "err")  # exists

    def test_page_new_bad(self) -> None:
        self.assertEqual(work.page_new("nope", "x")["toast"]["kind"], "err")
        self.assertEqual(work.page_new("", "!!!")["toast"]["kind"], "err")

    def test_page_new_slug_cut(self) -> None:
        self.assertEqual(work.page_new("", "a" * 80)["open"], f"{D}/{'a' * 60}.md")

    def test_view_md(self) -> None:
        self.write(f"{D}/a.md", "---\ntags: [x]\n---\n# T\n## Sub\n- [ ] one\n")
        v = work.doc_view(f"{D}/a.md")
        self.assertTrue(v["editable"])
        self.assertNotIn("tags", v["html"])
        self.assertIn("<h4>Sub</h4>", v["html"])
        self.assertIn("data-md-line=5", v["html"])  # line numbers kept after frontmatter

    def test_view_md_no_frontmatter_and_secret(self) -> None:
        self.write(f"{D}/a.md", "# T\ntoken: abcdefghij\n")
        v = work.doc_view(f"{D}/a.md")
        self.assertFalse(v["editable"])
        self.assertIn("line hidden", v["html"])

    def test_view_csv_tsv(self) -> None:
        self.write(f"{D}/a.csv", "a,b\n1,2\n")
        self.assertEqual(
            work.doc_view(f"{D}/a.csv"), {"table": [["a", "b"], ["1", "2"]], "more": 0}
        )
        self.write(f"{D}/a.tsv", "a\tb\n")
        self.assertEqual(work.doc_view(f"{D}/a.tsv")["table"], [["a", "b"]])
        self.write(f"{D}/big.csv", "".join(f"{i}\n" for i in range(600)))
        v = work.doc_view(f"{D}/big.csv")
        self.assertEqual((len(v["table"]), v["more"]), (501, 599))

    def test_view_empty_csv_is_text(self) -> None:
        self.write(f"{D}/e.csv", "")
        self.assertEqual(work.doc_view(f"{D}/e.csv"), {"text": "", "editable": False})

    def test_view_text(self) -> None:
        self.write(f"{D}/a.py", "print(1)\n")
        self.assertEqual(
            work.doc_view(f"{D}/a.py"), {"text": "print(1)\n", "editable": False}
        )

    def test_view_embed(self) -> None:
        self.write(f"{D}/a.pdf", "x")
        self.write(f"{D}/a.png", "x")
        self.write(f"{D}/a.bin", "x")
        self.assertEqual(work.doc_view(f"{D}/a.pdf"), {"embed": "pdf"})
        self.assertEqual(work.doc_view(f"{D}/a.png"), {"embed": "image"})
        self.assertEqual(work.doc_view(f"{D}/a.bin"), {"embed": "file"})

    def test_view_big_text_is_file(self) -> None:
        p = self.write(f"{D}/big.txt")
        with p.open("wb") as f:
            f.truncate(2 * 2**20)
        self.assertEqual(work.doc_view(f"{D}/big.txt"), {"embed": "file"})

    def test_view_unknown(self) -> None:
        self.assertIn("error", work.doc_view(f"{D}/missing.md"))
        self.assertIn("error", work.doc_view("../etc/passwd"))

    def test_file(self) -> None:
        self.write(f"{D}/a.png", "png")
        self.write(f"{D}/a.zzz", "z")
        self.assertEqual(work.doc_file(f"{D}/a.png"), (b"png", "image/png"))
        self.assertEqual(
            work.doc_file(f"{D}/a.zzz"), (b"z", "application/octet-stream")
        )
        self.assertEqual(work.doc_file(f"{D}/../../x"), (b"not found", "text/plain"))
        self.assertEqual(work.doc_file(f"{D}/missing"), (b"not found", "text/plain"))
        for name in ("a.htm", "a.xhtml"):  # a page that runs here could read the token
            self.write(f"{D}/{name}", "<script>")
            self.assertEqual(work.doc_file(f"{D}/{name}")[1], "text/plain")

    def test_upload(self) -> None:
        b = base64.b64encode(b"hi").decode()
        r = work.doc_upload("", "C:\\x\\a.txt", b)
        self.assertEqual(
            (r["toast"]["kind"], r["open"], r["docs"]), ("ok", f"{D}/a.txt", True)
        )
        self.assertEqual((self.root / D / "a.txt").read_bytes(), b"hi")
        self.assertEqual(work.doc_upload("", "a.txt", b)["open"], f"{D}/a-2.txt")
        self.assertEqual(work.doc_upload("", "../a.txt", b)["open"], f"{D}/a-3.txt")

    def test_upload_refused(self) -> None:
        b = base64.b64encode(b"hi").decode()
        for scope, name in (("nope", "a.txt"), ("", ""), ("", ".env"), ("", "  ")):
            self.assertEqual(
                work.doc_upload(scope, name, b)["toast"]["kind"], "err", name
            )
        with mock.patch.object(work, "MAX_UPLOAD", 1):
            self.assertIn("over", work.doc_upload("", "a.txt", b)["toast"]["body"])

    def test_remove_deletes_without_trash(self) -> None:
        self.write(f"{D}/a.md", "x")
        r = work.doc_remove(f"{D}/a.md")
        self.assertEqual((r["toast"]["kind"], r["toast"]["body"]), ("ok", ""))
        self.assertFalse((self.root / D / "a.md").exists())

    def test_remove_to_trash(self) -> None:
        trash = HOME / ".Trash"
        trash.mkdir()
        self.addCleanup(shutil.rmtree, trash)
        self.write(f"{D}/a.md", "1")
        work.doc_remove(f"{D}/a.md")
        self.write(f"{D}/a.md", "2")
        r = work.doc_remove(f"{D}/a.md")
        self.assertEqual(r["toast"]["body"], "Moved to the Trash.")
        self.assertEqual((trash / "a.md").read_text(), "1")
        self.assertEqual(len(list(trash.glob("a *.md"))), 1)

    def test_remove_unknown(self) -> None:
        self.assertEqual(work.doc_remove(f"{D}/missing.md")["toast"]["kind"], "err")
        self.assertEqual(work.doc_remove("x/../../a")["toast"]["kind"], "err")

    def test_target_workspace(self) -> None:
        self.write(f"{D}/page.md", "x")
        t = work.doc_target(f"{D}/page.md")
        self.assertEqual((t.cwd, t.title), (self.root, "page"))
        self.assertIn(f"`{self.root / D}/page.md`", t.prompt)

    def test_target_repo(self) -> None:
        r = self.repo("r")
        self.write(f"{R}/r/docs/p.md", "x")
        t = work.doc_target(f"{R}/r/docs/p.md")
        self.assertEqual(t.cwd, r)
        self.assertIn(str(self.root / R / "r/docs/p.md"), t.prompt)

    def test_target_unknown(self) -> None:
        (self.root / R / "gone").mkdir(parents=True)  # a repo folder without a clone
        self.write(f"{R}/gone/docs/p.md", "x")
        for name in (f"{D}/missing.md", "x.md", f"{R}/gone/docs/p.md"):
            with self.assertRaises(ValueError):
                work.doc_target(name)


class Items(Base):
    """parse_item, items_json and the task actions."""

    def test_parse_full(self) -> None:
        p = self.write(
            f"{T}/open/2026-01-02_x.md",
            "---\ntags: [a]\nstatus: doing\ncreated: c\nedited: e\n---\n# Title\n- [x] a\n- [ ] b\n"
            "## Next steps\n- go\n## Other\ntext\n",
        )
        d = work.parse_item(p)
        self.assertEqual(
            {
                k: d[k]
                for k in (
                    "path",
                    "scope",
                    "status",
                    "state",
                    "title",
                    "created",
                    "edited",
                    "tags",
                    "done",
                    "total",
                )
            },
            {
                "path": f"{T}/open/2026-01-02_x.md",
                "scope": "",
                "status": "open",
                "state": "doing",
                "title": "Title",
                "created": "c",
                "edited": "e",
                "tags": ["a"],
                "done": 1,
                "total": 2,
            },
        )
        self.assertEqual(d["step"], "b")  # the first open step
        self.assertTrue(d["editable"])
        self.assertTrue(d["text"].startswith("title "))

    def test_parse_meta_line_without_value(self) -> None:
        p = self.write(f"{T}/open/2026-01-03_x.md", "---\nnotes\nstatus: doing\n---\n# X\n")
        d = work.parse_item(p)
        self.assertEqual((d["title"], d["state"]), ("X", "doing"))

    def test_parse_defaults(self) -> None:
        p = self.write(
            f"{T}/open/2026-01-02_my-task.md", "- [ ] a\n## next steps\n- last\n"
        )
        d = work.parse_item(p)
        self.assertEqual(
            (d["title"], d["state"], d["created"], d["tags"]),
            ("my task", "todo", "", []),
        )
        self.assertRegex(d["edited"], r"^\d{4}-\d\d-\d\d \d\d:\d\d$")

    def test_parse_states(self) -> None:
        bad = self.write(f"{T}/open/a.md", "---\nstatus: weird\n---\n")
        done = self.write(f"{T}/done/b.md", "---\nstatus: doing\n---\n")
        unclosed = self.write(f"{T}/open/c.md", "---\nstatus: doing\n")
        self.assertEqual(work.parse_item(bad)["state"], "todo")
        self.assertEqual(work.parse_item(done)["state"], "done")
        self.assertEqual(
            work.parse_item(unclosed)["state"], "doing"
        )  # unclosed frontmatter still read

    def test_parse_secret(self) -> None:
        p = self.write(f"{T}/open/a.md", "password: hunter22222\n")
        d = work.parse_item(p)
        self.assertFalse(d["editable"])
        self.assertNotIn("hunter", d["text"])

    def test_items_json(self) -> None:
        self.repo("r")
        self.write(f"{T}/open/b.md", "# B")
        self.write(f"{T}/open/a.md", "# A")
        self.write(f"{T}/done/c.md", "# C")
        self.write(f"{R}/r/tasks/open/d.md", "# D")
        self.write(f"{T}/open/note.txt", "x")
        self.assertEqual([i["title"] for i in work.items_json()], ["A", "B", "C", "D"])
        self.assertEqual(work.check, work.items_json)

    def test_touch_edited(self) -> None:
        self.assertEqual(work.touch_edited("no meta"), "no meta")
        out = work.touch_edited("---\nedited: old\n---\nedited: body\n")
        self.assertRegex(
            out, r"^---\nedited: \d{4}-\d\d-\d\d \d\d:\d\d\n---\nedited: body\n$"
        )
        self.assertEqual(work.touch_edited("---\na: b\n---\n"), "---\na: b\n---\n")

    def test_check(self) -> None:
        p = self.write(f"{T}/open/a.md", "---\nedited: old\n---\n- [ ] a\r\n- [X] b\n")
        rel = f"{T}/open/a.md"
        self.assertEqual(work.item_check(rel, 3, True), {"items": True})
        self.assertIn("- [x] a\n", p.read_text())  # read_text turns CRLF into LF
        self.assertNotIn("edited: old", p.read_text())
        work.item_check(rel, 4, False)
        self.assertIn("- [ ] b\n", p.read_text())

    def test_check_stale(self) -> None:
        self.write(f"{T}/open/a.md", "- [x] a\ntext\n")
        rel = f"{T}/open/a.md"
        for line, on in ((0, True), (1, True), (9, True), (-1, True)):
            r = work.item_check(rel, line, on)
            self.assertEqual(
                (r["toast"]["title"], r["items"]), ("File changed on disk", True)
            )
        self.assertEqual(
            work.item_check(f"{T}/open/x.md", 0, True)["toast"]["kind"], "err"
        )

    def test_raw(self) -> None:
        p = self.write(f"{T}/open/a.md", "# A\n")
        r = work.item_raw(f"{T}/open/a.md")
        self.assertEqual((r["text"], r["mtime"]), ("# A\n", p.stat().st_mtime))
        self.write(f"{T}/open/s.md", "api_key = abcdefgh\n")
        self.assertEqual(
            work.item_raw(f"{T}/open/s.md")["toast"]["title"], "Not editable here"
        )
        self.assertEqual(work.item_raw("x")["toast"]["kind"], "err")

    def test_save(self) -> None:
        p = self.write(f"{T}/open/a.md", "old")
        rel = f"{T}/open/a.md"
        r = work.item_save(rel, "---\nedited: x\n---\nnew", p.stat().st_mtime)
        self.assertEqual((r["toast"]["kind"], r["items"]), ("ok", True))
        self.assertTrue(p.read_text().endswith("new"))
        self.assertNotIn("edited: x", p.read_text())
        self.assertEqual(work.item_save(rel, "lost", 1.0)["toast"]["kind"], "err")
        self.assertTrue(p.read_text().endswith("new"))
        self.assertEqual(work.item_save("x", "", 0)["toast"]["kind"], "err")

    def test_save_page(self) -> None:
        p = self.write(f"{D}/a.md", "x")
        work.item_save(f"{D}/a.md", "y", p.stat().st_mtime)
        self.assertEqual(p.read_text(), "y")

    def test_move_and_fix_links(self) -> None:
        old, new = f"{T}/open/a.md", f"{T}/done/a.md"
        self.write(old, "# A")
        top = self.write("NOTES.md", f"see {old}")
        doc = self.write(f"{D}/p.md", f"[[x]] {old}")
        other = self.write("docs/q.md", f"{old}")
        skip = Path(tempfile.mkdtemp(dir=WS)) / "r.md"  # outside the store folder
        self.addCleanup(shutil.rmtree, skip.parent)
        skip.write_text(old)
        r = work.item_move(old)
        self.assertEqual(
            (r["toast"]["title"], r["toast"]["body"]),
            ("Moved to done: a.md", "Links fixed in 3 file(s)."),
        )
        self.assertTrue((self.root / new).is_file())
        for f in (top, doc, other):
            self.assertIn(new, f.read_text())
        self.assertIn(old, skip.read_text())
        self.assertEqual(work.item_move(new)["toast"]["title"], "Moved to open: a.md")

    def test_move_errors(self) -> None:
        self.write(f"{T}/open/a.md", "1")
        self.write(f"{T}/done/a.md", "2")
        self.assertIn(
            "already exists", work.item_move(f"{T}/open/a.md")["toast"]["title"]
        )
        self.assertEqual(work.item_move("nope")["toast"]["kind"], "err")
        self.assertEqual(work.item_move(f"{D}/a.md")["toast"]["kind"], "err")  # a page is no task

    def test_move_in_repo_named_done(self) -> None:
        self.repo("done")
        rel = f"{R}/done/tasks/open/a.md"
        self.write(rel, "# A")
        r = work.item_status(rel, "done")
        self.assertEqual(r["moved"]["path"], f"{R}/done/tasks/done/a.md")
        r = work.item_status(r["moved"]["path"], "todo")
        self.assertEqual(r["moved"]["path"], rel)  # not repos/open/tasks/open
        self.assertTrue((self.root / rel).is_file())

    def test_set_meta_adds_frontmatter(self) -> None:
        self.assertEqual(
            work.set_meta("body", "status", "doing"), "---\nstatus: doing\n---\nbody"
        )

    def test_set_meta(self) -> None:
        self.assertEqual(
            work.set_meta("---\nstatus: a\nx: y\n---\nb", "status", "c"),
            "---\nx: y\nstatus: c\n---\nb",
        )
        self.assertEqual(
            work.set_meta("---\nstatus: a\nx: y\n---\nb", "status", ""),
            "---\nx: y\n---\nb",
        )

    def test_status_columns(self) -> None:
        rel = f"{T}/open/a.md"
        p = self.write(rel, "---\ntags: []\n---\n# A\n")
        r = work.item_status(rel, "doing")
        self.assertEqual(
            r, {"items": True, "moved": {"path": rel, "from": "todo", "to": "doing"}}
        )
        self.assertIn("status: doing", p.read_text())
        r = work.item_status(rel, "done")
        done = f"{T}/done/a.md"
        self.assertEqual(r["moved"], {"path": done, "from": "doing", "to": "done"})
        self.assertNotIn("status:", (self.root / done).read_text())
        r = work.item_status(done, "backlog")
        self.assertEqual(r["moved"], {"path": rel, "from": "done", "to": "backlog"})
        self.assertIn("status: backlog", p.read_text())

    def test_status_without_frontmatter(self) -> None:
        rel = f"{T}/open/a.md"
        p = self.write(rel, "# A\n")
        work.item_status(rel, "doing")
        self.assertEqual(work.parse_item(p)["state"], "doing")

    def test_status_errors(self) -> None:
        rel = f"{T}/open/a.md"
        self.write(rel, "x")
        self.write(f"{D}/p.md", "x")
        self.assertEqual(work.item_status(rel, "nope")["toast"]["kind"], "err")
        self.assertEqual(work.item_status("missing", "todo")["toast"]["kind"], "err")
        self.write(f"{T}/done/a.md", "x")
        self.assertIn("already exists", work.item_status(rel, "done")["toast"]["title"])

    def test_status_on_page(self) -> None:
        self.write(f"{D}/p.md", "x")
        self.assertEqual(work.item_status(f"{D}/p.md", "todo")["toast"]["kind"], "err")

    def test_new(self) -> None:
        day = time.strftime("%Y-%m-%d")
        r = work.item_new(" Do It! ", "", "doing")
        rel = f"{T}/open/{day}_do-it.md"
        self.assertEqual(r, {"items": True, "open": rel, "edit": True})
        text = (self.root / rel).read_text()
        self.assertIn("status: doing\n", text)
        self.assertTrue(text.endswith("# Do It!\n\n- [ ] \n"))
        self.assertIn(
            "already exists", work.item_new("do it")["toast"]["title"]
        )

    def test_new_numbers_unique(self) -> None:
        self.write(f"{T}/open/old.md", "# no frontmatter\nid: 500\n")  # a body line is no number
        ts = [threading.Thread(target=work.item_new, args=(f"t{i}",)) for i in range(8)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertEqual(sorted(work.task_ids("")), list(range(1, 9)))

    def test_new_defaults(self) -> None:
        self.repo("r")
        r = work.item_new("!!", "r", "done")
        self.assertTrue(r["open"].startswith(f"{R}/r/tasks/open/"))
        self.assertTrue(r["open"].endswith("_untitled.md"))
        self.assertNotIn("status:", (self.root / r["open"]).read_text())
        self.assertIn(
            "unknown repo", work.item_new("x", "nope")["toast"]["title"]
        )


class Targets(Base):
    """task_target makes agent targets for tasks."""

    def test_workspace(self) -> None:
        self.write(f"{T}/done/2026-01-02_fix-it.md", "x")
        t = work.TARGETS["task"]("2026-01-02_fix-it.md")
        self.assertEqual((t.cwd, t.title), (self.root, "fix-it"))
        self.assertIn(f"`{self.root / T}/done/2026-01-02_fix-it.md`", t.prompt)

    def test_repo(self) -> None:
        r = self.repo("r")
        self.write(f"{R}/r/tasks/open/a.md", "x")
        t = work.TARGETS["task"]("r/a.md")
        self.assertEqual(t.cwd, r)
        self.assertIn(str(self.root / R / "r/tasks/open/a.md"), t.prompt)

    def test_unknown(self) -> None:
        self.write(f"{T}/open/a.md", "x")
        (self.root / R / "gone/tasks/open").mkdir(parents=True)
        (self.root / R / "gone/tasks/open/a.md").write_text("x")
        for name in ("missing.md", "nope/a.md", "a/b/a.md", "", "gone/a.md"):
            with self.assertRaises(ValueError, msg=name):
                work.TARGETS["task"](name)


class MultiProject(unittest.TestCase):
    """Two open projects: paths are "<slug>/...", scopes cover both, task numbers are per project."""

    def setUp(self) -> None:
        base = Path(tempfile.mkdtemp(prefix="multi-", dir=WS))
        self.addCleanup(shutil.rmtree, base, ignore_errors=True)
        self.a, self.b = base / "a", base / "b"
        (self.a / "repos" / "r" / ".git").mkdir(parents=True)
        self.b.mkdir()
        for name, val in {"TASKS": T, "DOCS": D, "REPO_DIR": R}.items():
            p = mock.patch.object(work, name, val)
            p.start()
            self.addCleanup(p.stop)
        self.ha, self.hb = base / "store" / "a", base / "store" / "b"  # their store folders
        for d, v in ((core.PROJECTS, {"a": self.a, "b": self.b}), (core.HOMES, {"a": self.ha, "b": self.hb})):
            p = mock.patch.dict(d, v, clear=True)
            p.start()
            self.addCleanup(p.stop)

    def test_scopes_items_ids(self) -> None:
        self.assertEqual(work.scopes(), {"a": f"a/{T}", "a/r": f"a/{R}/r/tasks", "b": f"b/{T}"})
        self.assertEqual(work.doc_dirs()["a/r"], f"a/{R}/r/docs")
        ra, rr, rb = work.item_new("one", "a"), work.item_new("two", "a/r"), work.item_new("three", "b")
        day = time.strftime("%Y-%m-%d")
        self.assertEqual(ra["open"], f"a/{T}/open/{day}_one.md")
        self.assertEqual(rr["open"], f"a/{R}/r/tasks/open/{day}_two.md")
        self.assertTrue((self.hb / T / "open" / f"{day}_three.md").is_file())
        items = {i["path"]: i for i in work.items_json()}
        self.assertEqual(set(items), {ra["open"], rr["open"], rb["open"]})
        self.assertEqual([items[x["open"]]["scope"] for x in (ra, rr, rb)], ["a", "a/r", "b"])
        self.assertEqual([items[x["open"]]["id"] for x in (ra, rr, rb)], [1, 2, 1])  # numbers per project
        self.assertEqual(sorted(work.task_ids("a")), [1, 2])

    def test_targets(self) -> None:
        day = time.strftime("%Y-%m-%d")
        work.item_new("one", "a")
        work.item_new("two", "a/r")
        t = work.TARGETS["task"](f"a/{day}_one.md")
        self.assertEqual(t.cwd, self.a)
        self.assertIn(f"`{self.ha / T}/open/{day}_one.md`", t.prompt)  # the full path: it is not in the project
        t = work.TARGETS["task"](f"a/r/{day}_two.md")
        self.assertEqual(t.cwd, self.a / "repos" / "r")
        self.assertIn(str(self.ha / R / "r/tasks/open" / f"{day}_two.md"), t.prompt)
        work.page_new("b", "Note")
        d = work.TARGETS["doc"](f"b/{D}/note.md")
        self.assertEqual(d.cwd, self.b)
        self.assertIn(f"`{self.hb / D}/note.md`", d.prompt)
        with self.assertRaises(ValueError):
            work.TARGETS["task"](f"c/{day}_one.md")


class Rules(Base):
    """The main prompt, each project's notes below it, and the prompts edited in Settings."""

    def setUp(self) -> None:
        super().setUp()
        self.home = Path(tempfile.mkdtemp(dir=WS))
        self.addCleanup(shutil.rmtree, self.home)
        p = mock.patch.dict(core.HOMES, {"": self.home})
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(core, "SAVED", self.home / "store.json")
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(core, "STORE", str(self.home / "store"))
        p.start()
        self.addCleanup(p.stop)

    def test_main_prompt(self) -> None:
        text = work.main_prompt("")
        self.assertIn(f"# {self.root.name} project", text)
        self.assertIn("a git repo in this folder", text)
        self.assertIn(str(self.home), text)
        self.assertNotIn("$repos", text)

    def test_repos_dir(self) -> None:
        (self.root / "repos").mkdir()
        with mock.patch.dict(core.CFG, {"repos": {}}):
            self.assertIn("`repos/`", work.main_prompt(""))

    def test_prompt_edit(self) -> None:
        default = core.prompt("task.md", path="x.md")
        own = self.home / "store" / "prompts" / "task.md"
        self.assertTrue(own.is_file())  # the default, copied into the store
        info = next(x for x in work.prompts_info()["prompts"] if x["name"] == "task.md")
        self.assertEqual((info["file"], info["custom"]), (str(own), False))
        r = work.prompt_save({"name": "task.md", "text": "Go on with $path."})
        self.assertEqual(r["toast"]["kind"], "ok")
        self.assertEqual(core.prompt("task.md", path="x.md"), "Go on with x.md.")
        self.assertTrue(next(x for x in work.prompts_info()["prompts"] if x["name"] == "task.md")["custom"])
        work.prompt_save({"name": "task.md", "text": ""})
        self.assertEqual(core.prompt("task.md", path="x.md"), default)
        self.assertEqual(own.read_text(), (core.PROMPTS_DIR / "task.md").read_text())
        self.assertEqual(work.prompt_save({"name": "nope.md", "text": "x"})["toast"]["kind"], "err")

    def test_notes(self) -> None:
        state = Path(tempfile.mkdtemp(dir=WS))
        self.addCleanup(shutil.rmtree, state)
        with mock.patch.object(core, "STATE_DIR", state):
            p = work.agent_rules("")  # no notes: the main prompt only
            self.assertEqual(p, state / "agent-prompts" / f"{core.ident('')}.md")
            self.assertEqual(p.read_text(), work.main_prompt(""))
            self.assertEqual(work.prompts_info()["projects"][0]["text"], "")
            work.notes_save({"slug": "", "text": "We use Jira X.\n"})
            self.assertEqual((self.home / "agent-notes.md").read_text(), "We use Jira X.\n")
            self.assertEqual(work.prompts_info()["projects"][0]["text"], "We use Jira X.\n")
            self.assertTrue(work.agent_rules("").read_text().endswith("\n## Notes for this project\n\nWe use Jira X.\n"))
            work.notes_save({"slug": "", "text": " "})
            self.assertFalse((self.home / "agent-notes.md").exists())
            self.assertEqual(work.agent_rules("").read_text(), work.main_prompt(""))
        self.assertFalse(any(self.root.rglob("*.md")))  # nothing in the project
        self.assertEqual(work.notes_save({"slug": "zz", "text": ""})["toast"]["kind"], "err")

    def test_prompt_follows_default(self) -> None:
        own = core.prompt_file("doc.md")
        with mock.patch.object(core, "PROMPTS_DIR", self.home / "defaults"):
            (self.home / "defaults").mkdir()
            (self.home / "defaults" / "doc.md").write_text("new default")
            self.assertEqual(core.prompt_file("doc.md").read_text(), "new default")  # not edited: follows it
            own.write_text("mine")
            (self.home / "defaults" / "doc.md").write_text("newer default")
            self.assertEqual(core.prompt_file("doc.md").read_text(), "mine")  # edited: kept


class Store(Base):
    """store_home finds a project's store folder; take_old moves an old .dashboard folder there; save_store moves it."""

    def setUp(self) -> None:
        super().setUp()
        self.store = self.root / "store"
        for name, val in {"STORE": str(self.store), "SAVED": self.root / "state" / "store.json", "HOST": "me"}.items():
            p = mock.patch.object(core, name, val)
            p.start()
            self.addCleanup(p.stop)
        core.HOMES.clear()
        self.home = self.store / core.slug_of(self.root)

    def mark(self, text: str, name: str = "") -> None:
        name = name or core.slug_of(self.root)
        (self.store / name).mkdir(parents=True)
        (self.store / name / ".workspace").write_text(text)

    def test_home(self) -> None:
        h = core.store_home(self.root)
        self.assertEqual(h, self.home)
        self.assertEqual((h / ".workspace").read_text(), f"me {self.root}\n")
        self.assertEqual(core.store_home(self.root), h)
        self.assertEqual(core.path(f"{T}/open/a.md"), h / T / "open/a.md")
        self.assertEqual(core.rel(h / T / "open/a.md"), f"{T}/open/a.md")

    def test_home_other_machine(self) -> None:
        self.mark("work /home/x/github\n")
        self.assertEqual(core.store_home(self.root), self.home)
        self.assertEqual((self.home / ".workspace").read_text(), f"work /home/x/github\nme {self.root}\n")

    def test_home_taken_here(self) -> None:
        self.mark("work /a\nme /other\n")
        self.assertEqual(core.store_home(self.root), self.store / f"{core.slug_of(self.root)}-2")

    def test_no_store(self) -> None:
        with mock.patch.object(core, "STORE", ""):
            self.assertEqual(core.store(), str(core.CONFIG_DIR / "store"))

    def test_saved_over_config(self) -> None:
        self.assertEqual(core.store(), str(self.store))
        self.assertEqual(work.save_store({"store": str(self.root / "s2")})["toast"]["kind"], "ok")
        self.assertEqual(core.store(), str(self.root / "s2"))
        self.assertEqual(work.store_info()["store"], str(self.root / "s2"))
        work.save_store({"store": " "})
        self.assertEqual(core.store(), str(self.store))
        self.assertFalse(core.SAVED.exists())

    def test_save_relative(self) -> None:
        self.assertEqual(work.save_store({"store": "notes"})["toast"]["kind"], "err")
        self.assertFalse(core.SAVED.exists())

    def test_move(self) -> None:
        core.path(f"{T}/open").mkdir(parents=True)
        core.path(f"{T}/open/a.md").write_text("a")
        work.save_store({"store": str(self.root / "s2")})
        new = self.root / "s2" / core.slug_of(self.root)
        self.assertEqual(core.path(f"{T}/open/a.md"), new / T / "open/a.md")
        self.assertEqual((new / T / "open/a.md").read_text(), "a")
        self.assertFalse((self.home / T).exists())
        self.assertEqual(work.store_info()["homes"][""], str(new))

    def test_move_target_exists(self) -> None:
        core.path(f"{T}/open").mkdir(parents=True)
        core.path(f"{T}/open/a.md").write_text("here")
        new = self.root / "s2" / core.slug_of(self.root)
        (new / T / "open").mkdir(parents=True)
        (new / T / "open/b.md").write_text("synced")
        with mock.patch("builtins.print"):
            work.save_store({"store": str(self.root / "s2")})
        self.assertTrue(core.path(f"{T}/open/b.md").is_file())
        self.assertEqual((self.home / T / "open/a.md").read_text(), "here")

    def test_take_old_links(self) -> None:
        (self.home / T / "open").mkdir(parents=True)
        (self.root / ".dashboard").mkdir()
        os.symlink(self.home / T, self.root / ".dashboard/tasks")
        os.symlink(self.root / "gone", self.root / ".dashboard/docs")
        work.take_old("")
        self.assertFalse((self.root / ".dashboard").exists())
        self.assertTrue((self.home / T / "open").is_dir())

    def test_take_old_link_other_store(self) -> None:
        other = self.root / "old" / "x" / "docs"
        other.mkdir(parents=True)
        (other / "p.md").write_text("p")
        (self.root / ".dashboard").mkdir()
        os.symlink(other, self.root / ".dashboard/docs")
        work.take_old("")
        self.assertEqual((self.home / D / "p.md").read_text(), "p")
        self.assertFalse(other.exists())

    def test_take_old_folders(self) -> None:
        self.write(".dashboard/tasks/open/a.md", "a")
        self.write(".dashboard/AGENTS.md", "rules")
        self.write(".dashboard/boards.json", "{}")
        work.take_old("")
        self.assertEqual((self.home / T / "open/a.md").read_text(), "a")
        self.assertEqual((self.home / "AGENTS.md").read_text(), "rules")
        self.assertEqual((self.home / "boards.json").read_text(), "{}")  # the rest goes too
        self.assertFalse((self.root / ".dashboard").exists())

    def test_take_old_target_exists(self) -> None:
        self.write(".dashboard/AGENTS.md", "old")
        self.home.mkdir(parents=True)
        (self.home / "AGENTS.md").write_text("new")
        with mock.patch("builtins.print"):
            work.take_old("")
        self.assertEqual((self.home / "AGENTS.md").read_text(), "new")
        self.assertTrue((self.root / ".dashboard/AGENTS.md").exists())

    def test_start(self) -> None:
        self.addCleanup(work._files.update, dict(work._files))
        self.write(".dashboard/docs/p.md", "x")
        work.project_open("")
        work.start()
        self.assertFalse((self.root / ".dashboard").exists())
        self.assertTrue((self.home / D / "p.md").is_file())
        self.assertEqual(work._files["sig"], work.files_sig())  # the first look: no change event at start
        self.assertTrue(work._files["sig"])


class Watch(Base):
    """files_sig, watch, watch_loop and sse: the page hears when task or doc files change."""

    def setUp(self) -> None:
        super().setUp()
        p = mock.patch.dict(work._files, {"sig": frozenset(), "n": 0})
        p.start()
        self.addCleanup(p.stop)

    def test_sig_sees_tasks_and_docs(self) -> None:
        self.assertEqual(work.files_sig(), frozenset())
        self.repo("app")
        a = self.write(f"{T}/open/a.md", "a")
        b = self.write(f"{R}/app/tasks/done/b.md", "b")
        c = self.write(f"{R}/app/docs/sub/c.pdf", "c")
        self.write(f"{T}/other/x.md", "not watched")
        paths = {p for p, _, _ in work.files_sig()}
        self.assertTrue({a.as_posix(), b.as_posix(), c.as_posix()} <= paths)
        self.assertNotIn((self.root / T / "other/x.md").as_posix(), paths)
        sig = work.files_sig()
        a.write_text("changed size")
        self.assertNotEqual(work.files_sig(), sig)

    def test_sig_skips_vanished(self) -> None:
        with mock.patch.object(Path, "rglob", return_value=[self.root / "gone.md"]):  # listed, then removed
            self.assertEqual(work.files_sig(), frozenset())

    def test_watch_and_sse(self) -> None:
        client: dict = {}
        self.assertEqual(work.sse(client), [])  # a new page starts from now
        work.watch()
        self.assertEqual(work._files["n"], 0)  # nothing changed
        self.write(f"{T}/open/a.md", "a")
        with mock.patch.object(work, "bump") as b:
            work.watch()
        b.assert_called_once()
        self.assertEqual(work._files["n"], 1)
        self.assertEqual(work.sse(client), [("work", {})])
        self.assertEqual(work.sse(client), [])
        (self.root / T / "open/a.md").unlink()
        work.watch()
        self.assertEqual(work.sse(client), [("work", {})])

    def test_loop(self) -> None:
        with (
            mock.patch.object(work.time, "sleep", side_effect=[None, StopIteration]) as sl,
            mock.patch.object(work, "watch") as w,
            self.assertRaises(StopIteration),
        ):
            work.watch_loop()
        sl.assert_called_with(work.WATCH_EVERY)
        w.assert_called_once()
        self.assertEqual(work.THREADS, [work.watch_loop])


class Side(Base):
    """side_info and side_set: the side panel of repo agent tabs, kept in state.json."""

    def setUp(self) -> None:
        super().setUp()
        p = mock.patch.object(core, "STATE_FILE", self.root / "state.json")
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.dict(work.TERMS, {1: object(), 2: object()}, clear=True)
        p.start()
        self.addCleanup(p.stop)

    def test_info(self) -> None:
        app = self.repo("app")
        self.assertEqual(work.side_info(), {"projects": {"": str(self.root)}, "repos": {"app": str(app)}, "open": {}})
        core.set_setting("side", {"1": "notes"})
        self.assertEqual(work.GET["/api/side"]({})["open"], {"1": "notes"})

    def test_set(self) -> None:
        P = work.POST["/side"]
        self.assertEqual(P({"id": 1, "view": "tasks"}), {})
        self.assertEqual(P({"id": "2", "view": "notes"}), {})
        self.assertEqual(core.setting("side"), {"1": "tasks", "2": "notes"})
        P({"id": 1, "view": "notes"})
        self.assertEqual(core.setting("side"), {"1": "notes", "2": "notes"})
        P({"id": 1})  # hidden
        self.assertEqual(core.setting("side"), {"2": "notes"})

    def test_set_drops_bad_and_closed(self) -> None:
        core.set_setting("side", {"1": "tasks", "9": "tasks"})  # tab 9 was closed
        work.side_set(1, "files")  # not a view: hides it
        work.side_set(7, "tasks")  # not a tab
        self.assertEqual(core.setting("side"), {})
        with self.assertRaises(KeyError):
            work.POST["/side"]({"view": "tasks"})


class Routes(Base):
    """The GET and POST routes call the functions with the request fields."""

    def test_get(self) -> None:
        self.write(f"{T}/open/a.md", "# A")
        self.write(f"{D}/p.md", "# P")
        self.assertEqual([i["title"] for i in work.GET["/api/items"]({})], ["A"])
        self.assertEqual(work.GET["/api/scopes"]({}), [""])
        self.assertEqual([d["path"] for d in work.GET["/api/docs"]({})], [f"{D}/p.md"])
        self.assertIn("html", work.GET["/kb/doc"]({"path": [f"{D}/p.md"]}))
        self.assertIn("error", work.GET["/kb/doc"]({}))
        self.assertEqual(work.GET["/kb/file"]({"path": [f"{D}/p.md"]})[0], b"# P")
        self.assertEqual(work.GET["/kb/file"]({})[0], b"not found")

    def test_post(self) -> None:
        rel = f"{T}/open/a.md"
        p = self.write(rel, "- [ ] a\n")
        P = work.POST
        self.assertEqual(
            P["/item/check"]({"path": rel, "line": "0", "checked": 1}), {"items": True}
        )
        raw = P["/item/raw"]({"path": rel})
        self.assertEqual(
            P["/item/save"]({"path": rel, "text": "x", "mtime": str(raw["mtime"])})[
                "toast"
            ]["kind"],
            "ok",
        )
        self.assertEqual(
            P["/item/status"]({"path": rel, "state": "doing"})["moved"]["to"], "doing"
        )
        self.assertIn("open", P["/item/new"]({"title": "n"}))
        self.assertIn("open", P["/kb/new"]({"title": "pg"}))
        up = P["/kb/upload"]({"name": "f.txt", "b64": base64.b64encode(b"x").decode()})
        self.assertEqual(P["/kb/remove"]({"path": up["open"]})["toast"]["kind"], "ok")
        self.assertEqual(P["/item/raw"]({})["toast"]["kind"], "err")

    def test_post_bad_input(self) -> None:
        with self.assertRaises(KeyError):
            work.POST["/item/check"]({"path": "x"})
        with self.assertRaises(ValueError):
            work.POST["/item/save"]({"path": "x", "text": "", "mtime": "nan?"})


if __name__ == "__main__":
    unittest.main()
