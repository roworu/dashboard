import json
import shutil
import unittest
from pathlib import Path
from unittest import mock

from dash import core, projects
from tests import TMP


def ext(name: str, **attrs) -> object:
    return mock.Mock(__name__=f"dash.ext.{name}", spec=["__name__", *attrs], **attrs)


class Base(unittest.TestCase):
    """A temp list file, no open projects and folders a, b; hooks recorded in self.calls."""

    def setUp(self) -> None:
        self.dir = TMP / "projects"
        (self.dir / "a").mkdir(parents=True)
        (self.dir / "b").mkdir()
        self.addCleanup(shutil.rmtree, self.dir)
        self.calls: list[tuple[str, str]] = []
        mod = ext("x", project_open=lambda s: self.calls.append(("open", s)), project_close=lambda s: self.calls.append(("close", s)))
        for p in (
            mock.patch.object(projects, "LIST", self.dir / "projects.json"),
            mock.patch.object(projects, "OLD", self.dir / "workspaces.json"),
            mock.patch.object(core, "STATE_FILE", self.dir / "state.json"),
            mock.patch.dict(core.PROJECTS, clear=True),
            mock.patch.object(core, "EXTS", [mod]),
        ):
            p.start()
            self.addCleanup(p.stop)

    def path(self, name: str) -> str:
        return str(self.dir / name)


class Slugs(Base):
    """new_slug: the folder name, -2, -3 when taken."""

    def test_dedupe(self) -> None:
        ps = [{"slug": "app"}, {"slug": "app-2"}]
        self.assertEqual(projects.new_slug(Path("/x/App"), []), "app")
        self.assertEqual(projects.new_slug(Path("/x/app"), ps), "app-3")
        self.assertEqual(projects.new_slug(Path("/x/My Proj"), ps), "my-proj")


class Migrate(Base):
    """migrate() takes over the hub's workspace list and page settings once."""

    def test_from_workspaces(self) -> None:
        projects.OLD.write_text(json.dumps({"workspaces": [{"path": self.path("a"), "port": 1}, {"path": self.path("b"), "port": 2}]}))
        st = self.dir / "a" / ".dashboard" / "state.json"
        st.parent.mkdir()
        st.write_text(json.dumps({"agent": "pi", "mcp_off": ["claude"], "pr_hidden": ["o/r#1"], "side": {"3": "tasks"}}))
        projects.migrate()
        self.assertEqual(projects.load(), [{"path": self.path("a"), "slug": "a", "open": True}, {"path": self.path("b"), "slug": "b", "open": True}])
        self.assertEqual(json.loads(core.STATE_FILE.read_text()), {"agent": "pi", "mcp_off": ["claude"], "pr_hidden": ["o/r#1"]})
        projects.OLD.write_text(json.dumps({"workspaces": []}))
        projects.migrate()  # once: the list exists now
        self.assertEqual(len(projects.load()), 2)

    def test_nothing_or_broken(self) -> None:
        projects.migrate()
        self.assertFalse(projects.LIST.exists())
        projects.OLD.write_text("{")
        projects.migrate()
        self.assertEqual(projects.load(), [])


