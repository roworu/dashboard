import base64
import shutil
import subprocess
import uuid
from pathlib import Path

from playwright.sync_api import TimeoutError as PwTimeout

from e2e import HOME, WS, PageTest, expect
from e2e.test_tasks import agent_screen, until

DOCS = WS / ".dashboard" / "docs"
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


class KbTest(PageTest):
    """Base: unique pages and files, removed after each test; the Pages view."""

    def doc(self, name: str, text: str | bytes, folder: Path = DOCS) -> Path:
        """Write a document; removed after the test."""
        p = folder / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text) if isinstance(text, bytes) else p.write_text(text)
        self.addCleanup(p.unlink, missing_ok=True)
        return p

    def page_doc(
        self, body: str = "", title: str = "", folder: Path = DOCS
    ) -> tuple[Path, str]:
        """Write a markdown page with a unique title; return its path and title."""
        title = title or f"Page {uuid.uuid4().hex[:8]}"
        text = f"---\ntags: [e2e, kb]\ncreated: 2026-12-01 10:00\nedited: 2026-12-01 10:00\n---\n# {title}\n\nAbout {title}.\n\n{body}"
        return self.doc(f"{title.lower().replace(' ', '-')}.md", text, folder), title

    def open_kb(self) -> None:
        """Show the Pages view with the files written in the test."""
        self.page.click("#bar a[data-v=pages]")
        self.page.evaluate("draw(true)")
        expect(self.page.locator("#view nav.toc")).to_be_visible()

    def pick(self, name: str) -> None:
        """Open a page or file from the list."""
        self.page.locator("#view nav.toc a[data-doc]", has_text=name).click()
        expect(self.page.locator("#view nav.toc a.on")).to_have_text(name)

    @property
    def reader(self):
        """The page shown on the right."""
        return self.page.locator("#view article")

    def err(self, text: str) -> None:
        expect(self.page.locator("#msg.err")).to_contain_text(text)


class PagesTest(KbTest):
    """List, reader, links, secrets."""

    def test_open_and_links(self) -> None:
        pb, b = self.page_doc()
        _, a = self.page_doc(
            f"## Part\n\n- item one\n\nSee [[{pb.stem}]], [[{pb.stem}|the label]] and [[no-such-page-x]].\n"
        )
        self.open_kb()
        self.pick(a)
        expect(self.reader.locator(".doc li").first).to_have_text("item one")
        expect(self.reader.locator(".doc span[title='no such page']")).to_have_text(
            "no-such-page-x"
        )
        expect(
            self.reader.locator(".doc a[data-doc]", has_text="the label")
        ).to_be_visible()
        expect(self.reader.locator("[data-edit]")).to_be_visible()
        self.reader.locator(".doc a[data-doc]", has_text=pb.stem).click()
        expect(self.reader.locator(".path")).to_have_text("ws/" + pb.relative_to(WS).as_posix())
        expect(self.reader).to_contain_text(f"About {b}.")

    def test_secret_hidden(self) -> None:
        _, a = self.page_doc(
            "api_key = sk-abcdef123456789\nnormal line\n```\nfirst line\ntoken: abcdefghijklmnop\n```\n"
        )
        self.open_kb()
        self.pick(a)
        expect(self.reader).to_contain_text("line hidden")
        expect(self.reader).to_contain_text("normal line")
        expect(self.reader).to_contain_text("first line")
        expect(self.reader).not_to_contain_text("sk-abcdef")
        expect(self.reader).not_to_contain_text("abcdefghijklmnop")
        expect(self.reader.locator("[data-edit]")).to_have_count(0)

    def test_task_links_page(self) -> None:
        """A [[link]] in a task card opens the page."""
        pb, _ = self.page_doc()
        t = self.doc(
            f"2026-12-01_kbt-{uuid.uuid4().hex[:6]}.md",
            f"# KB link task\n\nsee [[{pb.stem}]]\n",
            WS / ".dashboard" / "tasks" / "open",
        )
        self.page.click("#bar a[data-v=tasks]")
        self.page.evaluate("draw(true)")
        card = self.page.locator("#view details.card", has_text="KB link task")
        card.locator("summary").click()
        card.locator("a[data-doc]").click()
        expect(self.page.locator("#bar a[data-v=pages]")).to_have_class("on")
        expect(self.reader.locator(".path")).to_have_text("ws/" + pb.relative_to(WS).as_posix())
        self.assertTrue(t.exists())


