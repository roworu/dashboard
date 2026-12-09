import json
import shutil
import unittest
import urllib.error
from unittest import mock

from dash import core
from dash.ext import vscode
from tests import TMP


class Base(unittest.TestCase):
    """Empty editor list and a temp folder per test."""

    def setUp(self) -> None:
        p = mock.patch.dict(vscode.EDITORS, clear=True)
        p.start()
        self.addCleanup(p.stop)
        self.folder = TMP / "vs" / "My Proj"
        self.folder.mkdir(parents=True, exist_ok=True)
        self.addCleanup(shutil.rmtree, TMP / "vs", ignore_errors=True)


class Runtime(unittest.TestCase):
    """runtime() picks the first engine that answers."""

    def test_docker(self) -> None:
        with (
            mock.patch("shutil.which", return_value="/x"),
            mock.patch.object(vscode, "run", return_value=(0, "")) as r,
        ):
            self.assertEqual(vscode.runtime(), "docker")
        r.assert_called_once_with(["docker", "info"], timeout=20)

    def test_podman(self) -> None:
        with (
            mock.patch(
                "shutil.which", side_effect=lambda c: "/x" if c == "podman" else None
            ),
            mock.patch.object(vscode, "run", return_value=(0, "")),
        ):
            self.assertEqual(vscode.runtime(), "podman")

    def test_engine_down(self) -> None:
        with (
            mock.patch("shutil.which", return_value="/x"),
            mock.patch.object(vscode, "run", return_value=(1, "")),
        ):
            self.assertIsNone(vscode.runtime())

    def test_none(self) -> None:
        with mock.patch("shutil.which", return_value=None):
            self.assertIsNone(vscode.runtime())


class FreePort(unittest.TestCase):
    """free_port() returns a usable port."""

    def test_port(self) -> None:
        self.assertTrue(0 < vscode.free_port() < 65536)


class StartCode(Base):
    """start_code() opens a tab and starts the container thread once per folder."""

    def test_unknown_kind(self) -> None:
        self.assertEqual(vscode.start_code("nope", "x")["toast"]["kind"], "err")

    def test_no_folder(self) -> None:
        with mock.patch.object(vscode, "target", return_value=core.Target(None, "pr")):
            self.assertEqual(
                vscode.start_code("pr", "1")["toast"]["title"], "no folder for pr 1"
            )

    def test_starts_once(self) -> None:
        with (
            mock.patch.object(
                vscode, "target", return_value=core.Target(self.folder, "proj")
            ),
            mock.patch("threading.Thread") as th,
        ):
            r1 = vscode.POST["/code"]({"kind": "repo", "name": "proj"})
            r2 = vscode.start_code("repo", "proj")
        self.assertEqual(r1, r2)
        name = r1["editor"]
        self.assertTrue(name.startswith(f"{vscode.CODE_LABEL}-code-my-proj-"))
        self.assertEqual(len(name.rsplit("-", 1)[1]), 6)
        th.assert_called_once()
        self.assertEqual(
            th.call_args.kwargs["args"], (name, "proj", self.folder.resolve())
        )
        e = vscode.EDITORS[name]
        self.assertEqual(
            (e["title"], e["folder"], e["url"]),
            ("proj", str(self.folder.resolve()), ""),
        )
        self.assertEqual(e["step"], "Checking the container engine")

    def test_root_target(self) -> None:
        with mock.patch("threading.Thread"):
            r = vscode.start_code("root", "")
        self.assertIn(r["editor"], vscode.EDITORS)


class Steps(Base):
    """code_step() and code_fail() update the tab."""

    def test_step(self) -> None:
        vscode.EDITORS["c"] = {"step": ""}
        self.assertTrue(vscode.code_step("c", "go"))
        self.assertEqual(vscode.EDITORS["c"]["step"], "go")
        self.assertFalse(vscode.code_step("gone", "go"))

    def test_fail(self) -> None:
        vscode.EDITORS["c"] = {}
        with mock.patch.object(vscode, "notify") as n:
            vscode.code_fail("c", "T", "B")
        self.assertNotIn("c", vscode.EDITORS)
        n.assert_called_once_with("err", "T", "B")


