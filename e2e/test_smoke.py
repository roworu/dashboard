from e2e import PageTest, expect


class SmokeTest(PageTest):
    """The page loads with its header and first board."""

    def test_loads(self) -> None:
        expect(self.page.locator("#wsname")).to_have_text("ws")
        expect(self.page.locator("#tabs .tab.active")).to_be_visible()
