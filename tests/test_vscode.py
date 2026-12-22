import json
import shutil
import socket
import unittest
import urllib.error
from unittest import mock

from dash import core
from dash.ext import vscode
from tests import TMP, WS


class Base(unittest.TestCase):
    """Empty editor list and a temp folder per test."""

    def setUp(self) -> None:
        p = mock.patch.dict(vscode.EDITORS, clear=True)
        p.start()
        self.addCleanup(p.stop)
        self.folder = TMP / "vs" / "My Proj"
        self.folder.mkdir(parents=True, exist_ok=True)
        p = mock.patch.object(vscode, "SAVED", TMP / "vs" / "state" / "vscode.json")
        p.start()
        self.addCleanup(p.stop)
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

    def test_folder_port(self) -> None:
        p = vscode.free_port(TMP)
        self.assertEqual(vscode.free_port(TMP), p)
        self.assertTrue(20000 <= p < 32010)
        with socket.socket() as s:  # taken: the next one
            s.bind(("127.0.0.1", p))
            self.assertNotEqual(vscode.free_port(TMP), p)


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
            mock.patch.dict(core.PROJECTS, {"p": self.folder.parent}, clear=True),
            mock.patch("threading.Thread") as th,
        ):
            r1 = vscode.POST["/code"]({"kind": "repo", "name": "proj"})
            r2 = vscode.start_code("repo", "proj")
        self.assertEqual(r1, r2)
        name = r1["editor"]
        self.assertTrue(name.startswith("dashboard-p-code-my-proj-"))
        self.assertEqual(len(name.rsplit("-", 1)[1]), 6)
        th.assert_called_once()
        self.assertEqual(
            th.call_args.kwargs["args"], (name, "proj", self.folder.resolve(), "p")
        )
        e = vscode.EDITORS[name]
        self.assertEqual(
            (e["title"], e["folder"], e["url"], e["project"]),
            ("proj", str(self.folder.resolve()), "", "p"),
        )
        self.assertEqual(e["step"], "Checking the container engine")

    def test_not_in_a_project(self) -> None:
        with mock.patch.object(vscode, "target", return_value=core.Target(self.folder, "proj")):
            r = vscode.start_code("repo", "proj")
        self.assertIn("is not in an open project", r["toast"]["title"])
        self.assertEqual(vscode.EDITORS, {})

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
        vscode.run_code("c", "t", self.folder, "p")
        self.assertNotIn("c", vscode.EDITORS)
        self.assertEqual(self.notify.call_args[0][1], "VS Code: no container engine")

    def test_happy_path(self) -> None:
        (self.folder / "f").write_text("x")
        self.results["git user.name"] = (0, "Ann\n")
        self.results["git user.email"] = (0, "bad\nvalue")
        with mock.patch("urllib.request.urlopen") as uo:
            vscode.run_code("c", "t", self.folder, "p")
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
        self.assertIn("dashboard-p=1", run)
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
            vscode.run_code("c", "t", self.folder, "p")
        run = self.ran("podman", "run")[0]
        self.assertIn("--userns=keep-id:uid=1000,gid=1000", run)
        self.assertIn("label=disable", run)
        self.assertEqual(run[run.index("--entrypoint") + 2], vscode.image([]))

    def test_image_fully_qualified(self) -> None:
        # podman's enforcing short-name mode cannot ask which registry without a TTY
        self.assertRegex(vscode.image([]), r"^localhost/dashboard-vscode:[0-9a-f]{12}$")
        self.assertNotEqual(vscode.image([]), vscode.image(["ripgrep"]))  # a new package list builds again
        self.assertIn("FROM docker.io/", vscode.CONTAINERFILE.read_text())

    def test_settings_merged(self) -> None:
        with mock.patch("urllib.request.urlopen"):
            vscode.run_code("c", "t", self.folder, "p")
        ex = next(c for c in self.ran("docker", "exec") if "-e" in c)
        self.assertEqual(ex[2:5], ["c", "/home/.openvscode-server/node", "-e"])
        self.assertEqual(ex[6:], [vscode.EDITOR_FILE, json.dumps(vscode.setup()["editor"])])
        self.assertIs(vscode.setup()["editor"]["chat.disableAIFeatures"], True)

    def test_http_error_means_up(self) -> None:
        with mock.patch(
            "urllib.request.urlopen",
            side_effect=urllib.error.HTTPError("u", 403, "x", None, None),
        ) as uo:
            vscode.run_code("c", "t", self.folder, "p")
        uo.assert_called_once()
        self.assertNotEqual(vscode.EDITORS["c"]["url"], "")

    def test_waits_until_up(self) -> None:
        with mock.patch(
            "urllib.request.urlopen", side_effect=[OSError(), OSError(), mock.Mock()]
        ) as uo:
            vscode.run_code("c", "t", self.folder, "p")
        self.assertEqual(uo.call_count, 3)

    def test_never_answers(self) -> None:
        with mock.patch("urllib.request.urlopen", side_effect=OSError()) as uo:
            vscode.run_code("c", "t", self.folder, "p")
        self.assertEqual(uo.call_count, 120)
        self.assertNotEqual(vscode.EDITORS["c"]["url"], "")

    def test_build(self) -> None:
        self.results["image inspect"] = (1, "")
        lines = [
            "STEP 1/7: FROM docker.io/gitpod/openvscode-server:latest\n",
            "#7 [stage-1 2/4] RUN apt-get update\n",
            "Successfully tagged x\n",
        ]
        p = mock.Mock(stdout=iter(lines))
        p.wait.return_value = 0
        steps = []
        real = vscode.code_step
        with (
            mock.patch("subprocess.Popen", return_value=p) as po,
            mock.patch("urllib.request.urlopen"),
            mock.patch.object(
                vscode,
                "code_step",
                side_effect=lambda c, s: steps.append(s) or real(c, s),
            ),
        ):
            vscode.run_code("c", "t", self.folder, "p")
        cmd = po.call_args[0][0]
        self.assertEqual(cmd[:4], ["docker", "build", "-t", vscode.image([])])
        self.assertEqual(cmd[-3:], ["-f", str(vscode.CONTAINERFILE), str(vscode.CONTAINERFILE.parent)])
        b = "Building the editor image (first time only)"
        self.assertEqual(steps[:3], [b, f"{b}: step 1 of 7", f"{b}: step 2 of 4"])
        self.assertNotEqual(vscode.EDITORS["c"]["url"], "")

    def test_build_fails(self) -> None:
        self.results["image inspect"] = (1, "")
        p = mock.Mock(stdout=iter(["E: Unable to locate package nope\n"]))
        p.wait.return_value = 1
        with mock.patch("subprocess.Popen", return_value=p):
            vscode.run_code("c", "t", self.folder, "p")
        self.assertNotIn("c", vscode.EDITORS)
        self.notify.assert_called_once_with(
            "err", "VS Code: building the editor image failed", "E: Unable to locate package nope\n"
        )
        self.assertFalse(self.ran("docker", "run"))

    def test_closed_before_build(self) -> None:
        self.results["image inspect"] = (1, "")
        del vscode.EDITORS["c"]
        with mock.patch("subprocess.Popen") as po:
            vscode.run_code("c", "t", self.folder, "p")
        po.assert_not_called()

    def test_closed_before_start(self) -> None:
        del vscode.EDITORS["c"]
        vscode.run_code("c", "t", self.folder, "p")
        self.assertFalse(self.ran("docker", "run"))

    def test_run_fails(self) -> None:
        self.results["run -d"] = (125, "port taken")
        vscode.run_code("c", "t", self.folder, "p")
        self.assertNotIn("c", vscode.EDITORS)
        self.notify.assert_called_once_with("err", "VS Code failed: t", "port taken")

    def test_closed_after_run(self) -> None:
        steps = iter([True, False])
        with mock.patch.object(
            vscode, "code_step", side_effect=lambda c, s: next(steps)
        ):
            vscode.run_code("c", "t", self.folder, "p")
        self.assertEqual(
            self.ran("docker", "rm", "-f", "c")[-1], ["docker", "rm", "-f", "c"]
        )
        self.assertFalse(self.ran("docker", "exec"))

    def test_folder_not_shared(self) -> None:
        (self.folder / "f").write_text("x")
        self.results["exec c"] = (0, "  \n")
        vscode.run_code("c", "t", self.folder, "p")
        self.assertNotIn("c", vscode.EDITORS)
        self.assertIn("is not shared", self.notify.call_args[0][1])

    def test_empty_folder_skips_mount_check(self) -> None:
        self.results["exec c"] = (0, "")
        with mock.patch("urllib.request.urlopen"):
            vscode.run_code("c", "t", self.folder, "p")
        self.assertNotEqual(vscode.EDITORS["c"]["url"], "")

    def test_closed_before_wait(self) -> None:
        steps = iter([True, True, False])
        with (
            mock.patch.object(
                vscode, "code_step", side_effect=lambda c, s: next(steps)
            ),
            mock.patch("urllib.request.urlopen") as uo,
        ):
            vscode.run_code("c", "t", self.folder, "p")
        uo.assert_not_called()
        self.assertEqual(self.calls[-1], ["docker", "rm", "-f", "c"])

    def test_closed_while_waiting(self) -> None:
        def gone(*a, **k) -> mock.Mock:
            vscode.EDITORS.pop("c", None)
            return mock.Mock()

        with mock.patch("urllib.request.urlopen", side_effect=gone):
            vscode.run_code("c", "t", self.folder, "p")
        self.assertNotIn("c", vscode.EDITORS)
        self.assertEqual(self.calls[-1], ["docker", "rm", "-f", "c"])