class OpenClose(Base):
    """open_project, close_project, remove, listing, start and sse."""

    def test_open_by_path(self) -> None:
        r = core.POST["/projects/open"]({"path": self.path("a") + "/"})
        self.assertEqual(r, {"project": "a"})
        self.assertEqual(core.PROJECTS, {"a": self.dir / "a"})
        self.assertEqual(self.calls, [("open", "a")])
        self.assertEqual(projects.open_project({"path": self.path("a")}), {"project": "a"})  # already open: no hooks again
        self.assertEqual(self.calls, [("open", "a")])
        self.assertEqual(projects.open_project({"path": self.path("none")})["toast"]["title"], "No such folder")

    def test_same_name(self) -> None:
        (self.dir / "b" / "a").mkdir()
        projects.open_project({"path": self.path("a")})
        self.assertEqual(projects.open_project({"path": self.path("b/a")}), {"project": "a-2"})
        self.assertEqual(set(core.PROJECTS), {"a", "a-2"})

    def test_close_reopen_remove(self) -> None:
        projects.open_project({"path": self.path("a")})
        projects.open_project({"path": self.path("b")})
        r = core.POST["/projects/close"]({"slug": "a"})
        self.assertEqual(r["toast"]["title"], "Closed a")
        self.assertEqual(list(core.PROJECTS), ["b"])
        self.assertEqual([(p["slug"], p["open"]) for p in projects.listing()], [("a", False), ("b", True)])
        self.assertEqual(projects.open_project({"slug": "a"}), {"project": "a"})
        r = core.POST["/projects/remove"]({"slug": "a"})
        self.assertEqual(r["toast"]["title"], "Removed a")
        self.assertEqual([p["slug"] for p in projects.load()], ["b"])
        self.assertEqual(self.calls, [("open", "a"), ("open", "b"), ("close", "a"), ("open", "a"), ("close", "a")])
        self.assertEqual(projects.close_project({"slug": "a"})["toast"]["kind"], "err")
        self.assertEqual(projects.open_project({"slug": "a"})["toast"]["title"], "unknown project: a")

    def test_close_hook_fails(self) -> None:
        projects.open_project({"path": self.path("a")})
        core.EXTS.append(ext("y", project_close=lambda s: 1 / 0))
        with mock.patch("builtins.print") as pr:
            projects.close_project({"slug": "a"})
        self.assertIn("ZeroDivisionError", pr.call_args[0][0])
        self.assertEqual(core.PROJECTS, {})

    def test_listing(self) -> None:
        projects.open_project({"path": self.path("a")})
        shutil.rmtree(self.dir / "b")
        projects.save([*projects.load(), {"path": self.path("b"), "slug": "b", "open": True}])
        with mock.patch("pathlib.Path.home", return_value=self.dir):
            self.assertEqual(core.GET["/projects"]({}), [
                {"slug": "a", "name": "a", "path": self.path("a"), "open": True, "short": "~/a", "exists": True},
                {"slug": "b", "name": "b", "path": self.path("b"), "open": False, "short": "~/b", "exists": False},
            ])

    def test_start(self) -> None:
        projects.save([{"path": self.path("a"), "slug": "a", "open": True}, {"path": self.path("b"), "slug": "b", "open": False},
                       {"path": self.path("gone"), "slug": "gone", "open": True}])
        (self.dir / "c").mkdir()
        projects.start(self.path("c"))
        self.assertEqual(core.PROJECTS, {"c": self.dir / "c", "a": self.dir / "a"})  # not closed or missing ones
        self.assertEqual(sorted(self.calls), [("open", "a"), ("open", "c")])
        with mock.patch("builtins.print") as pr:
            projects.start(self.path("none"))
        self.assertEqual(pr.call_args[0][0], "No such folder")

    def test_sse(self) -> None:
        client: dict = {}
        self.assertEqual(projects.sse(client), [("projects", [])])
        self.assertEqual(projects.sse(client), [])
        projects.open_project({"path": self.path("a")})
        self.assertEqual([p["slug"] for p in projects.sse(client)[0][1]], ["a"])
        self.assertEqual(projects.sse(client), [])