class RunCode(Base):
    """run_code() walks the container start steps."""

    def setUp(self) -> None:
        super().setUp()
        self.calls: list[list[str]] = []
        self.results: dict[str, tuple[int, str]] = {}
        vscode.EDITORS["c"] = {
            "id": "c",
            "title": "t",
            "folder": str(self.folder),
            "url": "",
            "step": "x",
        }
        for p in (
            mock.patch.object(vscode, "runtime", return_value="docker"),
            mock.patch.object(vscode, "run", side_effect=self.fake_run),
            mock.patch.object(vscode, "notify"),
            mock.patch.object(vscode, "free_port", return_value=4321),
            mock.patch("time.sleep"),
        ):
            self.mocks = getattr(self, "mocks", []) + [p.start()]
            self.addCleanup(p.stop)
        self.notify = self.mocks[2]

    def fake_run(self, cmd: list[str], *a, **k) -> tuple[int, str]:
        self.calls.append(cmd)
        key = " ".join(cmd[1:3]) if cmd[0] == "docker" else " ".join(cmd[:2])
        if cmd[0] == "git":
            return self.results.get(f"git {cmd[-1]}", (0, ""))
        return self.results.get(key, (0, "file\n"))

    def ran(self, *start: str) -> list[list[str]]:
        return [c for c in self.calls if c[: len(start)] == list(start)]

    def test_no_engine(self) -> None:
        self.mocks[0].return_value = None
        vscode.run_code("c", "t", self.folder)
        self.assertNotIn("c", vscode.EDITORS)
        self.assertEqual(self.notify.call_args[0][1], "VS Code: no container engine")

    def test_happy_path(self) -> None:
        (self.folder / "f").write_text("x")
        self.results["git user.name"] = (0, "Ann\n")
        self.results["git user.email"] = (0, "bad\nvalue")
        with mock.patch("urllib.request.urlopen") as uo:
            vscode.run_code("c", "t", self.folder)
        uo.assert_called_once()
        e = vscode.EDITORS["c"]
        self.assertEqual(e["step"], "")
        self.assertTrue(
            e["url"].startswith(
                "http://127.0.0.1:4321/?folder=/home/workspace/My%20Proj&tkn="
            )
        )
        run = self.ran("docker", "run")[0]
        self.assertIn("127.0.0.1:4321:3000", run)
        self.assertIn(f"{vscode.CODE_LABEL}=1", run)
        self.assertIn(f"{self.folder}:/home/workspace/My Proj", run)
        self.assertIn("GIT_AUTHOR_NAME=Ann", run)
        self.assertIn("GIT_COMMITTER_NAME=Ann", run)
        self.assertFalse(any("EMAIL" in x for x in run))
        self.assertIn("label=disable", run)
        self.assertIn("--init", run)  # the editor ignores SIGTERM as PID 1: stopping would wait 10 s
        self.assertFalse(any(x.startswith("--userns") for x in run))
        self.assertEqual(
            run[run.index("--connection-token") + 1], e["url"].rsplit("tkn=", 1)[1]
        )
        self.assertTrue(self.ran("docker", "rm", "-f", "c"))
        self.assertFalse(self.ran("docker", "pull"))
        self.notify.assert_not_called()

    def test_podman_keeps_uid(self) -> None:
        self.mocks[0].return_value = "podman"
        with mock.patch("urllib.request.urlopen"):
            vscode.run_code("c", "t", self.folder)
        run = self.ran("podman", "run")[0]
        self.assertIn("--userns=keep-id:uid=1000,gid=1000", run)
        self.assertIn("label=disable", run)
        self.assertEqual(run[run.index("--entrypoint") + 2], vscode.CODE_IMAGE)

    def test_image_fully_qualified(self) -> None:
        # podman's enforcing short-name mode cannot ask which registry without a TTY
        self.assertTrue(vscode.CODE_IMAGE.startswith("docker.io/"))

    def test_http_error_means_up(self) -> None:
        with mock.patch(
            "urllib.request.urlopen",
            side_effect=urllib.error.HTTPError("u", 403, "x", None, None),
        ) as uo:
            vscode.run_code("c", "t", self.folder)
        uo.assert_called_once()
        self.assertNotEqual(vscode.EDITORS["c"]["url"], "")

    def test_waits_until_up(self) -> None:
        with mock.patch(
            "urllib.request.urlopen", side_effect=[OSError(), OSError(), mock.Mock()]
        ) as uo:
            vscode.run_code("c", "t", self.folder)
        self.assertEqual(uo.call_count, 3)

    def test_never_answers(self) -> None:
        with mock.patch("urllib.request.urlopen", side_effect=OSError()) as uo:
            vscode.run_code("c", "t", self.folder)
        self.assertEqual(uo.call_count, 120)
        self.assertNotEqual(vscode.EDITORS["c"]["url"], "")

    def test_pull(self) -> None:
        self.results["image inspect"] = (1, "")
        lines = [
            "abcdef012345: Pulling fs layer\n",
            "abcdef012345: Pull complete\n",
            "111111111111: Already exists\n",
            "Digest: sha256:x\n",
        ]
        p = mock.Mock(stdout=iter(lines))
        p.wait.return_value = 0
        steps = []
        real = vscode.code_step
        with (
            mock.patch("subprocess.Popen", return_value=p),
            mock.patch("urllib.request.urlopen"),
            mock.patch.object(
                vscode,
                "code_step",
                side_effect=lambda c, s: steps.append(s) or real(c, s),
            ),
        ):
            vscode.run_code("c", "t", self.folder)
        self.assertIn(
            f"Pulling {vscode.CODE_IMAGE} (first time only): 2 of 2 layers", steps
        )
        self.assertIn(
            f"Pulling {vscode.CODE_IMAGE} (first time only): 1 of 1 layers", steps
        )
        self.assertNotEqual(vscode.EDITORS["c"]["url"], "")

    def test_pull_fails(self) -> None:
        self.results["image inspect"] = (1, "")
        p = mock.Mock(stdout=iter([]))
        p.wait.return_value = 1
        with mock.patch("subprocess.Popen", return_value=p):
            vscode.run_code("c", "t", self.folder)
        self.assertNotIn("c", vscode.EDITORS)
        self.assertIn("pulling", self.notify.call_args[0][1])
        self.assertFalse(self.ran("docker", "run"))

    def test_closed_before_pull(self) -> None:
        self.results["image inspect"] = (1, "")
        del vscode.EDITORS["c"]
        with mock.patch("subprocess.Popen") as po:
            vscode.run_code("c", "t", self.folder)
        po.assert_not_called()

    def test_closed_before_start(self) -> None:
        del vscode.EDITORS["c"]
        vscode.run_code("c", "t", self.folder)
        self.assertFalse(self.ran("docker", "run"))

    def test_run_fails(self) -> None:
        self.results["run -d"] = (125, "port taken")
        vscode.run_code("c", "t", self.folder)
        self.assertNotIn("c", vscode.EDITORS)
        self.notify.assert_called_once_with("err", "VS Code failed: t", "port taken")

    def test_closed_after_run(self) -> None:
        steps = iter([True, False])
        with mock.patch.object(
            vscode, "code_step", side_effect=lambda c, s: next(steps)
        ):
            vscode.run_code("c", "t", self.folder)
        self.assertEqual(
            self.ran("docker", "rm", "-f", "c")[-1], ["docker", "rm", "-f", "c"]
        )
        self.assertFalse(self.ran("docker", "exec"))

    def test_folder_not_shared(self) -> None:
        (self.folder / "f").write_text("x")
        self.results["exec c"] = (0, "  \n")
        vscode.run_code("c", "t", self.folder)
        self.assertNotIn("c", vscode.EDITORS)
        self.assertIn("is not shared", self.notify.call_args[0][1])

    def test_empty_folder_skips_mount_check(self) -> None:
        self.results["exec c"] = (0, "")
        with mock.patch("urllib.request.urlopen"):
            vscode.run_code("c", "t", self.folder)
        self.assertNotEqual(vscode.EDITORS["c"]["url"], "")

    def test_closed_before_wait(self) -> None:
        steps = iter([True, True, False])
        with (
            mock.patch.object(
                vscode, "code_step", side_effect=lambda c, s: next(steps)
            ),
            mock.patch("urllib.request.urlopen") as uo,
        ):
            vscode.run_code("c", "t", self.folder)
        uo.assert_not_called()
        self.assertEqual(self.calls[-1], ["docker", "rm", "-f", "c"])

    def test_closed_while_waiting(self) -> None:
        def gone(*a, **k) -> mock.Mock:
            vscode.EDITORS.pop("c", None)
            return mock.Mock()

        with mock.patch("urllib.request.urlopen", side_effect=gone):
            vscode.run_code("c", "t", self.folder)
        self.assertNotIn("c", vscode.EDITORS)
        self.assertEqual(self.calls[-1], ["docker", "rm", "-f", "c"])


