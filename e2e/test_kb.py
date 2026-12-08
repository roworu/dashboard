import base64
import shutil
import subprocess
import uuid
from pathlib import Path

from e2e import HOME, WS, PageTest, expect, tmux, write
from e2e.test_tasks import until

DOCS = WS / ".dashboard" / "docs"
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


class KbTest(PageTest):
    """Base: unique pages and files, removed after each test; the Knowledge base tab open."""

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
        slug = title.lower().replace(" ", "-")
        text = f"---\ntags: [e2e, kb]\ncreated: 2026-12-01 10:00\nedited: 2026-12-01 10:00\n---\n# {title}\n\nAbout {title}.\n\n{body}"
        return self.doc(f"{slug}.md", text, folder), title

    def open_kb(self) -> None:
        """Show the Knowledge base tab (it loads the lists on show)."""
        self.page.locator("#tabs .tab[data-id=kb]").click()
        expect(self.page.locator("#kb")).to_be_visible()
        expect(self.page.locator("#nspaces .sp").first).to_be_visible()

    def pick(self, title: str) -> None:
        """Click a row in the list and wait for its reader."""
        self.page.locator("#nlist .kr", has_text=title).click()
        expect(self.page.locator("#nread .rd-t")).to_have_text(title)

    @property
    def reader(self):
        """The reader on the right."""
        return self.page.locator("#nread")


class PagesTest(KbTest):
    """Page list, reader, links and search."""

    def test_list_and_open(self) -> None:
        _, a = self.page_doc(
            "## Part\n\n- item one\n\n| x | y |\n|---|---|\n| 1 | 2 |\n"
        )
        self.open_kb()
        row = self.page.locator("#nlist .kr", has_text=a)
        expect(row).to_contain_text(f"About {a}.")
        expect(row).to_contain_text("#e2e")
        self.pick(a)
        expect(self.reader.locator(".rd-b h4")).to_have_text("Part")
        expect(self.reader.locator(".rd-b li")).to_have_text("item one")
        expect(self.reader.locator(".rd-b td").nth(2)).to_have_text("1")  # the header row is a plain row
        expect(
            self.reader.locator(".rd-b h1")
        ).to_be_hidden()  # the title shows once, above
        expect(self.reader.locator(".tags")).to_contain_text("#kb")
        expect(self.reader.locator("[data-ract=edit]")).to_be_visible()

    def test_wiki_links(self) -> None:
        pb, b = self.page_doc()
        _, a = self.page_doc(
            f"See [[{pb.stem}]], [[{pb.stem}|the label]] and [[no-such-page-x]].\n"
        )
        self.open_kb()
        self.pick(a)
        expect(self.reader.locator(".kbmiss")).to_have_text("no-such-page-x")
        expect(self.reader.locator("a.kbl", has_text="the label")).to_be_visible()
        self.reader.locator("a.kbl", has_text=b).first.click()
        expect(self.reader.locator(".rd-t")).to_have_text(b)
        expect(self.reader.locator(".rd-back")).to_contain_text(a)  # backlinks
        self.reader.locator("[data-kbback]").click()
        expect(self.reader.locator(".rd-t")).to_have_text(a)
        expect(self.reader.locator("[data-kbback]")).to_have_count(0)

    def test_md_link(self) -> None:
        pb, b = self.page_doc()
        _, a = self.page_doc(f"Read [the other]({pb.name}).\n")
        self.open_kb()
        self.pick(a)
        self.reader.locator("a.kbl", has_text="the other").click()
        expect(self.reader.locator(".rd-t")).to_have_text(b)

    def test_link_preview(self) -> None:
        pb, b = self.page_doc("preview body text\n")
        _, a = self.page_doc(f"[[{pb.stem}]]\n")
        self.open_kb()
        self.pick(a)
        self.reader.locator("a.kbl").hover()
        expect(self.page.locator("#kbpop")).to_be_visible()
        expect(self.page.locator("#kbpop .pt")).to_have_text(b)
        expect(self.page.locator("#kbpop")).to_contain_text("preview body text")

    def test_task_links_page(self) -> None:
        pb, b = self.page_doc()
        t = write(
            WS
            / ".dashboard"
            / "tasks"
            / "open"
            / f"2026-12-01_kbt-{uuid.uuid4().hex[:6]}.md",
            f"# KB link task\n\nsee [[{pb.stem}]]\n",
        )
        self.addCleanup(t.unlink, missing_ok=True)
        self.page.reload()
        self.page.locator(".kcard", has_text="KB link task").first.click()
        self.page.locator("#tdetail a.kbl").click()
        expect(self.page.locator("#kb")).to_be_visible()
        expect(self.reader.locator(".rd-t")).to_have_text(b)

    def test_search(self) -> None:
        _, a = self.page_doc("unicorn-word\n")
        _, b = self.page_doc()
        self.open_kb()
        self.page.locator("#nq").fill("unicorn-word")
        expect(self.page.locator("#nlist .kr", has_text=a)).to_be_visible()
        expect(self.page.locator("#nlist .kr", has_text=b)).to_have_count(0)
        self.page.locator("#nq").fill("zzz-nothing-matches")
        expect(self.page.locator("#nlist .kbempty")).to_have_text("Nothing matches.")

    def test_arrow_keys(self) -> None:
        self.page_doc(title="Aaa arrow one")
        self.page_doc(title="Aaa arrow two")
        self.open_kb()
        self.page.locator("#nq").fill("aaa arrow")
        self.pick("Aaa arrow one")
        self.page.locator("#nread").click()
        self.page.keyboard.press("ArrowDown")
        expect(self.reader.locator(".rd-t")).to_have_text("Aaa arrow two")
        self.page.keyboard.press("ArrowUp")
        expect(self.reader.locator(".rd-t")).to_have_text("Aaa arrow one")

    def test_secret_hidden(self) -> None:
        _, a = self.page_doc("api_key = sk-abcdef123456789\nnormal line\n")
        self.open_kb()
        self.pick(a)
        expect(self.reader).to_contain_text("line hidden")
        expect(self.reader).to_contain_text("normal line")
        expect(self.reader).not_to_contain_text("sk-abcdef")
        expect(self.reader.locator("[data-ract=edit]")).to_have_count(0)


