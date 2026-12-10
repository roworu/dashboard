import json
import os
import re
import signal
import subprocess
import sys
import time
import uuid

from e2e import HOME, TMP, WS, PageTest, expect, fake, server, write
from e2e.own import Dash, OwnPageTest, offline

# Fake docker/podman engine; behavior from mode.json in its folder, every call logged to calls.log.
# `run` starts a small HTTP server on the published port, so the editor iframe gets a real page.
FAKE_DOCKER = """#!{py}
import json, os, pathlib, re, subprocess, sys, time
D = pathlib.Path({dir!r})
M = json.loads((D / "mode.json").read_text())
a = sys.argv[1:]
with open(D / "calls.log", "a") as f:
    f.write(json.dumps(a) + "\\n")
def slow(step):
    time.sleep(M.get("slow", {{}}).get(step, 0))
if a[0] == "info":
    sys.exit(0 if M.get("engine", True) else 1)
if a[:2] == ["image", "inspect"]:
    sys.exit(1 if M.get("build") else 0)
if a[0] == "build":
    for l in ["STEP 1/3: FROM docker.io/gitpod/openvscode-server:latest", "STEP 2/3: RUN apt-get install", "STEP 3/3: USER x"]:
        print(l, flush=True); slow("build")
    if M.get("build") == "fail":
        print("E: Unable to locate package nope"); sys.exit(1)
    sys.exit(0)
if a[0] == "run":
    if M.get("run") == "fail":
        sys.stderr.write("docker: port is already allocated\\n"); sys.exit(125)
    port = re.search(r"127\\.0\\.0\\.1:(\\d+):3000", " ".join(a))[1]
    p = subprocess.Popen([sys.executable, "-m", "http.server", port, "--bind", "127.0.0.1", "-d", str(D / "www")],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    with open(D / "pids", "a") as f:
        f.write(str(p.pid) + "\\n")
    print("c0ffee")
    sys.exit(0)
if a[0] == "exec" and "ls" in a:
    slow("mount")
    print("" if M.get("unshared") else "README.md")
    sys.exit(0)
if a[0] == "exec":
    sys.exit(0)
if a[0] == "ps":
    print(M.get("ps", ""))
    sys.exit(0)
if a[0] == "inspect":
    print(json.dumps(M.get("inspect", [])))
    sys.exit(0)
sys.exit(0)
"""


class FakeDocker:
    """A data folder for the fake engine; kill() ends the editor servers it started."""

    def __init__(self, **mode) -> None:
        self.dir = TMP / f"docker-{uuid.uuid4().hex[:8]}"
        write(self.dir / "www" / "index.html", "<h1>fake vscode</h1>")
        self.set(**mode)
        self.script = FAKE_DOCKER.format(py=sys.executable, dir=str(self.dir))

    def set(self, **mode) -> None:
        write(self.dir / "mode.json", json.dumps(mode))

    def calls(self) -> list[list[str]]:
        p = self.dir / "calls.log"
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []

    def kill(self) -> None:
        p = self.dir / "pids"
        for pid in p.read_text().split() if p.exists() else []:
            try:
                os.kill(int(pid), signal.SIGTERM)
            except OSError:
                pass


