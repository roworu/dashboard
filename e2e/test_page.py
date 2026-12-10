from e2e import PageTest, expect


class ViewsTest(PageTest):
    """The page: views, settings and terminals."""

    def test_page(self) -> None:
        p = self.page
        for v in ("Repos", "PRs", "Tasks", "Pages", "Links", "MCP"):
            expect(p.locator("#bar a", has_text=v)).to_be_visible()
        p.locator("#bar a", has_text="Tasks").click()
        expect(p.locator(".kanban .col h3")).to_have_count(4)
        p.click("#bar a[data-v=settings]")
        p.click("[data-setpane=look]")
        p.select_option("[data-set=theme]", "dark")
        expect(p.locator("html")).to_have_attribute("data-theme", "dark")
        p.click("[data-new=shell]")
        expect(p.locator("#terms .term:not([hidden]) .xterm")).to_be_visible()
        p.wait_for_function(
            "Object.values(terms).some(t => t.term.buffer.active.getLine(0)?.translateToString(true).trim())"
        )
        p.evaluate("""() => { window.sent = []; const f = window.fetch;
            window.fetch = (u, o) => { if (String(u).endsWith('/term/input')) sent.push(JSON.parse(o.body).data); return f(u, o); }; }""")
        p.locator("#terms .term:not([hidden]) textarea").focus()
        p.keyboard.press("Shift+Enter")
        p.wait_for_function(
            "sent.includes('\\x1b\\r')"
        )  # a new line in agent TUIs, not Enter
        p.reload()  # still dark: settings live in localStorage
        expect(p.locator("html")).to_have_attribute("data-theme", "dark")

    def test_tabs(self) -> None:
        """Pin and rename tabs from their right-click menu; Ctrl+Alt+N opens the Nth."""
        p = self.page
        for _ in range(2):
            n = p.locator("#tabs a.tab").count()
            p.click("[data-new=shell]")
            expect(p.locator("#tabs a.tab")).to_have_count(n + 1)
        keys = [p.locator("#tabs a.tab").nth(i).get_attribute("data-v") for i in range(n - 1, n + 1)]
        self.addCleanup(lambda: [self.post("/term/close", {"id": int(k[5:])}) for k in keys])
        tab = lambda k: p.locator(f"#tabs a.tab[data-v='{k}']")
        p.on("dialog", lambda d: d.accept("work"))
        tab(keys[1]).click(button="right")
        expect(p.locator("#menu button")).to_have_text(["Pin", "Rename…"])
        p.click("#menu [data-a=pin]")
        expect(p.locator("#tabs a.tab").first).to_have_attribute("data-v", keys[1])
        expect(p.locator("#menu")).to_be_hidden()
        tab(keys[0]).click(button="right")
        p.click("#menu [data-a=rename]")
        expect(tab(keys[0])).to_contain_text("work")
        p.keyboard.press("Control+Alt+1")
        self.assertEqual(p.evaluate("view"), keys[1])

    def test_dashboard_picker(self) -> None:
        """The workspace name opens the dashboard picker: this one is marked, a missing folder says so."""
        p = self.page
        expect(p.locator("#bar a[data-wspick]")).to_contain_text("ws")
        p.click("#bar a[data-wspick]")
        pick = p.locator("#wspick")
        expect(pick).to_be_visible()
        expect(pick.locator(".wsrow a.on")).to_contain_text("ws")
        pick.locator("[data-wsopen]").fill("/no/such/folder-e2e")
        pick.locator("[data-ws=open]").click()
        expect(p.locator("#msg.err")).to_contain_text("No such folder")
        p.click("#bar a[data-v=tasks]")  # a click outside closes it
        expect(pick).to_be_hidden()

    def test_settings_and_missing_tools(self) -> None:
        """Settings shows keys and version; views for tools that fail (fake gh, docker, podman) say why."""
        p = self.page
        p.click("#bar a[data-v=settings]")
        expect(p.locator(".setnav a")).to_have_text(["AI agent", "Appearance", "Terminal", "Storage", "VS Code", "About"])
        expect(p.locator(".setnav a.on")).to_have_text("AI agent")
        p.click("[data-setpane=store]")
        p.fill("[data-store]", "notes")
        p.click("[data-storeact]")
        expect(p.locator("#msg.err")).to_contain_text("Storage not saved")
        p.click("[data-setpane=about]")
        expect(p.locator("#view .srow.key").first).to_contain_text("Ctrl + Alt + 1…9")
        expect(p.locator("#view .aipanel")).to_have_count(0)  # one section at a time
        expect(p.locator("#view button[data-post='/update']")).to_be_visible()
        p.reload()
        p.click("#bar a[data-v=settings]")
        expect(p.locator(".setnav a.on")).to_have_text("About")  # the browser keeps the section
        p.click("#bar a[data-v=prs]")
        p.click("#bar [data-refresh]")  # skip the server cache: other tests may have filled it with fake PR data
        expect(p.locator("#view .err")).to_contain_text("gh: not available in e2e")
        p.click("#bar a[data-v=mcp]")
        expect(p.locator("#view pre.err")).to_have_text(["{}", "{}"])  # both fake agents answer "{}"
        p.click("#bar a[data-v=links]")
        expect(p.locator("#view")).to_contain_text("no links")
        p.click("[data-code]")
        expect(p.locator("#msg.err")).to_contain_text("VS Code: no container engine")
        expect(p.locator("#tabs a.tab[data-v^='code:']")).to_have_count(0)