class HostArgs(Base):
    """host_args() brings in the host's ssh agent, known_hosts, git config and gh token, as the setup allows."""

    def setUp(self) -> None:
        super().setUp()
        self.home = TMP / "vs" / "home"
        for f in (".ssh/known_hosts", ".gitconfig", ".config/git/config"):
            (self.home / f).parent.mkdir(parents=True, exist_ok=True)
            (self.home / f).write_text("x")
        self.sock = self.home / "agent.sock"
        self.sock.write_text("")
        for p in (
            mock.patch("pathlib.Path.home", return_value=self.home),
            mock.patch.dict("os.environ", {"SSH_AUTH_SOCK": str(self.sock)}),
            mock.patch.object(vscode.sys, "platform", "linux"),
        ):
            p.start()
            self.addCleanup(p.stop)
        self.su = dict(ssh_agent=True, known_hosts=True, gitconfig=True, gh_token=False)

    def test_all(self) -> None:
        h = self.home.resolve()
        self.assertEqual(vscode.host_args("docker", self.su), ([
            "-v", f"{self.sock}:/ssh-agent", "-e", "SSH_AUTH_SOCK=/ssh-agent",
            "-v", f"{h}/.ssh/known_hosts:/etc/ssh/ssh_known_hosts:ro",
            "-v", f"{h}/.gitconfig:/etc/dashboard-git/gitconfig:ro",
            "-v", f"{h}/.config/git:/etc/dashboard-git/xdg:ro",
        ], {}))

    def test_missing_files_and_agent(self) -> None:
        shutil.rmtree(self.home)
        self.assertEqual(vscode.host_args("docker", self.su), ([], {}))
        with mock.patch.dict("os.environ", {}, clear=True):
            self.assertEqual(vscode.agent_sock("docker"), "")

    def test_switched_off(self) -> None:
        self.su = dict(ssh_agent=False, known_hosts=False, gitconfig=False, gh_token=False)
        self.assertEqual(vscode.host_args("podman", self.su), ([], {}))

    def test_macos(self) -> None:
        with mock.patch.object(vscode.sys, "platform", "darwin"):
            self.assertEqual(vscode.agent_sock("docker"), "/run/host-services/ssh-auth.sock")
            self.assertEqual(vscode.agent_sock("podman"), "")

    def test_gh_token(self) -> None:
        self.su = dict(ssh_agent=False, known_hosts=False, gitconfig=False, gh_token=True)
        with (
            mock.patch("shutil.which", return_value="/x"),
            mock.patch.object(vscode, "run", return_value=(0, "gho_abc")) as r,
        ):
            # the token goes in the env of the run command, not in its args (ps, docker inspect)
            self.assertEqual(vscode.host_args("docker", self.su), (["-e", "GH_TOKEN"], {"GH_TOKEN": "gho_abc"}))
            r.assert_called_once_with(["gh", "auth", "token"], timeout=10)
            r.return_value = (1, "not logged in")
            self.assertEqual(vscode.host_args("docker", self.su), ([], {}))


