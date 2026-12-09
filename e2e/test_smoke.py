from e2e import PageTest, expect


class SmokeTest(PageTest):
    """The page loads with its bar and first view."""

    def test_loads(self) -> None:
        expect(self.page.locator("#bar a[data-wspick]")).to_contain_text("ws")
        expect(self.page.locator("#bar a.on")).to_have_count(1)
        expect(self.page.locator("#view")).not_to_contain_text("loading…")
