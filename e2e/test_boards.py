import json
import time
import uuid

from e2e import WS, PageTest, expect

FILE = WS / ".dashboard" / "boards.json"


def saved() -> list[dict]:
    """Boards in boards.json, or [] without the file."""
    return json.loads(FILE.read_text())["boards"] if FILE.exists() else []


def eventually(fn, timeout: float = 5) -> object:
    """fn()'s first truthy value, polled until timeout (boards.json is saved 400 ms after a change)."""
    end = time.time() + timeout
    while True:
        v = fn()
        if v or time.time() > end:
            return v
        time.sleep(0.1)


class BoardTest(PageTest):
    """Boards and panels: Board menu, panel menu, drag and resize, all kept in boards.json."""

    def setUp(self) -> None:
        old = FILE.read_text() if FILE.exists() else None
        self.addCleanup(
            lambda: (
                FILE.write_text(old)
                if old is not None
                else FILE.unlink(missing_ok=True)
            )
        )
        super().setUp()  # its cleanup (close the page) runs first, so no late save undoes the restore

    def board_menu(self, action: str) -> None:
        self.page.click("#boardbtn")
        self.page.click(f"#tabmenu button[data-a={action}]")

    def answer(self, text: str | None = None) -> None:
        box = self.page.locator("#tabmenu.askbox")
        expect(box).to_be_visible()
        if text is not None:
            box.locator("input").fill(text)
        box.locator("[data-a=yes]").click()

    def new_board(self) -> tuple[str, str]:
        name = "E2E " + uuid.uuid4().hex[:6]
        self.board_menu("new")
        self.answer(name)
        bid = "b-" + name.lower().replace(" ", "-")
        expect(self.page.locator(f".tab.fixed.active[data-id={bid}]")).to_have_text(
            name
        )
        return bid, name

    def panel_menu(self, panel, action: str) -> None:
        panel.locator(".more").click()
        self.page.click(f"#tabmenu button[data-a={action}]")

    def add_links(self, bid: str):
        self.board_menu("add")
        self.page.click("#adlg button[data-src='links.links']")
        panel = self.page.locator(f"main#{bid} .grid-stack-item")
        expect(panel.locator("h2")).to_have_text("Links")
        return panel

    def test_new_board(self) -> None:
        bid, name = self.new_board()
        self.assertTrue(
            any(
                b["id"] == bid and b["title"] == name and b["panels"] == []
                for b in saved()
            )
        )
        expect(self.page.locator(f"main#{bid}")).to_be_visible()

    def test_add_panel_survives_reload(self) -> None:
        bid, _ = self.new_board()
        self.add_links(bid)
        self.assertTrue(
            eventually(
                lambda: [
                    p
                    for b in saved()
                    if b["id"] == bid
                    for p in b["panels"]
                    if p["src"] == "links.links"
                ]
            )
        )
        self.page.reload()
        expect(self.page.locator(f"main#{bid} .grid-stack-item h2")).to_have_text(
            "Links"
        )

    def test_add_dialog_marks_used_single(self) -> None:
        self.board_menu("add")
        expect(
            self.page.locator("#adlg button[data-src='work.board']")
        ).to_be_disabled()  # single, already on Dashboard
        self.page.click("#adlg [data-a=close]")
        expect(self.page.locator("#adlg")).to_be_hidden()

    def test_rename_board(self) -> None:
        bid, _ = self.new_board()
        self.board_menu("rename")
        self.answer("Renamed board")
        expect(self.page.locator(f".tab.fixed.active[data-id={bid}]")).to_have_text(
            "Renamed board"
        )
        self.assertEqual(
            next(b["title"] for b in saved() if b["id"] == bid), "Renamed board"
        )

    def test_cancel_rename(self) -> None:
        bid, name = self.new_board()
        self.board_menu("rename")
        self.page.locator("#tabmenu.askbox input").press("Escape")
        expect(self.page.locator("#tabmenu")).to_be_hidden()
        expect(self.page.locator(f".tab.fixed[data-id={bid}]")).to_have_text(name)

    def test_delete_board(self) -> None:
        bid, _ = self.new_board()
        self.board_menu("del")
        self.answer()
        expect(self.page.locator(f".tab.fixed[data-id={bid}]")).to_have_count(0)
        self.assertFalse(any(b["id"] == bid for b in saved()))

    def test_last_board_cannot_be_deleted(self) -> None:
        FILE.unlink(missing_ok=True)  # defaults: one board
        self.page.reload()
        self.board_menu("del")
        expect(self.page.locator("#toasts .toast.err")).to_contain_text(
            "The last board cannot be deleted"
        )
        expect(self.page.locator(".tab.fixed[data-id=dash]")).to_be_visible()

    def test_remove_then_reset(self) -> None:
        FILE.unlink(missing_ok=True)
        self.page.reload()
        panel = self.page.locator("main#dash .grid-stack-item[gs-id=links-links]")
        self.panel_menu(panel, "remove")
        self.answer()
        expect(panel).to_have_count(0)
        self.assertTrue(
            eventually(
                lambda: (
                    saved()
                    and not any(p["id"] == "links-links" for p in saved()[0]["panels"])
                )
            )
        )
        self.board_menu("reset")
        self.answer()
        expect(
            self.page.locator("main#dash .grid-stack-item[gs-id=links-links]")
        ).to_have_count(1)

    def test_edit_title(self) -> None:
        bid, _ = self.new_board()
        panel = self.add_links(bid)
        self.panel_menu(panel, "edit")
        self.page.fill("#pedlg input[data-k=title]", "My links")
        self.page.click("#pedlg [data-a=save]")
        expect(panel.locator("h2")).to_have_text("My links")
        self.assertTrue(
            eventually(
                lambda: any(
                    p.get("title") == "My links"
                    for b in saved()
                    if b["id"] == bid
                    for p in b["panels"]
                )
            )
        )
        self.page.reload()
        expect(self.page.locator(f"main#{bid} .grid-stack-item h2")).to_have_text(
            "My links"
        )

    def test_duplicate(self) -> None:
        bid, _ = self.new_board()
        panel = self.add_links(bid)
        self.panel_menu(panel, "dup")
        expect(self.page.locator(f"main#{bid} .grid-stack-item")).to_have_count(2)
        self.assertTrue(
            eventually(
                lambda: len(next(b for b in saved() if b["id"] == bid)["panels"]) == 2
            )
        )

    def test_view_and_escape(self) -> None:
        bid, _ = self.new_board()
        panel = self.add_links(bid)
        self.panel_menu(panel, "max")
        expect(panel.locator(".panel")).to_have_class(
            "grid-stack-item-content panel max"
        )
        self.page.keyboard.press("Escape")
        expect(panel.locator(".panel.max")).to_have_count(0)

    def test_right_click_opens_panel_menu(self) -> None:
        bid, _ = self.new_board()
        panel = self.add_links(bid)
        panel.locator(".sh h2").click(button="right")
        expect(self.page.locator("#tabmenu button[data-a=edit]")).to_be_visible()

    def test_drag_moves_panel(self) -> None:
        bid, _ = self.new_board()
        panel = self.add_links(bid)
        self.assertTrue(
            eventually(
                lambda: [
                    p
                    for b in saved()
                    if b["id"] == bid
                    for p in b["panels"]
                    if p.get("x") == 0
                ]
            )
        )
        grid = self.page.locator(f"main#{bid} .grid-stack").bounding_box()
        h = panel.locator(".sh h2").bounding_box()
        x, y = h["x"] + 10, h["y"] + h["height"] / 2
        self.page.mouse.move(x, y)
        self.page.mouse.down()
        for i in range(1, 11):  # in steps: the grid follows mouse moves
            self.page.mouse.move(x + grid["width"] * 0.55 * i / 10, y)
        self.page.mouse.up()
        self.assertTrue(
            eventually(
                lambda: [
                    p
                    for b in saved()
                    if b["id"] == bid
                    for p in b["panels"]
                    if p.get("x") == 6
                ]
            )
        )

    def test_resize_panel(self) -> None:
        bid, _ = self.new_board()
        panel = self.add_links(bid)
        self.assertTrue(
            eventually(
                lambda: [
                    p
                    for b in saved()
                    if b["id"] == bid
                    for p in b["panels"]
                    if p.get("h") == 4
                ]
            )
        )
        panel.hover()
        se = panel.locator(".ui-resizable-se").bounding_box()
        x, y = se["x"] + se["width"] / 2, se["y"] + se["height"] / 2
        self.page.mouse.move(x, y)
        self.page.mouse.down()
        for i in range(1, 11):
            self.page.mouse.move(x, y + 140 * i / 10)  # 140 px: about three 46 px rows
        self.page.mouse.up()
        self.assertTrue(
            eventually(
                lambda: [
                    p
                    for b in saved()
                    if b["id"] == bid
                    for p in b["panels"]
                    if p.get("h", 0) >= 6
                ]
            )
        )