class StopCode(Base):
    """stop_code() removes the container and the tab."""

    def test_unknown(self) -> None:
        self.assertEqual(vscode.stop_code("x")["toast"]["kind"], "err")

    def test_running(self) -> None:
        vscode.EDITORS["c"] = {"url": "http://x"}
        with (
            mock.patch.object(vscode, "runtime", return_value="podman"),
            mock.patch.object(vscode, "run") as r,
        ):
            self.assertEqual(vscode.POST["/code/stop"]({"id": "c"}), {})
        r.assert_called_once_with(["podman", "rm", "-f", "c"], timeout=60)
        self.assertNotIn("c", vscode.EDITORS)

    def test_starting(self) -> None:
        vscode.EDITORS["c"] = {"url": ""}
        with (
            mock.patch.object(vscode, "runtime") as rt,
            mock.patch.object(vscode, "run") as r,
        ):
            vscode.stop_code("c")
        rt.assert_not_called()
        r.assert_not_called()
        self.assertNotIn("c", vscode.EDITORS)

    def test_no_engine(self) -> None:
        vscode.EDITORS["c"] = {"url": "u"}
        with (
            mock.patch.object(vscode, "runtime", return_value=None),
            mock.patch.object(vscode, "run") as r,
        ):
            vscode.stop_code("c")
        r.assert_not_called()


