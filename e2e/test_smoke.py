from e2e import PageTest, expect


class SmokeTest(PageTest):
    """The page loads with its bar, the project column and the first view."""

    def test_loads(self) -> None:
        expect(self.page.locator("#tabs .proj[data-proj=ws] .pn")).to_have_text("ws")
        expect(self.page.locator("#bar a.on")).to_have_count(1)
        expect(self.page.locator("#view")).not_to_contain_text("loading…")