class CodeTest(PageTest):
    """VS Code tabs: start steps, the editor iframe, reuse, stop; and every way the start can fail."""

    def setUp(self) -> None:
        server()  # its start writes the default fakes
        self.dk = FakeDocker()
        self.fake("docker", self.dk.script)
        self.addCleanup(self.dk.kill)
        super().setUp()
        offline(self.ctx)
        self.addCleanup(self.stop_all)

    def stop_all(self) -> None:
        for e in self.page.evaluate("Object.keys(eds)"):
            self.post("/code/stop", {"id": e})

    def code(self) -> None:
        """New VS Code from the project's menu."""
        self.page.click("[data-proj=ws] [data-pmenu]")
        self.page.locator("#menu button", has_text="New VS Code").click()

    def tab(self):
        return self.page.locator("#tabs a.tab[data-v^='code:']")

    def frame(self):
        return self.page.frame_locator("#terms .term.code iframe").locator("h1")

    def test_start_and_stop(self) -> None:
        self.code()
        expect(self.tab()).to_contain_text("ws")
        expect(self.frame()).to_have_text("fake vscode")
        src = self.page.locator("#terms .term.code iframe").get_attribute("src")
        self.assertRegex(src, r"^http://127\.0\.0\.1:\d+/\?folder=/home/workspace/ws&tkn=")
        run = next(c for c in self.dk.calls() if c[0] == "run")
        self.assertIn("dash.title=ws", run)
        self.assertIn(f"{WS}:/home/workspace/ws", run)
        self.assertIn("--connection-token", run)
        self.assertIn("label=disable", run)
        self.assertIn("--init", run)
        self.assertNotIn("--userns=keep-id:uid=1000,gid=1000", run)
        self.code()  # the same folder: the open editor, no second tab
        expect(self.tab()).to_have_count(1)
        self.page.once("dialog", lambda d: d.accept())
        self.tab().locator(".tclose").click()
        expect(self.tab()).to_have_count(0)
        self.assertTrue(any(c[:2] == ["rm", "-f"] for c in self.dk.calls()[-2:]))

    def test_podman(self) -> None:
        """No docker: podman runs the editor as the image user, with no SELinux label on the folder mount."""
        self.fake("docker", "#!/bin/sh\nexit 1\n")
        self.fake("podman", self.dk.script)
        self.code()
        expect(self.frame()).to_have_text("fake vscode")
        run = next(c for c in self.dk.calls() if c[0] == "run")
        self.assertIn("--userns=keep-id:uid=1000,gid=1000", run)
        self.assertIn("label=disable", run)
        self.assertTrue(run[run.index("--entrypoint") + 2].startswith("localhost/dashboard-vscode:"))

    def test_build_steps(self) -> None:
        self.dk.set(build=True, slow={"build": 0.4})
        self.code()
        wait = self.page.locator("#terms .term.code .edwait")
        expect(wait.locator("h3")).to_have_text("Starting VS Code: ws")
        expect(wait.locator(".step")).to_contain_text("Building the editor image (first time only)")
        expect(wait.locator(".step")).to_contain_text(re.compile(r"step \d of 3"))
        expect(self.tab()).to_contain_text("(starting)")
        expect(wait.locator(".el")).to_have_text(re.compile(r"^\d+ s$"))
        expect(self.frame()).to_have_text("fake vscode", timeout=15000)
        expect(self.tab()).not_to_contain_text("(starting)")

    def test_start_fails(self) -> None:
        """A failed build or run, or a folder the engine cannot see: an error and no tab."""
        for mode, text in (({"build": "fail"}, "Unable to locate package nope"),
                           ({"run": "fail"}, "port is already allocated"), ({"unshared": True}, "is not shared with the container engine")):
            self.dk.set(**mode)
            self.code()
            expect(self.page.locator("#msg.err")).to_contain_text(text)
            expect(self.tab()).to_have_count(0)
            self.page.evaluate("say(null)")

    def test_close_while_starting(self) -> None:
        self.dk.set(slow={"mount": 2})
        self.code()
        expect(self.page.locator("#terms .term.code .edwait .step")).to_contain_text("Checking the folder mount")
        self.page.once("dialog", lambda d: d.accept())
        self.tab().locator(".tclose").click()
        expect(self.tab()).to_have_count(0)
        end = time.time() + 10  # the start thread notices after the slow step and removes the container
        while not (self.dk.calls()[-1][:2] == ["rm", "-f"] and any(c[0] == "exec" for c in self.dk.calls())):
            self.assertLess(time.time(), end, self.dk.calls())
            time.sleep(0.1)
        expect(self.tab()).to_have_count(0)  # and no tab comes back

    def test_repo_button(self) -> None:
        name = "vc" + uuid.uuid4().hex[:6]
        repo = WS / name
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.name", "Ann Dev"], check=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.email", "ann@x.io"], check=True)
        write(repo / "a.txt", "x")
        self.addCleanup(subprocess.run, ["rm", "-rf", str(repo)], check=False)
        self.page.click("#bar a[data-v=repos]")
        self.page.click("#bar [data-refresh]")
        self.page.locator("#view .row", has_text=name).locator("button[data-post='/code']").click()
        expect(self.tab()).to_contain_text(name)
        expect(self.frame()).to_have_text("fake vscode")
        run = next(c for c in self.dk.calls() if c[0] == "run")
        self.assertIn("GIT_AUTHOR_NAME=Ann Dev", run)  # commits in the container use the host's identity
        self.assertIn("GIT_COMMITTER_EMAIL=ann@x.io", run)

    def test_settings_setup(self) -> None:
        """Settings → VS Code saves the setup; the next editor's build and run use it; Reset goes back to the config."""
        saved = HOME / ".local" / "state" / "dashboard" / "vscode.json"
        self.addCleanup(saved.unlink, missing_ok=True)
        self.page.click("#bar a[data-v=settings]")
        self.page.click("[data-setpane=vscode]")
        f = self.page.locator("form[data-form=vscode]")
        expect(f.locator("[data-vs=ssh_agent]")).to_be_checked()
        expect(f.locator("[data-vs=gh_token]")).not_to_be_checked()
        expect(f.locator("[data-vs=editor]")).to_have_value(re.compile("window.commandCenter"))
        f.locator("[data-vs=editor]").fill("{oops")
        f.locator("[data-vsact=save]").click()
        expect(self.page.locator("#msg.err")).to_contain_text("not JSON")
        f.locator("[data-vs=editor]").fill('{"editor.fontSize": 15}')
        f.locator("[data-vs=packages]").fill("ripgrep  jq")
        f.locator("[data-vs=ssh_agent]").uncheck()
        f.locator("[data-vsact=save]").click()
        expect(self.page.locator("#msg")).to_contain_text("VS Code setup saved")
        self.assertEqual(json.loads(saved.read_text())["packages"], ["ripgrep", "jq"])
        self.dk.set(build=True)
        self.code()
        expect(self.frame()).to_have_text("fake vscode")
        calls = self.dk.calls()
        build = next(c for c in calls if c[0] == "build")
        self.assertIn("PACKAGES=ripgrep jq", build)
        run = next(c for c in calls if c[0] == "run")
        self.assertEqual(run[run.index("--entrypoint") + 2], build[build.index("-t") + 1])
        self.assertNotIn("SSH_AUTH_SOCK=/ssh-agent", run)
        ex = next(c for c in calls if c[0] == "exec" and "-e" in c)
        self.assertEqual(json.loads(ex[-1]), {"editor.fontSize": 15})
        self.page.click("#bar a[data-v=settings]")
        f.locator("[data-vsact=reset]").click()
        expect(f.locator("[data-vs=packages]")).to_have_value("")
        self.assertFalse(saved.exists())

    def test_bad_requests(self) -> None:
        r = self.post("/code", {"kind": "pr", "name": "acme/notcloned#1"})  # the PR row's button sends this
        self.assertEqual(r["toast"]["title"], "no folder for pr acme/notcloned#1")
        self.assertEqual(self.post("/code", {"kind": "nope", "name": "x"})["toast"]["kind"], "err")
        self.assertEqual(self.post("/code/stop", {"id": "gone"})["toast"]["title"], "unknown editor: gone")