class Setup(Base):
    """setup() reads [vscode] with the Settings copy over it; save_setup() checks and writes it; reset_setup() drops it."""

    def test_defaults(self) -> None:
        d = vscode.setup()
        self.assertEqual({k: d[k] for k in vscode.SWITCHES}, dict(ssh_agent=True, known_hosts=True, gitconfig=True, gh_token=False))
        self.assertEqual(d["packages"], [])
        self.assertIs(d["editor"]["window.commandCenter"], False)
        self.assertEqual(vscode.GET["/vscode/setup"]({})["image"], vscode.image([]))

    def test_save_and_reset(self) -> None:
        q = dict(ssh_agent=False, known_hosts=True, gitconfig=True, gh_token=True, packages=["ripgrep", "python3-venv"], editor={"a.b": 1})
        self.assertEqual(vscode.POST["/vscode/setup"](q)["toast"]["kind"], "ok")
        self.assertEqual(vscode.setup(), q)
        self.assertEqual(vscode.GET["/vscode/setup"]({})["image"], vscode.image(["ripgrep", "python3-venv"]))
        self.assertEqual(vscode.POST["/vscode/reset"]({})["toast"]["kind"], "ok")
        self.assertFalse(vscode.SAVED.exists())
        self.assertEqual(vscode.setup()["packages"], [])
        vscode.reset_setup()  # nothing saved: still fine

    def test_bad(self) -> None:
        for q in ({"packages": ["x; rm -rf /"], "editor": {}}, {"packages": "x", "editor": {}}, {"packages": [], "editor": []}):
            self.assertEqual(vscode.save_setup(q)["toast"]["kind"], "err")
        self.assertFalse(vscode.SAVED.exists())

    def test_broken_file(self) -> None:
        vscode.SAVED.parent.mkdir(parents=True, exist_ok=True)
        for text in ("{", "[1]", '{"packages": ["x"], "other": 1}'):
            vscode.SAVED.write_text(text)
            self.assertEqual(vscode.setup()["packages"], ["x"] if "other" in text else [])
            self.assertNotIn("other", vscode.setup())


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
            vscode.adopt_code("p")
        r.assert_not_called()

    def test_none_running(self) -> None:
        with (
            mock.patch.object(vscode, "runtime", return_value="docker"),
            mock.patch.object(vscode, "run", return_value=(0, "\n")) as r,
        ):
            vscode.adopt_code("p")
        r.assert_called_once_with(
            ["docker", "ps", "-q", "--filter", "label=dashboard-p=1"],
            timeout=30,
        )

    def test_ps_fails(self) -> None:
        with (
            mock.patch.object(vscode, "runtime", return_value="docker"),
            mock.patch.object(vscode, "run", return_value=(1, "a")) as r,
        ):
            vscode.adopt_code("p")
        self.assertEqual(r.call_count, 1)

    def test_inspect_fails(self) -> None:
        with (
            mock.patch.object(vscode, "runtime", return_value="docker"),
            mock.patch.object(vscode, "run", side_effect=[(0, "a"), (1, "")]),
        ):
            vscode.adopt_code("p")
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
            vscode.adopt_code("p")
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
                "project": "p",
            },
        )
        self.assertEqual(vscode.EDITORS["c2"]["title"], "c2")

    def test_project_open(self) -> None:
        with mock.patch("threading.Thread") as th:
            vscode.project_open("p")
        self.assertEqual(th.call_args.kwargs, {"target": vscode.adopt_code, "args": ("p",), "daemon": True})
        th.return_value.start.assert_called_once()


