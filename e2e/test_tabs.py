import json
import re
import unittest

from e2e import PageTest, expect
from e2e.test_terminals import TermTest


class TabTest(TermTest):
    """Helpers for the tab bar: tab order, drags, groups and the saved state (localStorage 'tabs')."""

    def ids(self, mine: list[str] | None = None) -> list[str]:
        ids = self.page.evaluate(
            "[...document.querySelectorAll('#tabs .tab:not(.fixed)')].map(t => t.dataset.id)"
        )
        return [i for i in ids if mine is None or i in mine]

    def ts(self) -> dict:
        return json.loads(self.page.evaluate("localStorage.getItem('tabs') || '{}'"))

    def shells(self, n: int) -> list[str]:
        return [self.open_new("Shell") for _ in range(n)]

    def label(self, key: str):
        return self.page.locator(f"#tabs .grp[data-g='{key}']")

    def drag(self, tid: str, target, where: str = "mid") -> None:
        box = target.bounding_box()
        y = {"top": 2, "mid": box["height"] / 2, "bottom": box["height"] - 2}[where]
        self.tab(tid).drag_to(target, target_position={"x": box["width"] / 2, "y": y})

    def name_group(self, name: str | None) -> None:
        box = self.page.locator("#tabmenu.askbox")
        expect(box).to_be_visible()
        if name is None:
            box.locator("[data-a=no]").click()
        else:
            box.locator(".askin").fill(name)
            box.locator(".askin").press("Enter")
        expect(box).to_be_hidden()

    def group_of(self, a: str, b: str, name: str) -> None:
        """Make a group of two tabs by dropping a onto the middle of b."""
        self.drag(a, self.tab(b))
        self.name_group(name)
        expect(self.label(f"m:{name}")).to_be_visible()

    def group_menu(self, key: str, action: str) -> None:
        """Right-click a section label and pick a menu item by its data-a."""
        self.label(key).click(button="right")
        self.page.locator(f"#tabmenu button[data-a={action}]").click()