class EditPageTest(KbTest):
    """New pages, editing and removing."""

    def test_new_page(self) -> None:
        title = f"Fresh {uuid.uuid4().hex[:8]}"
        p = DOCS / f"{title.lower().replace(' ', '-')}.md"
        self.addCleanup(p.unlink, missing_ok=True)
        self.open_kb()
        self.page.locator("#ntabs [data-v=pages]").click()
        expect(self.page.locator("#kbadd")).to_contain_text("New page")
        self.page.locator("#kbadd").click()
        self.page.locator("#tabmenu .askin").fill(title)
        self.page.keyboard.press("Enter")
        ta = self.reader.locator("textarea.ed")
        expect(ta).to_be_visible()
        ta.press("Control+End")
        ta.type("Body written in e2e.\n")
        ta.press("Control+s")
        expect(ta).to_have_count(0)
        expect(self.reader.locator(".rd-t")).to_have_text(title)
        expect(self.reader).to_contain_text("Body written in e2e.")
        self.assertIn("Body written in e2e.", p.read_text())

    def test_new_page_exists(self) -> None:
        _, title = self.page_doc()
        self.open_kb()
        self.page.locator("#ntabs [data-v=pages]").click()
        self.page.locator("#kbadd").click()
        self.page.locator("#tabmenu .askin").fill(title)
        self.page.keyboard.press("Enter")
        expect(self.page.locator(".toast.err")).to_contain_text("already exists")

    def test_remove(self) -> None:
        p, a = self.page_doc()
        self.open_kb()
        self.pick(a)
        self.reader.locator("[data-ract=remove]").click()
        box = self.page.locator("#tabmenu.askbox")
        expect(box).to_contain_text("Remove")
        box.locator("[data-a=yes]").click()
        expect(self.page.locator("#nlist .kr", has_text=a)).to_have_count(0)
        self.assertFalse(p.exists())
        self.assertFalse((HOME / ".Trash").exists())  # no Trash folder: deleted

    def test_remove_cancel(self) -> None:
        p, a = self.page_doc()
        self.open_kb()
        self.pick(a)
        self.reader.locator("[data-ract=remove]").click()
        self.page.locator("#tabmenu.askbox [data-a=no]").click()
        self.assertTrue(p.exists())