class ProjectClose(Base):
    """project_close() removes a project's containers and tabs."""

    def test_removes(self) -> None:
        vscode.EDITORS.update(a={"project": "p"}, b={"project": "q"})
        with (
            mock.patch.object(vscode, "runtime", return_value="docker"),
            mock.patch.object(vscode, "run", side_effect=[(0, "a\nb"), (0, "")]) as r,
        ):
            vscode.project_close("p")
        self.assertEqual(list(vscode.EDITORS), ["b"])
        self.assertEqual(
            r.call_args_list[0][0][0],
            ["docker", "ps", "-aq", "--filter", "label=dashboard-p=1"],
        )
        self.assertEqual(r.call_args_list[1][0][0], ["docker", "rm", "-f", "a", "b"])

    def test_none(self) -> None:
        with (
            mock.patch.object(vscode, "runtime", return_value="docker"),
            mock.patch.object(vscode, "run", return_value=(0, "")) as r,
        ):
            vscode.project_close("p")
        self.assertEqual(r.call_count, 1)

    def test_no_engine(self) -> None:
        with (
            mock.patch.object(vscode, "runtime", return_value=None),
            mock.patch.object(vscode, "run") as r,
        ):
            vscode.project_close("p")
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
    """The label comes from the project slug ([vscode] label sets its start)."""

    def test_label(self) -> None:
        self.assertEqual(vscode.label("p"), "dashboard-p")
        self.assertEqual(vscode.label(""), f"dashboard-{core.slug_of(WS)}")  # single mode: the folder name
        with mock.patch.dict(vscode.CONF, {"label": "x"}):
            self.assertEqual(vscode.label("p"), "x-p")
        self.assertEqual(vscode.VOLUME, "dashboard-vscode")


if __name__ == "__main__":
    unittest.main()