class DragTest(TabTest):
    """Dragging tabs: before, after, below the last one, onto a tab (a new group), into and out of groups."""

    def test_drop_before(self) -> None:
        a, b, c = self.shells(3)
        self.drag(c, self.tab(a), "top")
        self.assertEqual(self.ids([a, b, c]), [c, a, b])
        self.assertEqual([i for i in self.ts()["order"] if i in (a, b, c)], [c, a, b])

    def test_drop_after(self) -> None:
        a, b, c = self.shells(3)
        self.drag(a, self.tab(c), "bottom")
        self.assertEqual(self.ids([a, b, c]), [b, c, a])

    def test_drop_below_last(self) -> None:
        a, b, c = self.shells(3)
        self.tab(a).drag_to(self.page.locator("#tabs .newtab"))
        self.assertEqual(self.ids([a, b, c]), [b, c, a])

    def test_drop_on_itself(self) -> None:
        a, b = self.shells(2)
        self.drag(a, self.tab(a))
        self.assertEqual(self.ids([a, b]), [a, b])
        expect(self.page.locator("#tabmenu.askbox")).to_be_hidden()

    def test_drop_onto_tab_makes_group(self) -> None:
        a, b, c = self.shells(3)
        self.drag(a, self.tab(b))
        box = self.page.locator("#tabmenu.askbox")
        expect(box).to_contain_text("Name the new group")
        expect(box.locator(".askin")).to_have_value(re.compile(r"^Group \d+$"))
        self.name_group("Work")
        lbl = self.label("m:Work")
        expect(lbl).to_contain_text("Work")
        expect(lbl.locator(".gc")).to_have_text("2")
        self.assertEqual(self.ts()["grp"], {b: "Work", a: "Work"})
        color = lbl.evaluate("l => l.style.getPropertyValue('--gc')")
        self.assertRegex(color, r"^#[0-9a-f]{6}$")
        self.assertEqual(
            self.tab(a).evaluate("t => t.style.getPropertyValue('--gc')"), color
        )
        self.assertEqual(self.tab(c).get_attribute("data-grp"), "t:shell")

    def test_new_group_keeps_default_name(self) -> None:
        a, b = self.shells(2)
        self.drag(a, self.tab(b))
        self.name_group(None)  # Cancel: the group keeps its "Group N" name
        expect(self.page.locator("#tabs .grp.mine")).to_contain_text(
            re.compile(r"Group \d+")
        )

    def test_second_group_gets_next_number(self) -> None:
        a, b, c, d = self.shells(4)
        self.drag(a, self.tab(b))
        self.name_group(None)
        self.drag(c, self.tab(d))
        self.name_group(None)
        expect(self.label("m:Group 1")).to_be_visible()
        expect(self.label("m:Group 2")).to_be_visible()
        self.assertNotEqual(
            self.label("m:Group 1").evaluate("l => l.style.getPropertyValue('--gc')"),
            self.label("m:Group 2").evaluate("l => l.style.getPropertyValue('--gc')"),
        )

    def test_drop_onto_label_joins_group(self) -> None:
        a, b, c = self.shells(3)
        self.group_of(a, b, "Team")
        self.drag(c, self.label("m:Team"))
        expect(self.label("m:Team").locator(".gc")).to_have_text("3")
        self.assertEqual(self.ts()["grp"][c], "Team")

    def test_drop_onto_grouped_tab_joins_group(self) -> None:
        a, b, c = self.shells(3)
        self.group_of(a, b, "Pair")
        self.drag(c, self.tab(a), "bottom")
        self.assertEqual(self.ts()["grp"][c], "Pair")
        expect(
            self.page.locator("#tabmenu.askbox")
        ).to_be_hidden()  # no new group to name

    def test_drop_onto_type_section_leaves_group(self) -> None:
        a, b, _c = self.shells(3)  # c keeps the Shells section on the bar
        self.group_of(a, b, "Leave")
        self.drag(a, self.label("t:shell"))
        self.assertNotIn(a, self.ts()["grp"])
        self.assertEqual(self.tab(a).get_attribute("data-grp"), "t:shell")

    def test_drag_group_before_another(self) -> None:
        a, b, c, d = self.shells(4)
        self.group_of(a, b, "First")
        self.group_of(c, d, "Second")
        self.assertEqual(self.ts()["gorder"][-2:], ["First", "Second"])
        self.label("m:Second").drag_to(self.label("m:First"))
        self.assertEqual(self.ts()["gorder"][-2:], ["Second", "First"])
        keys = self.page.evaluate(
            "[...document.querySelectorAll('#tabs .grp.mine')].map(l => l.dataset.g)"
        )
        self.assertLess(keys.index("m:Second"), keys.index("m:First"))

    def test_group_cannot_drop_on_type_section(self) -> None:
        a, b = self.shells(2)
        self.group_of(a, b, "Stay")
        before = self.ts()["gorder"]
        self.label("m:Stay").drag_to(
            self.label("t:agent")
            if self.label("t:agent").count()
            else self.page.locator("#tabs .tab.fixed").first
        )
        self.assertEqual(self.ts()["gorder"], before)

    def test_drop_onto_pinned_pins(self) -> None:
        a, b = self.shells(2)
        self.menu(a, "Pin")
        expect(self.tab(a)).to_have_class(re.compile(r"\bpinned\b"))
        self.drag(
            b, self.tab(a)
        )  # the middle of a pinned tab: before it, never a group
        expect(self.tab(b)).to_have_class(re.compile(r"\bpinned\b"))
        self.assertEqual(self.ids([a, b]), [b, a])
        self.assertEqual(self.ts()["grp"], {})


