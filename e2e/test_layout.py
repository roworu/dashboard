"""Placement checks: measure where parts of the page sit (boxes from getBoundingClientRect), so a mispositioned icon,
dot or control fails a test instead of passing because its text is right."""

from e2e import PageTest, expect

# Every shown element under a root, outside its parent's box by more than 1px; `skip` matches elements (and their
# descendants) that sit outside on purpose (popovers, menus). Returns "<tag.class> outside <tag.class>" lines.
OUTSIDE_JS = """([root, skip]) => {
  const name = el => el.tagName.toLowerCase() + (el.classList.length ? '.' + [...el.classList].join('.') : '');
  const out = [];
  for (const el of [...document.querySelectorAll(root)].flatMap(x => [...x.querySelectorAll('*')])) {
    if (skip && el.closest(skip)) continue;
    const r = el.getBoundingClientRect(), p = el.parentElement.getBoundingClientRect();
    if (!r.width || !r.height || getComputedStyle(el).visibility === 'hidden') continue;
    if (r.left < p.left - 1 || r.right > p.right + 1 || r.top < p.top - 1 || r.bottom > p.bottom + 1)
      out.push(`${name(el)} outside ${name(el.parentElement)}`);
  }
  return out;
}"""
BOX_JS = "el => { const r = el.getBoundingClientRect(); return {l: r.left, r: r.right, t: r.top, b: r.bottom, x: (r.left + r.right) / 2, y: (r.top + r.bottom) / 2}; }"


class LayoutTest(PageTest):
    """The tabs column (with a tree of started tabs), the top bar and Settings keep their parts in place."""

    def box(self, loc) -> dict:
        return loc.evaluate(BOX_JS)

    def outside(self, root: str, skip: str = "") -> list[str]:
        return self.page.evaluate(OUTSIDE_JS, [root, skip])

    def tree(self) -> list[str]:
        """Three shell tabs shown as parent, child and grandchild (as if each started the next); their keys."""
        p = self.page
        keys = []
        for _ in range(3):
            n = p.locator("#tabs a.tab").count()
            p.click("[data-term-new=shell]")
            expect(p.locator("#tabs a.tab")).to_have_count(n + 1)
            keys.append(p.locator("#tabs a.tab").nth(n).get_attribute("data-v"))
        self.addCleanup(lambda: [self.post("/term/close", {"id": int(k[5:])}) for k in keys])
        p.evaluate("ks => { TABS[ks[1]].parent = TABS[ks[0]].session; TABS[ks[2]].parent = TABS[ks[1]].session; "
                   "TABS[ks[0]].name = 'a long name that does not fit the column at all'; bar(); }", keys)
        expect(p.locator("#tabs a.tab.sub")).to_have_count(2)
        return keys

    def test_tab_tree(self) -> None:
        p = self.page
        keys = self.tree()
        tab = lambda k: p.locator(f"#tabs a.tab[data-v='{k}']")
        p.locator("#bar a[data-v=settings]").click()  # no tab is on: plain tab boxes
        tabs = [self.box(tab(k)) for k in keys]
        dots = [self.box(tab(k).locator(".tdot")) for k in keys]
        for i in (0, 1):  # parent and child have a chevron
            chev = self.box(tab(keys[i]).locator(".tf"))
            self.assertGreaterEqual(chev["l"], tabs[i]["l"], f"chevron {i} sticks out of its tab on the left")
            self.assertLessEqual(chev["r"], dots[i]["l"], f"chevron {i} overlaps its dot")
            self.assertAlmostEqual(chev["y"], dots[i]["y"], delta=1.5, msg=f"chevron {i} is not level with its dot")
        self.assertAlmostEqual(dots[1]["l"] - dots[0]["l"], 14, delta=0.5, msg="child indent")
        self.assertAlmostEqual(dots[2]["l"] - dots[1]["l"], 14, delta=0.5, msg="grandchild indent")
        first = self.box(p.locator("#tabs a.tab").first.locator(".tdot"))
        self.assertAlmostEqual(dots[0]["l"], first["l"], delta=0.5, msg="a parent's dot is not in line with other tabs' dots")
        pf, tf = self.box(p.locator("#tabs .ph .pf .ic").first), self.box(tab(keys[0]).locator(".tf .ic"))
        self.assertAlmostEqual(tf["x"], pf["x"], delta=3, msg="a tab's chevron is not under the project's chevron")
        tab(keys[0]).locator(".tf").click()  # fold: the chevron turns in place
        expect(tab(keys[0]).locator(".tf.fold")).to_have_count(1)
        p.wait_for_timeout(150)  # the turn's transition
        folded = self.box(tab(keys[0]).locator(".tf .ic"))
        self.assertAlmostEqual(folded["x"], tf["x"], delta=1, msg="the folded chevron moved sideways")
        self.assertAlmostEqual(folded["y"], tf["y"], delta=1, msg="the folded chevron moved up or down")
        self.assertEqual(self.outside("#tabs", "#tabs .proj .pb"), [])

    def test_bar(self) -> None:
        p = self.page
        p.evaluate("upd = {new: ['abc 2026-01-01 00:00 new']}; updAt = Date.now(); bar();")  # an update waits: the dot shows
        b, dot = self.box(p.locator("#bar .upd > button")), self.box(p.locator("#bar .upd .dot"))
        self.assertTrue(b["l"] <= dot["l"] and dot["r"] <= b["r"] + 1 and b["t"] <= dot["t"] and dot["b"] <= b["b"], "the update dot is outside its button")
        self.assertGreater(dot["x"], b["x"], "the update dot is not on the right half")
        self.assertLess(dot["y"], b["y"], "the update dot is not on the top half")
        bar = self.box(p.locator("#bar"))
        for el in p.locator("#bar > *").all():
            if el.is_visible():
                x = self.box(el)
                self.assertTrue(bar["t"] <= x["t"] and x["b"] <= bar["b"], f"{el.evaluate('e => e.className')} sticks out of the bar")
        self.assertEqual(self.outside("#bar", "#bar .pop"), [])

    def test_settings(self) -> None:
        """Each Settings pane: no part sticks out of its row or card; the page does not scroll sideways."""
        p = self.page
        p.locator("#bar a[data-v=settings]").click()
        for pane in p.locator(".setnav a").all():
            name = pane.inner_text()
            pane.click()
            expect(p.locator(".setnav a.on")).to_have_text(name)
            p.wait_for_timeout(100)  # panes that load data draw after it comes
            self.assertEqual(self.outside("#view .group"), [], name)
            self.assertLessEqual(p.evaluate("document.documentElement.scrollWidth"), p.evaluate("innerWidth"), f"{name} scrolls sideways")
