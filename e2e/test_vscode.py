import json
import os
import re
import signal
import subprocess
import sys
import time
import uuid

from e2e import TMP, WS, PageTest, expect, fake, server, write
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
    sys.exit(1 if M.get("pull") else 0)
if a[0] == "pull":
    for i, l in enumerate(["0123456789ab: Pulling fs layer", "ba9876543210: Pulling fs layer", "0123456789ab: Pull complete",
                           "ba9876543210: Already exists", "Digest: sha256:x"]):
        print(l, flush=True); slow("pull")
    sys.exit(1 if M.get("pull") == "fail" else 0)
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

    def new_code(self) -> None:
        self.page.click("#tabs .newtab")
        self.page.locator("#tabmenu .ntitem", has_text="Code").click()

    def tab(self):
        return self.page.locator("#tabs .tab[data-kind=code]")

    def test_start_and_stop(self) -> None:
        self.new_code()
        tab = self.tab()
        expect(tab.locator(".sub")).to_have_text("VS Code")
        frame = self.page.frame_locator(".term.code iframe")
        expect(frame.locator("h1")).to_have_text("fake vscode")
        src = self.page.locator(".term.code iframe").get_attribute("src")
        self.assertRegex(
            src, r"^http://127\.0\.0\.1:\d+/\?folder=/home/workspace/ws&tkn="
        )
        run = next(c for c in self.dk.calls() if c[0] == "run")
        self.assertIn("dash.title=ws", run)
        self.assertIn(f"{WS}:/home/workspace/ws", run)
        self.assertIn("--connection-token", run)
        self.assertIn("label=disable", run)
        self.assertIn("--init", run)
        self.assertNotIn("--userns=keep-id:uid=1000,gid=1000", run)
        self.new_code()  # the same folder: the open editor, no second tab
        expect(tab).to_have_count(1)
        tab.locator(".x").click()
        self.page.locator(
            "#tabmenu [data-a=yes], #tabmenu button", has_text="Stop"
        ).first.click()
        expect(tab).to_have_count(0)
        self.assertTrue(any(c[:2] == ["rm", "-f"] for c in self.dk.calls()[-2:]))

    def test_podman(self) -> None:
        # no docker: podman runs the editor as the image user, with no SELinux label on the folder mount
        self.fake("docker", "#!/bin/sh\nexit 1\n")
        self.fake("podman", self.dk.script)
        self.new_code()
        expect(self.tab().locator(".sub")).to_have_text("VS Code")
        run = next(c for c in self.dk.calls() if c[0] == "run")
        self.assertIn("--userns=keep-id:uid=1000,gid=1000", run)
        self.assertIn("label=disable", run)
        self.assertTrue(run[run.index("--entrypoint") + 2].startswith("docker.io/"))

    def test_pull_steps(self) -> None:
        self.dk.set(pull=True, slow={"pull": 0.4})
        self.new_code()
        wait = self.page.locator(".term.code .edwait")
        expect(wait.locator("h3")).to_have_text("Starting VS Code: ws")
        expect(wait.locator(".step")).to_contain_text(
            "Pulling docker.io/gitpod/openvscode-server:latest (first time only)"
        )
        expect(wait.locator(".step")).to_contain_text(re.compile(r"\d of 2 layers"))
        expect(self.tab()).to_have_class(re.compile(r"\bbusy\b"))
        expect(self.tab().locator(".sub")).to_have_text("starting…")
        expect(wait.locator(".el")).to_have_text(re.compile(r"^\d+ s$"))
        expect(self.page.frame_locator(".term.code iframe").locator("h1")).to_have_text(
            "fake vscode", timeout=15000
        )
        expect(self.tab()).not_to_have_class(re.compile(r"\bbusy\b"))

    def test_pull_fails(self) -> None:
        self.dk.set(pull="fail")
        self.new_code()
        expect(self.page.locator("#toasts .toast.err")).to_contain_text(
            "pulling docker.io/gitpod/openvscode-server:latest failed"
        )
        expect(self.tab()).to_have_count(0)

    def test_run_fails(self) -> None:
        self.dk.set(run="fail")
        self.new_code()
        t = self.page.locator("#toasts .toast.err")
        expect(t).to_contain_text("VS Code failed: ws")
        expect(t).to_contain_text("port is already allocated")
        expect(self.tab()).to_have_count(0)

    def test_folder_not_shared(self) -> None:
        self.dk.set(unshared=True)
        self.new_code()
        expect(self.page.locator("#toasts .toast.err")).to_contain_text(
            "is not shared with the container engine"
        )
        expect(self.tab()).to_have_count(0)

    def test_close_while_starting(self) -> None:
        self.dk.set(slow={"mount": 2})
        self.new_code()
        expect(self.page.locator(".term.code .edwait .step")).to_contain_text(
            "Checking the folder mount"
        )
        self.tab().locator(".x").click()
        self.page.click("#tabmenu [data-a=yes]")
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
        subprocess.run(
            ["git", "-C", str(repo), "config", "user.name", "Ann Dev"], check=True
        )
        subprocess.run(
            ["git", "-C", str(repo), "config", "user.email", "ann@x.io"], check=True
        )
        write(repo / "a.txt", "x")
        self.addCleanup(subprocess.run, ["rm", "-rf", str(repo)], check=False)
        self.page.click("#refbtn")
        row = self.page.locator("table.repos tr", has_text=name)
        row.locator("form[action='/code'] button").click()
        expect(self.tab().locator(".tl")).to_have_text(name)
        expect(self.page.frame_locator(".term.code iframe").locator("h1")).to_have_text(
            "fake vscode"
        )
        run = next(c for c in self.dk.calls() if c[0] == "run")
        self.assertIn(
            "GIT_AUTHOR_NAME=Ann Dev", run
        )  # commits in the container use the host's identity
        self.assertIn("GIT_COMMITTER_EMAIL=ann@x.io", run)

    def test_terminal_tab_folder(self) -> None:
        before = set(self.page.evaluate("Object.keys(terms)"))
        self.page.click("#tabs .newtab")
        self.page.locator("#tabmenu .ntitem", has_text="Shell").click()
        self.page.wait_for_function(
            "n => Object.keys(terms).length > n", arg=len(before)
        )
        tid = next(
            i for i in self.page.evaluate("Object.keys(terms)") if i not in before
        )
        self.addCleanup(lambda: self.post("/term/close", {"id": int(tid)}))
        self.page.locator(f"#tabs .tab[data-id='{tid}']").click(button="right")
        self.page.locator("#tabmenu button", has_text="Open folder in VS Code").click()
        expect(self.page.frame_locator(".term.code iframe").locator("h1")).to_have_text(
            "fake vscode"
        )

    def test_pr_without_folder(self) -> None:
        r = self.post(
            "/code", {"kind": "pr", "name": "acme/notcloned#1"}
        )  # the PR row's button sends this
        self.assertEqual(r["toast"]["title"], "no folder for pr acme/notcloned#1")
        r = self.post("/code", {"kind": "nope", "name": "x"})
        self.assertEqual(r["toast"]["kind"], "err")
        r = self.post("/code/stop", {"id": "gone"})
        self.assertEqual(r["toast"]["title"], "unknown editor: gone")


class AdoptTest(OwnPageTest):
    """A dashboard finds the editors it started before a restart, and removes them when it is stopped."""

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

    def test_adopt_then_shutdown(self) -> None:
        tab = self.page.locator("#tabs .tab[data-kind=code]")
        expect(tab.locator(".tl")).to_have_text("old editor")
        tab.click()
        expect(self.page.frame_locator(".term.code iframe").locator("h1")).to_have_text(
            "fake vscode"
        )
        self.ctx.close()
        self.dash.stop()  # SIGTERM: the editors go with it
        calls = self.dk.calls()
        self.assertIn(["ps", "-aq", "--filter", "label=dashboard-ws=1"], calls)
        self.assertEqual(calls[-1], ["rm", "-f", "abc123"])