class Helpers(Base):
    """Project paths in multi mode: split, path, rel, join, project_of, ident, rules, mcp_server, root target."""

    def setUp(self) -> None:
        super().setUp()
        (self.dir / "a" / "inner").mkdir()
        core.PROJECTS.update(a=self.dir / "a", inner=self.dir / "a" / "inner")
        self.h = self.dir / "store"
        p = mock.patch.dict(core.HOMES, {"a": self.h / "a", "inner": self.h / "a" / "inner"}, clear=True)
        p.start()
        self.addCleanup(p.stop)

    def test_paths(self) -> None:
        self.assertEqual(core.join("a", "x/y.md"), "a/x/y.md")
        self.assertEqual(core.split("a/x/y.md"), ("a", "x/y.md"))
        self.assertEqual(core.path("a/x/y.md"), self.h / "a" / "x" / "y.md")  # in the project's store folder
        self.assertEqual(core.path("a"), self.h / "a")
        with self.assertRaisesRegex(ValueError, "unknown project: zz"):
            core.path("zz/x")
        self.assertEqual(core.rel(self.h / "a" / "x.md"), "a/x.md")
        self.assertEqual(core.rel(self.h / "a" / "inner" / "x.md"), "inner/x.md")  # the deepest one
        self.assertEqual(core.rel(self.h / "a"), "a")
        with self.assertRaises(ValueError):
            core.rel(self.dir / "a" / "x.md")  # the project folder holds no data

    def test_project_of(self) -> None:
        self.assertEqual(core.project_of(self.dir / "a" / "inner" / "x"), "inner")
        self.assertEqual(core.project_of(str(self.dir / "a")), "a")
        self.assertIsNone(core.project_of(self.dir / "b"))
        self.assertIsNone(core.project_of(None))

    def test_names(self) -> None:
        self.assertEqual(core.ident("a"), "a")
        self.assertEqual(core.notes_file("a"), self.h / "a" / "agent-notes.md")
        self.assertEqual(core.rules("a"), core.STATE_DIR / "agent-prompts" / "a.md")
        self.assertEqual(core.mcp_server("a")["args"][-2:], ["--mcp", str(self.dir / "a")])
        t = core.target("root", "inner")
        self.assertEqual((t.cwd, t.title), (self.dir / "a" / "inner", "inner"))
        with self.assertRaisesRegex(ValueError, "unknown project"):
            core.target("root", "zz")

    def test_single(self) -> None:
        core.single(self.dir / "a")
        self.assertEqual(core.PROJECTS, {"": self.dir / "a"})
        self.assertEqual(core.join("", "x.md"), "x.md")
        self.assertEqual(core.split("a/x.md"), ("", "a/x.md"))  # plain paths in the one project
        self.assertEqual(core.HOMES, {})
        core.HOMES[""] = self.h / "a"
        self.assertEqual(core.rel(self.h / "a" / "x.md"), "x.md")
        self.assertEqual(core.ident(""), "a")
        self.assertEqual(core.slug_of(Path("/x/My Proj!")), "my-proj")
        self.assertEqual(core.slug_of(Path("/")), "root")



class Pick(unittest.TestCase):
    """pick_folder asks the system's folder picker; pick_project opens what it answers."""

    def test_pickers(self) -> None:
        done = mock.Mock(returncode=0, stdout="/x/y\n")
        with mock.patch.object(projects.sys, "platform", "linux"), mock.patch.object(projects.shutil, "which", side_effect=lambda c: c == "zenity"), \
                mock.patch.object(projects.subprocess, "run", return_value=done) as run:
            self.assertEqual(projects.pick_folder(), "/x/y")
            self.assertEqual(run.call_args[0][0][0], "zenity")
            run.return_value = mock.Mock(returncode=1, stdout="")
            self.assertEqual(projects.pick_folder(), "")  # cancelled
        with mock.patch.object(projects.sys, "platform", "linux"), mock.patch.object(projects.shutil, "which", return_value=None):
            self.assertIsNone(projects.pick_folder())
        with mock.patch.object(projects.sys, "platform", "darwin"), mock.patch.object(projects.subprocess, "run", return_value=done) as run:
            self.assertEqual(projects.pick_folder(), "/x/y")
            self.assertEqual(run.call_args[0][0][0], "osascript")

    def test_pick_project(self) -> None:
        with mock.patch.object(projects, "pick_folder", return_value=None):
            self.assertEqual(projects.pick_project({}), {"nopicker": True})
        with mock.patch.object(projects, "pick_folder", return_value=""):
            self.assertEqual(projects.pick_project({}), {})
        with mock.patch.object(projects, "pick_folder", return_value="/x"), mock.patch.object(projects, "open_project", return_value={"project": "x"}) as o:
            self.assertEqual(projects.pick_project({}), {"project": "x"})
        o.assert_called_once_with({"path": "/x"})


if __name__ == "__main__":
    unittest.main()