class EditPageTest(KbTest):
    """New pages, editing and removing."""

    def test_new_and_edit(self) -> None:
        title = f"Fresh {uuid.uuid4().hex[:8]}"
        p = DOCS / f"{title.lower().replace(' ', '-')}.md"
        self.addCleanup(p.unlink, missing_ok=True)
        self.open_kb()
        self.page.once("dialog", lambda d: d.accept(title))
        self.page.click("#view [data-new=page]")
        ta = self.page.locator("#view .editor textarea")
        expect(ta).to_be_visible()
        ta.press("Control+End")
        ta.type("Body written in e2e.\n")
        self.page.click("#view [data-ed=save]")
        expect(ta).to_have_count(0)
        expect(self.reader).to_contain_text("Body written in e2e.")
        self.assertIn("Body written in e2e.", p.read_text())
        for bad, text in ((title, "already exists"), ("!!!", "Page not created")):
            self.page.once("dialog", lambda d, bad=bad: d.accept(bad))
            self.page.click("#view [data-new=page]")
            self.err(text)

    def test_remove(self) -> None:
        """Remove asks first; with no Trash folder the file is deleted; a file already gone says so."""
        p, a = self.page_doc()
        self.open_kb()
        self.pick(a)
        self.page.once("dialog", lambda d: d.dismiss())
        self.reader.locator("[data-remove]").click()
        self.page.wait_for_timeout(300)
        self.assertTrue(p.exists())
        self.page.once("dialog", lambda d: d.accept())
        self.reader.locator("[data-remove]").click()
        expect(
            self.page.locator("#view nav.toc a[data-doc]", has_text=a)
        ).to_have_count(0)
        self.assertFalse(p.exists())
        self.assertFalse((HOME / ".Trash").exists())
        q, b = self.page_doc()
        self.page.evaluate("draw(true)")
        self.pick(b)
        q.unlink()
        self.page.once("dialog", lambda d: d.accept())
        self.reader.locator("[data-remove]").click()
        self.err("unknown document")

    def test_remove_to_trash(self) -> None:
        trash = HOME / ".Trash"
        trash.mkdir()
        self.addCleanup(shutil.rmtree, trash, ignore_errors=True)
        p, a = self.page_doc()
        self.open_kb()
        self.pick(a)
        self.page.once("dialog", lambda d: d.accept())
        self.reader.locator("[data-remove]").click()
        expect(self.page.locator("#msg")).to_contain_text("Moved to the Trash.")
        until(lambda: not p.exists())
        self.assertIn(p.name, [x.name for x in trash.iterdir()])