class AdoptTest(OwnPageTest):
    """A dashboard finds a project's editors it started before a restart, and removes them when the project is closed."""

    @classmethod
    def setUpClass(cls) -> None:
        server()
        cls.dk = FakeDocker()
        cls.restore = fake("docker", cls.dk.script)
        port = subprocess.run(
            [
                sys.executable,
                "-c",
                "import socket; s = socket.socket(); s.bind(('127.0.0.1', 0)); print(s.getsockname()[1])",
            ],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        cls.www = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "http.server",
                port,
                "--bind",
                "127.0.0.1",
                "-d",
                str(cls.dk.dir / "www"),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        cls.dk.set(
            ps="abc123",
            inspect=[
                {
                    "Name": "/dashboard-ws-code-old",
                    "Config": {
                        "Labels": {
                            "dash.title": "old editor",
                            "dash.folder": "/tmp/old",
                            "dash.url": f"http://127.0.0.1:{port}/",
                        }
                    },
                }
            ],
        )
        cls.dash = Dash("vscode")

    @classmethod
    def tearDownClass(cls) -> None:
        if cls.dash.proc.poll() is None:
            cls.dash.stop()
        cls.www.terminate()
        cls.restore()

    def test_adopt_then_close(self) -> None:
        tab = self.page.locator("#tabs a.tab[data-v^='code:']")
        expect(tab).to_contain_text("old editor")
        tab.click()
        expect(self.page.frame_locator("#terms .term.code iframe").locator("h1")).to_have_text(
            "fake vscode"
        )
        self.post("/projects/close", {"slug": "ws"})  # the editors go with it
        expect(tab).to_have_count(0)
        calls = self.dk.calls()
        self.assertIn(["ps", "-aq", "--filter", "label=dashboard-ws=1"], calls)
        self.assertEqual(calls[-1], ["rm", "-f", "abc123"])