class GroupMenuTest(TabTest):
    """Right-click a section label: rename, color, ungroup, fold, fold the others, unfold all; click folds."""

    def test_rename(self) -> None:
        a, b = self.shells(2)
        self.group_of(a, b, "Old")
        self.group_menu("m:Old", "rename")
        self.name_group("New")
        expect(self.label("m:New")).to_be_visible()
        expect(self.label("m:Old")).to_have_count(0)
        self.assertEqual(set(self.ts()["grp"].values()), {"New"})

    def test_rename_keeps_fold_and_color(self) -> None:
        a, b = self.shells(2)
        self.group_of(a, b, "Kept")
        color = self.label("m:Kept").evaluate("l => l.style.getPropertyValue('--gc')")
        self.label("m:Kept").click()  # fold
        self.group_menu("m:Kept", "rename")
        self.name_group("Renamed")
        lbl = self.label("m:Renamed")
        expect(lbl).to_have_class(re.compile(r"\bfolded\b"))
        self.assertEqual(lbl.evaluate("l => l.style.getPropertyValue('--gc')"), color)

    def test_rename_same_name_is_noop(self) -> None:
        a, b = self.shells(2)
        self.group_of(a, b, "Same")
        self.group_menu("m:Same", "rename")
        self.name_group("Same")
        expect(self.label("m:Same")).to_be_visible()

    def test_another_color(self) -> None:
        a, b = self.shells(2)
        self.group_of(a, b, "Hue")
        old = self.label("m:Hue").evaluate("l => l.style.getPropertyValue('--gc')")
        self.group_menu("m:Hue", "color")
        expect(self.label("m:Hue")).not_to_have_attribute(
            "style", re.compile(re.escape(old))
        )
        self.assertNotEqual(self.ts()["gcol"]["Hue"], old)

    def test_ungroup(self) -> None:
        a, b = self.shells(2)
        self.group_of(a, b, "Gone")
        self.group_menu("m:Gone", "ungroup")
        expect(self.label("m:Gone")).to_have_count(0)
        self.assertEqual(self.ts()["grp"], {})
        self.assertNotIn("Gone", self.ts()["gcol"])

    def test_fold_unfold_from_menu(self) -> None:
        a, b = self.shells(2)
        self.group_of(a, b, "Fm")
        self.group_menu("m:Fm", "fold")
        expect(self.label("m:Fm")).to_have_class(re.compile(r"\bfolded\b"))
        expect(self.tab(a)).to_be_hidden()
        self.group_menu("m:Fm", "fold")
        expect(self.tab(a)).to_be_visible()

    def test_click_label_folds(self) -> None:
        (a,) = self.shells(1)
        lbl = self.label("t:shell")
        lbl.click()
        expect(lbl).to_have_class(re.compile(r"\bfolded\b"))
        expect(self.tab(a)).to_have_class(re.compile(r"\bfold\b"))
        self.assertTrue(self.ts()["fold"]["t:shell"])
        lbl.click()
        expect(self.tab(a)).to_be_visible()
        self.assertNotIn("t:shell", self.ts()["fold"])

    def test_fold_others_and_unfold_all(self) -> None:
        a, b, c = self.shells(3)
        self.group_of(a, b, "Solo")
        self.group_menu("m:Solo", "solo")
        expect(self.label("t:shell")).to_have_class(re.compile(r"\bfolded\b"))
        expect(self.label("m:Solo")).not_to_have_class(re.compile(r"\bfolded\b"))
        expect(self.tab(c)).to_be_hidden()
        self.group_menu("t:shell", "all")
        expect(self.label("t:shell")).not_to_have_class(re.compile(r"\bfolded\b"))
        expect(self.tab(c)).to_be_visible()
        self.assertEqual(self.ts()["fold"], {})

    def test_type_section_menu(self) -> None:
        self.shells(1)
        self.label("t:shell").click(button="right")
        items = self.page.locator("#tabmenu button").all_inner_texts()
        self.assertNotIn("Rename group…", items)
        self.assertNotIn("Ungroup", items)
        self.assertIn("Fold", items)
        self.assertIn("Unfold all", items)

    # BUG: dash/page.py menuAt(): the Escape handler sits on #tabmenu, which never gets focus, so Escape leaves menus open
    @unittest.expectedFailure
    def test_menu_closes_on_escape(self) -> None:
        self.shells(1)
        self.label("t:shell").click(button="right")
        expect(self.page.locator("#tabmenu")).to_be_visible()
        self.page.keyboard.press("Escape")
        expect(self.page.locator("#tabmenu")).to_be_hidden(timeout=1000)

    def test_folded_group_shows_busy_and_bell(self) -> None:
        (a,) = self.shells(1)
        self.label("t:shell").click()  # fold: the label still shows a tab's state
        self.page.evaluate(
            "id => { const t = terms[id]; t.busy = true; t.agent = 'claude'; t.cmd = 'claude'; tabInfo(t); }",
            a,
        )
        expect(self.label("t:shell")).to_have_class(re.compile(r"\bbusy\b"))
        self.page.evaluate(
            "id => { const t = terms[id]; t.ask = true; tabInfo(t); }", a
        )
        expect(self.label("t:shell")).to_have_class(re.compile(r"\bbell\b"))
        expect(self.label("t:shell")).not_to_have_class(re.compile(r"\bbusy\b"))