class FilesTest(KbTest):
    """Other files: previews and upload."""

    def test_previews(self) -> None:
        tag = uuid.uuid4().hex[:6]
        self.doc(f"data-{tag}.csv", "name,url\nalpha,https://example.com/x\n")
        self.doc(f"notes-{tag}.txt", "plain notes here\n")
        self.doc(f"pic-{tag}.png", PNG)
        self.doc(f"blob-{tag}.bin", b"\x00\x01")
        self.doc(f".hidden-{tag}.md", f"# Hidden {tag}\n")
        self.open_kb()
        expect(
            self.page.locator("#view nav.toc a[data-doc]", has_text=tag)
        ).to_have_count(4)  # no hidden file
        self.pick(f"data-{tag}.csv")
        expect(self.reader.locator("table td").first).to_have_text("name")
        self.pick(f"notes-{tag}.txt")
        expect(self.reader.locator("pre")).to_have_text("plain notes here\n")
        self.pick(f"pic-{tag}.png")
        img = self.reader.locator("img.embed")
        expect(img).to_be_visible()
        self.page.wait_for_function(
            "() => document.querySelector('#view img.embed').naturalWidth > 0"
        )
        self.pick(f"blob-{tag}.bin")
        expect(self.reader.locator("a", has_text="open the file")).to_be_visible()
        for path in ("ws/.dashboard/docs/no-such-file.md", "../etc/passwd", ".dashboard/docs/no-such-file.md"):
            self.assertEqual(
                self.page.evaluate(
                    "p => fetch('/kb/file?path=' + p).then(r => r.text())", path
                ),
                "not found",
            )

    def test_upload(self) -> None:
        name = f"up-{uuid.uuid4().hex[:6]}.txt"
        self.addCleanup((DOCS / name).unlink, missing_ok=True)
        self.addCleanup((DOCS / name.replace(".txt", "-2.txt")).unlink, missing_ok=True)
        self.open_kb()
        upload = self.page.locator("#view .upload input[type=file]")

        def send(files: dict) -> None:
            """Set the input; a redraw (file watcher) can replace it while it is set: try again."""
            for _ in range(3):
                try:
                    with self.page.expect_response("**/kb/upload", timeout=3000):
                        upload.set_input_files(files)
                    return
                except PwTimeout:
                    continue

        for _ in range(2):  # the second upload does not overwrite
            send({"name": name, "mimeType": "text/plain", "buffer": b"uploaded text"})
            expect(self.page.locator("#msg")).to_contain_text("Uploaded")
            self.page.evaluate("say(null)")
        until(lambda: (DOCS / name.replace(".txt", "-2.txt")).exists())
        self.assertEqual((DOCS / name).read_bytes(), b"uploaded text")
        send({"name": ".env", "mimeType": "text/plain", "buffer": b"x"})
        self.err("Upload refused")
        self.assertFalse((DOCS / ".env").exists())


class SpacesTest(KbTest):
    """A repo's docs are their own space: listed under its name, new pages go there, its agent tab runs in the repo."""

    def setUp(self) -> None:
        self.repo = f"kbrepo{uuid.uuid4().hex[:6]}"
        subprocess.run(["git", "init", "-q", str(WS / self.repo)], check=True)
        self.addCleanup(shutil.rmtree, WS / self.repo, ignore_errors=True)
        self.addCleanup(
            shutil.rmtree, WS / ".dashboard" / "repos" / self.repo, ignore_errors=True
        )
        super().setUp()
        self.addCleanup(
            lambda: self.page.evaluate("localStorage.removeItem('liteWork')")
        )

    def test_repo_space(self) -> None:
        _, mine = self.page_doc(folder=WS / ".dashboard" / "repos" / self.repo / "docs")
        self.open_kb()
        expect(
            self.page.locator("#view nav.toc h4", has_text=self.repo)
        ).to_be_visible()
        title = f"Spaced {uuid.uuid4().hex[:8]}"
        self.page.select_option("#view [data-scope]", "ws/" + self.repo)
        self.page.once("dialog", lambda d: d.accept(title))
        self.page.click("#view [data-new=page]")
        expect(self.page.locator("#view .editor textarea")).to_be_visible()
        self.page.click("#view [data-ed=cancel]")
        self.assertTrue(
            (
                WS
                / ".dashboard"
                / "repos"
                / self.repo
                / "docs"
                / f"{title.lower().replace(' ', '-')}.md"
            ).exists()
        )
        self.pick(mine)
        with self.page.expect_response("**/agent") as r:
            self.reader.locator("[data-agent]").click()
        tid = r.value.json()["term"]
        self.addCleanup(self.post, "/term/close", {"id": tid})
        self.assertIn(
            "Read the knowledge base page", agent_screen(tid).replace("\n", "")
        )