class Adopt(Base):
    """adopt_code() finds containers from earlier runs."""

    def test_no_engine(self) -> None:
        with (
            mock.patch.object(vscode, "runtime", return_value=None),
            mock.patch.object(vscode, "run") as r,
        ):
            vscode.adopt_code()
        r.assert_not_called()

    def test_none_running(self) -> None:
        with (
            mock.patch.object(vscode, "runtime", return_value="docker"),
            mock.patch.object(vscode, "run", return_value=(0, "\n")) as r,
        ):
            vscode.adopt_code()
        r.assert_called_once_with(
            ["docker", "ps", "-q", "--filter", f"label={vscode.CODE_LABEL}=1"],
            timeout=30,
        )

    def test_ps_fails(self) -> None:
        with (
            mock.patch.object(vscode, "runtime", return_value="docker"),
            mock.patch.object(vscode, "run", return_value=(1, "a")) as r,
        ):
            vscode.adopt_code()
        self.assertEqual(r.call_count, 1)

    def test_inspect_fails(self) -> None:
        with (
            mock.patch.object(vscode, "runtime", return_value="docker"),
            mock.patch.object(vscode, "run", side_effect=[(0, "a"), (1, "")]),
        ):
            vscode.adopt_code()
        self.assertEqual(vscode.EDITORS, {})

    def test_adopts(self) -> None:
        raw = json.dumps(
            [
                {
                    "Name": "/c1",
                    "Config": {
                        "Labels": {
                            "dash.title": "T",
                            "dash.folder": "/f",
                            "dash.url": "http://u",
                        }
                    },
                },
                {"Name": "/c2", "Config": {"Labels": None}},
            ]
        )
        with (
            mock.patch.object(vscode, "runtime", return_value="docker"),
            mock.patch.object(vscode, "run", side_effect=[(0, "a\nb"), (0, raw)]) as r,
        ):
            vscode.adopt_code()
        self.assertEqual(r.call_args_list[1][0][0], ["docker", "inspect", "a", "b"])
        self.assertEqual(
            vscode.EDITORS["c1"],
            {
                "id": "c1",
                "title": "T",
                "folder": "/f",
                "url": "http://u",
                "step": "",
                "since": 0,
            },
        )
        self.assertEqual(vscode.EDITORS["c2"]["title"], "c2")
        self.assertIn(vscode.adopt_code, vscode.THREADS)


class Shutdown(unittest.TestCase):
    """shutdown() removes this dashboard's containers."""

    def test_removes(self) -> None:
        with (
            mock.patch.object(vscode, "runtime", return_value="docker"),
            mock.patch.object(vscode, "run", side_effect=[(0, "a\nb"), (0, "")]) as r,
        ):
            vscode.shutdown()
        self.assertEqual(
            r.call_args_list[0][0][0],
            ["docker", "ps", "-aq", "--filter", f"label={vscode.CODE_LABEL}=1"],
        )
        self.assertEqual(r.call_args_list[1][0][0], ["docker", "rm", "-f", "a", "b"])

    def test_none(self) -> None:
        with (
            mock.patch.object(vscode, "runtime", return_value="docker"),
            mock.patch.object(vscode, "run", return_value=(0, "")) as r,
        ):
            vscode.shutdown()
        self.assertEqual(r.call_count, 1)

    def test_no_engine(self) -> None:
        with (
            mock.patch.object(vscode, "runtime", return_value=None),
            mock.patch.object(vscode, "run") as r,
        ):
            vscode.shutdown()
        r.assert_not_called()


class Sse(Base):
    """sse() sends the list only when it changed."""

    def test_changes(self) -> None:
        client: dict = {}
        self.assertEqual(vscode.sse(client), [("editors", [])])
        self.assertEqual(vscode.sse(client), [])
        vscode.EDITORS["c"] = {"id": "c", "step": "a"}
        self.assertEqual(vscode.sse(client), [("editors", [{"id": "c", "step": "a"}])])
        vscode.EDITORS["c"]["step"] = (
            "b"  # a nested change is seen too (client keeps a copy)
        )
        self.assertEqual(vscode.sse(client), [("editors", [{"id": "c", "step": "b"}])])


class Names(unittest.TestCase):
    """The label comes from the workspace slug."""

    def test_label(self) -> None:
        self.assertEqual(vscode.CODE_LABEL, f"dashboard-{core.SLUG}")
        self.assertEqual(vscode.VOLUME, "dashboard-vscode")


if __name__ == "__main__":
    unittest.main()