class TabMenuTest(TabTest):
    """The tab menu: pin, new group, move to a group, remove from group, tab height."""

    def test_pin_unpin(self) -> None:
        _a, b = self.shells(2)
        self.menu(b, "Pin")
        expect(self.tab(b)).to_have_class(re.compile(r"\bpinned\b"))
        self.assertEqual(self.ts()["pin"], [b])
        self.assertEqual(
            self.ids()[0], b
        )  # pinned tabs come right after the fixed ones
        self.assertEqual(self.tab(b).get_attribute("data-grp"), "")
        self.menu(b, "Unpin")
        expect(self.tab(b)).not_to_have_class(re.compile(r"\bpinned\b"))
        self.assertEqual(self.ts()["pin"], [])

    def test_pinned_tab_leaves_its_group_section(self) -> None:
        a, b = self.shells(2)
        self.group_of(a, b, "Pg")
        self.menu(a, "Pin")
        expect(self.label("m:Pg").locator(".gc")).to_have_text("1")
        self.assertEqual(self.tab(a).get_attribute("data-grp"), "")

    def test_add_to_new_group_then_move_and_remove(self) -> None:
        a, b = self.shells(2)
        self.menu(a, "Add to new group")
        self.name_group("Menu")
        expect(self.label("m:Menu")).to_be_visible()
        self.tab(b).click(button="right")
        self.page.locator("#tabmenu button", has_text="Move to Menu").click()
        expect(self.label("m:Menu").locator(".gc")).to_have_text("2")
        self.tab(b).click(button="right")
        expect(
            self.page.locator("#tabmenu button", has_text="Move to Menu")
        ).to_have_count(0)  # its own group is not offered
        self.page.locator("#tabmenu button", has_text="Remove from group").click()
        self.assertEqual(self.ts()["grp"], {a: "Menu"})
        self.menu(a, "Remove from group")
        expect(self.label("m:Menu")).to_have_count(0)

    def test_tab_height_slider(self) -> None:
        (a,) = self.shells(1)
        self.tab(a).click(button="right")
        self.page.locator("#tabmenu input[type=range]").fill("50")
        self.assertEqual(
            self.page.evaluate(
                "getComputedStyle(document.documentElement).getPropertyValue('--tabh').trim()"
            ),
            "50px",
        )
        self.assertEqual(self.ts()["tabh"], 50)
        self.page.reload()
        self.assertEqual(
            self.page.evaluate(
                "getComputedStyle(document.documentElement).getPropertyValue('--tabh').trim()"
            ),
            "50px",
        )

    def test_fixed_tab_menu(self) -> None:
        self.page.locator("#tabs .tab.fixed[data-id=settings]").click(button="right")
        menu = self.page.locator("#tabmenu")
        expect(menu.locator("input[type=range]")).to_be_visible()
        expect(menu.locator("button")).to_have_count(
            0
        )  # no pin, groups or close for Dashboard and Settings

    def test_menu_closes_on_outside_click(self) -> None:
        (a,) = self.shells(1)
        self.tab(a).click(button="right")
        expect(self.page.locator("#tabmenu")).to_be_visible()
        self.page.locator("header").click(position={"x": 400, "y": 5})
        expect(self.page.locator("#tabmenu")).to_be_hidden()


