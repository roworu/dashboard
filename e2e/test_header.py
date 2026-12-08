import re
import subprocess

from e2e import CODE, PageTest, expect


class HeaderTest(PageTest):
    """Header: help, refresh, health light, workspace menu, version, tab bar fold."""

    def test_help(self) -> None:
        self.page.click("header button[onclick='showHelp()']")
        d = self.page.locator("#helpdlg")
        expect(d).to_be_visible()
        expect(d).to_contain_text("Previous / next tab")
        d.get_by_role("button", name="Close").click()
        expect(d).to_be_hidden()

    def test_refresh(self) -> None:
        self.page.click("#refbtn")
        expect(self.page.locator("#refbtn")).not_to_have_class(
            re.compile(r"\bloading\b")
        )
        self.assertRegex(
            self.page.locator("#refbtn").evaluate("b => b.title || b.dataset.tip"),
            r"^Updated ",
        )

    def test_version(self) -> None:
        # shown only: a click would git pull this repository
        v = subprocess.run(
            ["git", "log", "-1", "--format=%h %cs"],
            cwd=CODE,
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip()
        expect(self.page.locator("#dver")).to_have_text(v)

    def test_health_goes_home(self) -> None:
        expect(self.page.locator("#health")).to_have_class(re.compile(r"\bhealth\b"))
        self.page.click(".tab.fixed[data-id=settings]")
        expect(self.page.locator("main#settings")).to_be_visible()
        self.page.click("#health")
        expect(self.page.locator(".tab.fixed.active")).to_have_attribute(
            "data-id", "dash"
        )
        expect(self.page.locator("main#dash")).to_be_visible()

    def test_ws_menu_lists_this_workspace(self) -> None:
        self.page.click("#wsname")
        m = self.page.locator("#tabmenu")
        expect(m.locator(".menu-h")).to_have_text("Dashboards")
        expect(m.locator(".wsgo.cur")).to_contain_text("ws")
        expect(m.locator(".wsgo.cur .wdot.on")).to_have_count(1)

    def test_ws_menu_open_missing_folder(self) -> None:
        self.page.click("#wsname")
        inp = self.page.locator("#tabmenu .wsopen input")
        inp.fill("/no/such/folder-e2e")
        inp.press("Enter")
        expect(self.page.locator("#toasts .toast.err")).to_contain_text(
            "No such folder"
        )

    def test_fold_tab_bar(self) -> None:
        self.page.click("#tabfold")
        expect(self.page.locator("body")).to_have_class(re.compile(r"\btabsmini\b"))
        self.page.reload()  # kept in localStorage
        expect(self.page.locator("body")).to_have_class(re.compile(r"\btabsmini\b"))
        self.page.click("#tabfold")
        expect(self.page.locator("body")).not_to_have_class(re.compile(r"\btabsmini\b"))


class DegradedPanelTest(PageTest):
    """Panels and tabs for missing tools (fake gh, docker, podman fail; no Jira site, no ssh hosts) show why, without JS errors."""

    def panel(self, pid: str):
        return self.page.locator(f"main#dash .grid-stack-item[gs-id={pid}] .sb")

    def test_prs_without_gh(self) -> None:
        self.page.click("#refbtn")  # skip the server cache: other tests may have filled it with fake PR data
        expect(self.panel("github-prs").locator(".err")).to_contain_text(
            "gh: not available in e2e"
        )

    def test_jira_without_site(self) -> None:
        expect(self.panel("jira-jira")).to_contain_text("Set site")

    def test_mcp_unparsed(self) -> None:
        expect(self.panel("claude-mcp").locator("pre.err")).to_have_text("{}")

    def test_links_empty(self) -> None:
        expect(self.panel("links-links").locator("ul.links")).to_have_count(1)
        expect(self.panel("links-links").locator("ul.links li")).to_have_count(0)

    def test_vscode_without_engine(self) -> None:
        self.page.click(".newtab")
        self.page.locator("#tabmenu .ntitem", has_text="Code").click()
        expect(self.page.locator("#toasts .toast.err")).to_contain_text(
            "VS Code: no container engine"
        )
        expect(self.page.locator(".tab[data-kind=code]")).to_have_count(0)

    def test_ssh_without_hosts(self) -> None:
        self.page.click(".newtab")
        self.page.locator("#tabmenu .ntitem", has_text="SSH host").click()
        expect(self.page.locator("#tabmenu")).to_contain_text(
            "no hosts in ~/.ssh/config"
        )