class FilesTest(KbTest):
    """Non-markdown files: list, previews and upload."""

    def test_files_tab(self) -> None:
        tag = uuid.uuid4().hex[:6]
        self.doc(f"data-{tag}.csv", "name,url\nalpha,https://example.com/x\n")
        self.doc(f"notes-{tag}.txt", "plain notes here\n")
        self.doc(f"pic-{tag}.png", PNG)
        self.doc(f"blob-{tag}.bin", b"\x00\x01")
        self.open_kb()
        self.page.locator("#ntabs [data-v=files]").click()
        expect(self.page.locator("#kbadd")).to_contain_text("Upload files")
        self.page.locator("#nq").fill(tag)
        expect(self.page.locator("#nlist .kr")).to_have_count(4)
        self.page.locator("#nlist .kr", has_text=f"data-{tag}.csv").click()
        expect(self.reader.locator(".rd-table th").first).to_have_text("name")
        expect(self.reader.locator(".rd-table td a")).to_have_text("example.com ↗")
        self.page.locator("#nlist .kr", has_text=f"notes-{tag}.txt").click()
        expect(self.reader.locator("pre.rd-pre")).to_have_text("plain notes here\n")
        self.page.locator("#nlist .kr", has_text=f"pic-{tag}.png").click()
        img = self.reader.locator("img.rd-img")
        expect(img).to_be_visible()
        self.assertGreater(img.evaluate("i => i.naturalWidth"), 0)
        self.page.locator("#nlist .kr", has_text=f"blob-{tag}.bin").click()
        expect(self.reader.locator(".kbempty")).to_contain_text("No preview")

    def test_upload(self) -> None:
        name = f"up-{uuid.uuid4().hex[:6]}.txt"
        self.addCleanup((DOCS / name).unlink, missing_ok=True)
        self.addCleanup((DOCS / name.replace(".txt", "-2.txt")).unlink, missing_ok=True)
        self.open_kb()
        self.page.locator("#ntabs [data-v=files]").click()
        for _ in range(2):  # the second upload does not overwrite
            self.page.locator("#kbfile").set_input_files(
                {"name": name, "mimeType": "text/plain", "buffer": b"uploaded text"}
            )
            expect(self.page.locator(".toast.ok").first).to_contain_text("Uploaded")
        until(lambda: (DOCS / name.replace(".txt", "-2.txt")).exists())
        self.assertEqual((DOCS / name).read_bytes(), b"uploaded text")
        self.page.locator("#nq").fill(name.removesuffix(".txt"))
        expect(self.page.locator("#nlist .kr")).to_have_count(2)


class SpacesTest(KbTest):
    """A repo's docs are their own space."""

    def setUp(self) -> None:
        self.repo = f"kbrepo{uuid.uuid4().hex[:6]}"
        subprocess.run(["git", "init", "-q", str(WS / self.repo)], check=True)
        self.addCleanup(shutil.rmtree, WS / self.repo, ignore_errors=True)
        self.addCleanup(
            shutil.rmtree, WS / ".dashboard" / "repos" / self.repo, ignore_errors=True
        )
        super().setUp()

    def test_repo_space(self) -> None:
        _, mine = self.page_doc(folder=WS / ".dashboard" / "repos" / self.repo / "docs")
        _, ws = self.page_doc()
        self.open_kb()
        self.page.locator("#nspaces .sp", has_text=self.repo).click()
        expect(self.page.locator("#nlist .kr", has_text=mine)).to_be_visible()
        expect(self.page.locator("#nlist .kr", has_text=ws)).to_have_count(0)
        self.page.locator("#nspaces .sp", has_text="All spaces").click()
        expect(
            self.page.locator("#nlist .kr", has_text=mine).locator(".kscope")
        ).to_have_text(self.repo)

    def test_new_page_in_space(self) -> None:
        title = f"Spaced {uuid.uuid4().hex[:8]}"
        self.open_kb()
        self.page.locator("#nspaces .sp", has_text=self.repo).click()
        self.page.locator("#ntabs [data-v=pages]").click()
        self.page.locator("#kbadd").click()
        self.page.locator("#tabmenu .askin").fill(title)
        self.page.keyboard.press("Enter")
        expect(self.reader.locator("textarea.ed")).to_be_visible()
        self.page.keyboard.press("Escape")
        p = (
            WS
            / ".dashboard"
            / "repos"
            / self.repo
            / "docs"
            / f"{title.lower().replace(' ', '-')}.md"
        )
        self.assertTrue(p.exists())

    def test_ask_agent(self) -> None:
        _, mine = self.page_doc(folder=WS / ".dashboard" / "repos" / self.repo / "docs")
        self.open_kb()
        self.page.locator("#nspaces .sp", has_text=self.repo).click()
        self.pick(mine)
        with self.page.expect_response("**/agent") as r:
            self.reader.locator("[data-ract=agent]").click()
        tid = r.value.json()["term"]
        self.addCleanup(self.post, "/term/close", {"id": tid})
        expect(self.page.locator(f"#tabs .tab[data-id='{tid}']")).to_be_visible()
        screen = until(
            lambda: (
                (s := tmux("capture-pane", "-p", "-t", f"tab-{tid}").stdout)
                and "fake-agent" in s
                and s
            )
        )
        self.assertIn("Read the knowledge base page", screen.replace("\n", ""))
        path = tmux(
            "display", "-p", "-t", f"tab-{tid}", "#{pane_current_path}"
        ).stdout.strip()
        self.assertTrue(path.endswith("/" + self.repo), path)