class KeysTest(TabTest):
    """Ctrl+Alt+1…9 opens tab N; Ctrl+Alt+[ and ] go to the previous and next tab (wrapping); numbers shown on tabs.
    Alt alone is left to the browser (Firefox switches its tabs with it on Linux)."""

    def visible(self) -> list[str]:
        return self.page.evaluate(
            "[...document.querySelectorAll('#tabs .tab:not(.fixed):not(.hide):not(.fold)')].map(t => t.dataset.id)"
        )

    def all_ids(self) -> list[str]:
        return self.page.evaluate(
            "[...document.querySelectorAll('#tabs .tab')].map(t => t.dataset.id)"
        )

    def test_digit(self) -> None:
        self.shells(2)
        self.page.locator("#tabs .tab.fixed").first.click()
        vis = self.visible()
        self.page.keyboard.press("Control+Alt+Digit1")
        self.assertEqual(self.active(), vis[0])
        self.page.keyboard.press("Control+Alt+Digit2")
        self.assertEqual(self.active(), vis[1])
        k = self.tab(vis[0]).locator(".kbd")
        expect(k).to_have_text("Ctrl+Alt+1")
        self.assertEqual(
            k.evaluate("k => k.title || k.dataset.tip"), "Ctrl + Alt + 1 opens this tab"
        )

    def test_digit_past_the_end(self) -> None:
        self.shells(1)
        if len(self.visible()) >= 9:
            self.skipTest("9 or more tabs open")
        self.page.locator("#tabs .tab.fixed").first.click()
        start = self.active()
        self.page.keyboard.press("Control+Alt+Digit9")
        self.assertEqual(self.active(), start)

    def test_brackets_wrap(self) -> None:
        self.shells(1)
        ids = self.all_ids()
        self.page.locator(f"#tabs .tab[data-id='{ids[0]}']").click()
        self.page.keyboard.press("Control+Alt+BracketLeft")
        self.assertEqual(self.active(), ids[-1])
        self.page.keyboard.press("Control+Alt+BracketRight")
        self.assertEqual(self.active(), ids[0])
        self.page.keyboard.press("Control+Alt+BracketRight")
        self.assertEqual(self.active(), ids[1])

    def test_keys_reach_past_a_focused_terminal(self) -> None:
        _a, b = self.shells(2)
        self.page.evaluate("id => terms[id].term.focus()", b)
        self.page.keyboard.press("Control+Alt+BracketLeft")
        self.assertEqual(self.active(), self.all_ids()[self.all_ids().index(b) - 1])

    def test_other_keys_pass(self) -> None:
        self.shells(1)
        start = self.active()
        for key in ("Alt+Digit1", "Alt+BracketLeft", "Control+Alt+KeyX", "Meta+Control+Alt+Digit1", "Digit1"):
            self.page.keyboard.press(key)
            self.assertEqual(self.active(), start, key)


class MacKeysTest(TabTest):
    """On a Mac, Option+1…9 and Option+[ / ] (Ctrl must be off); tabs show ⌥N."""

    def setUp(self) -> None:
        super().setUp()
        self.page.add_init_script(
            "Object.defineProperty(navigator, 'userAgentData', {get: () => ({platform: 'macOS'})})"
        )
        self.page.reload()

    def test_option_digit(self) -> None:
        self.shells(1)
        vis = KeysTest.visible(self)
        self.page.locator("#tabs .tab.fixed").first.click()
        self.page.keyboard.press("Alt+Digit1")
        self.assertEqual(self.active(), vis[0])
        k = self.tab(vis[0]).locator(".kbd")
        expect(k).to_have_text("⌥1")
        self.assertEqual(k.evaluate("k => k.title || k.dataset.tip"), "Option + 1 opens this tab")
        start = self.active()
        self.page.keyboard.press("Control+Alt+Digit2")
        self.assertEqual(self.active(), start)
        self.page.keyboard.press("Alt+BracketRight")
        self.assertNotEqual(self.active(), start)


class BarTest(TabTest):
    """The tab bar's edge (#vgrip): drag to resize, narrower than 90 px folds it; Settings → Tab bar."""

    def tw(self) -> str:
        return self.page.evaluate("document.body.style.getPropertyValue('--tw')")

    def grip_to(self, x: int) -> None:
        g = self.page.locator("#vgrip").bounding_box()
        self.page.mouse.move(g["x"] + g["width"] / 2, g["y"] + 50)
        self.page.mouse.down()
        self.page.mouse.move(x, g["y"] + 50, steps=4)
        self.page.mouse.up()

    def test_resize(self) -> None:
        self.grip_to(300)
        self.assertEqual(self.tw(), "300px")
        self.assertEqual(self.ts()["w"], 300)
        self.page.reload()
        self.assertEqual(self.tw(), "300px")

    def test_resize_limits(self) -> None:
        self.grip_to(900)
        self.assertEqual(self.tw(), "600px")
        self.grip_to(100)
        self.assertEqual(self.tw(), "120px")

    def test_narrow_folds_and_wide_unfolds(self) -> None:
        self.grip_to(60)
        expect(self.page.locator("body")).to_have_class(re.compile(r"\btabsmini\b"))
        self.assertEqual(self.tw(), "52px")
        self.assertTrue(self.ts()["mini"])
        self.grip_to(250)
        expect(self.page.locator("body")).not_to_have_class(re.compile(r"\btabsmini\b"))
        self.assertEqual(self.tw(), "250px")

    def section(self, title: str):
        self.page.locator("#tabs .tab.fixed[data-id=settings]").click()
        return self.page.locator(f".setsec:has(h3:text-is('{title}'))")

    def test_settings_fold(self) -> None:
        sec = self.section("Tab bar")
        box = sec.locator("[data-k=mini]")
        expect(box).not_to_be_checked()
        box.check()
        expect(self.page.locator("body")).to_have_class(re.compile(r"\btabsmini\b"))
        box.uncheck()
        expect(self.page.locator("body")).not_to_have_class(re.compile(r"\btabsmini\b"))

    def test_settings_tab_height(self) -> None:
        sec = self.section("Tab bar")
        sec.locator("[data-k=tabh]").fill("60")
        self.assertEqual(self.ts()["tabh"], 60)
        self.assertEqual(
            self.page.evaluate(
                "document.documentElement.style.getPropertyValue('--tabh')"
            ),
            "60px",
        )
        self.page.reload()
        self.page.locator("#tabs .tab.fixed[data-id=settings]").click()
        expect(
            self.page.locator(".setsec:has(h3:text-is('Tab bar')) [data-k=tabh]")
        ).to_have_value("60")


class PageSettingsTest(PageTest):
    """Settings → Page: theme, text size and font, kept in localStorage."""

    def setUp(self) -> None:
        super().setUp()
        self.page.locator("#tabs .tab.fixed[data-id=settings]").click()
        self.sec = self.page.locator(".setsec:has(h3:text-is('Page'))")

    def var(self, name: str) -> str:
        return self.page.evaluate(
            f"document.documentElement.style.getPropertyValue('{name}')"
        )

    def test_text_size(self) -> None:
        self.sec.locator("[data-k=size]").fill("120")
        expect(self.sec.locator("[data-v]")).to_have_text(" 120%")
        self.assertEqual(self.var("--fs"), "1.2")
        self.assertEqual(
            json.loads(self.page.evaluate("localStorage.getItem('pageText')"))["size"],
            120,
        )
        self.page.reload()
        self.assertEqual(self.var("--fs"), "1.2")

    def test_font(self) -> None:
        sel = self.sec.locator("[data-k=font]")
        fonts = sel.locator("option").all_inner_texts()
        self.assertEqual(fonts[0], "System")
        self.assertIn(
            "JetBrainsMono NF", fonts
        )  # served by the dashboard, so always there
        sel.select_option("JetBrainsMono NF")
        self.assertIn('"JetBrainsMono NF"', self.var("--uifont"))
        sel.select_option("")
        self.assertEqual(self.var("--uifont"), "")

    def test_theme_dark_and_light(self) -> None:
        sel = self.sec.locator("[data-k=theme]")
        sel.select_option("dark")
        expect(self.page.locator("body")).not_to_have_class(re.compile(r"\bwhite\b"))
        self.assertEqual(
            self.page.evaluate("document.documentElement.style.colorScheme"), "dark"
        )
        # the dark theme is gray (zinc), not blue
        self.assertEqual(
            self.page.evaluate(
                "getComputedStyle(document.body).getPropertyValue('--tbg').trim()"
            ),
            "#111114",
        )
        sel.select_option("white")
        expect(self.page.locator("body")).to_have_class(re.compile(r"\bwhite\b"))
        self.assertEqual(
            self.page.evaluate(
                "getComputedStyle(document.body).getPropertyValue('--tbg').trim()"
            ),
            "#fdfdfc",
        )
        sel.select_option("system")
        self.assertEqual(
            self.page.evaluate("document.documentElement.style.colorScheme"),
            "light dark",
        )

    def test_system_theme_follows_os(self) -> None:
        self.page.emulate_media(color_scheme="dark")
        self.sec.locator("[data-k=theme]").select_option("system")
        expect(self.page.locator("body")).not_to_have_class(re.compile(r"\bwhite\b"))
        self.page.emulate_media(color_scheme="light")
        expect(self.page.locator("body")).to_have_class(re.compile(r"\bwhite\b"))
