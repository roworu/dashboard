import json
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from dash import core
from dash.ext import ai, terminals
from tests import HOME, TMP


class Base(unittest.TestCase):
    """Fresh settings file and terminal list for each test."""

    def setUp(self) -> None:
        self.file = TMP / "ai" / "ai.json"
        p = [
            mock.patch.object(ai, "SETTINGS_FILE", self.file),
            mock.patch.dict(terminals.TERMS, clear=True),
            mock.patch.object(ai, "here", lambda a: a.name == "second"),  # not what happens to be installed on this machine
        ]
        for x in p:
            x.start()
            self.addCleanup(x.stop)
        self.addCleanup(self.file.unlink, missing_ok=True)


class Paths(unittest.TestCase):
    """Module paths stay inside the test home."""

    def test_settings_file(self) -> None:
        self.assertTrue(str(ai.SETTINGS_FILE).startswith(str(HOME)))


class Installed(unittest.TestCase):
    """installed() finds programs on PATH."""

    def test_found(self) -> None:
        self.assertTrue(ai.installed("sh"))

    def test_missing(self) -> None:
        self.assertFalse(ai.installed("no-such-program-xyz"))

    def test_blank(self) -> None:
        self.assertFalse(ai.installed("  "))


class ClaudeAccount(unittest.TestCase):
    """claude_account() reads `claude auth status --json`."""

    def setUp(self) -> None:
        core._cache.pop("ai-claude-account", None)
        self.addCleanup(core._cache.pop, "ai-claude-account", None)

    def test_not_installed(self) -> None:
        with mock.patch("shutil.which", return_value=None):
            self.assertEqual(
                ai.claude_account(),
                {"loggedIn": False, "error": "claude is not installed"},
            )

    def test_logged_in(self) -> None:
        out = json.dumps({"loggedIn": True, "email": "a@b", "orgName": "o", "extra": 1})
        with (
            mock.patch("shutil.which", return_value="/bin/claude"),
            mock.patch.object(ai, "run", return_value=(0, out)) as r,
        ):
            d = ai.claude_account()
        self.assertEqual(r.call_args[0][0], ["claude", "auth", "status", "--json"])
        self.assertTrue(d["loggedIn"])
        self.assertEqual(d["email"], "a@b")
        self.assertNotIn("extra", d)
        self.assertIn("subscriptionType", d)

    def test_bad_output(self) -> None:
        with (
            mock.patch("shutil.which", return_value="/bin/claude"),
            mock.patch.object(ai, "run", return_value=(1, "boom")),
        ):
            self.assertEqual(
                ai.claude_account(True), {"loggedIn": False, "error": "boom"}
            )

    def test_empty_output(self) -> None:
        with (
            mock.patch("shutil.which", return_value="/bin/claude"),
            mock.patch.object(ai, "run", return_value=(3, "")),
        ):
            self.assertEqual(ai.claude_account(True)["error"], "exit 3")

    def test_cached(self) -> None:
        with (
            mock.patch("shutil.which", return_value="/bin/claude"),
            mock.patch.object(ai, "run", return_value=(1, "x")) as r,
        ):
            ai.claude_account()
            ai.claude_account()
            self.assertEqual(r.call_count, 1)
            ai.claude_account(True)
            self.assertEqual(r.call_count, 2)


class Status(Base):
    """status() reports the agent, each agent's command line and the Claude account."""

    def test_status(self) -> None:
        ai.write(commands={"second": "SECOND_FLAG=1 second"})
        with (
            mock.patch.object(ai, "agent", return_value=core.AGENTS["claude"]),
            mock.patch.object(ai, "claude_account", return_value={"loggedIn": True}) as acct,
        ):
            d = ai.status({"fresh": ["1"]})
        acct.assert_called_once_with(True, "")
        self.assertEqual((d["agent"], d["account"]), ("claude", {"loggedIn": True}))
        self.assertEqual({a["name"]: (a["account"], a["cmd"]) for a in d["agents"]},
                         {"claude": (True, ""), "codex": (False, ""), "second": (False, "SECOND_FLAG=1 second")})  # the recommended ones, and the ones installed

    def test_no_claude(self) -> None:
        with (
            mock.patch.dict(core.AGENTS, {"second": core.AGENTS["second"]}, clear=True),
            mock.patch.object(ai, "agent", return_value=None),
            mock.patch.object(ai, "claude_account") as acct,
        ):
            d = ai.status({})
        acct.assert_not_called()
        self.assertNotIn("account", d)
        self.assertIsNone(d["agent"])


class Split(unittest.TestCase):
    """split() parts leading env vars from the program and its flags."""

    def test_split(self) -> None:
        self.assertEqual(ai.split("A=1 B='x y' second --t C=2"), (["A=1", "B=x y"], ["second", "--t", "C=2"]))
        self.assertEqual(ai.split("second"), ([], ["second"]))
        self.assertEqual(ai.split("A=1"), (["A=1"], []))
        self.assertEqual(ai.split(""), ([], []))
        with self.assertRaises(ValueError):
            ai.split("second 'open")


class SaveCmd(Base):
    """save_cmd() keeps one command line per agent in the settings file."""

    def test_save_and_clear(self) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_text(json.dumps({"presets": [], "commands": {"claude": "claude --x"}}))
        r = ai.save_cmd({"agent": "second", "cmd": " SECOND_FLAG=1 second --thinking high "})
        self.assertEqual(r["toast"]["kind"], "ok")
        self.assertEqual(ai.commands(), {"claude": "claude --x", "second": "SECOND_FLAG=1 second --thinking high"})
        ai.save_cmd({"agent": "second", "cmd": ""})
        self.assertEqual(ai.commands(), {"claude": "claude --x"})
        self.assertEqual(ai.saved()["presets"], [])  # other keys stay

    def test_rejected(self) -> None:
        for q in ({"agent": "nope", "cmd": "x"}, {"agent": "second", "cmd": "second\n--x"}, {"agent": "second", "cmd": "second 'x"},
                  {"agent": "second", "cmd": "A=1"}, {"agent": "second", "cmd": "x" * 2001}):
            self.assertEqual(ai.save_cmd(q)["toast"]["kind"], "err", q)
        self.assertEqual(ai.commands(), {})

    def test_bad_file(self) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_text(json.dumps({"commands": "x"}))
        self.assertEqual(ai.commands(), {})


class AgentCmd(Base):
    """agent_cmd() runs a new tab with the agent's command line."""

    def test_passthrough(self) -> None:
        cmd = ["claude", "-n", "t"]
        self.assertIs(ai.agent_cmd("claude", cmd), cmd)

    def test_env_program_flags(self) -> None:
        ai.write(commands={"second": "SECOND_FLAG=1 X='a b' ~/bin/second --thinking high"})
        out = ai.agent_cmd("second", ["second", "-n", "t", "go"])
        self.assertEqual(out, ["/usr/bin/env", "SECOND_FLAG=1", "X=a b", str(Path.home() / "bin" / "second"),
                               "--thinking", "high", "-n", "t", "go"])

    def test_no_env(self) -> None:
        ai.write(commands={"claude": "claude --model opus"})
        self.assertEqual(ai.agent_cmd("claude", ["claude", "-n", "t"]), ["claude", "--model", "opus", "-n", "t"])

    def test_bad_line_ignored(self) -> None:
        cmd = ["second", "-n", "t"]
        for line in ("second 'open", "A=1"):
            ai.write(commands={"second": line})
            self.assertIs(ai.agent_cmd("second", cmd), cmd)


class Logins(Base):
    """Claude logins: each has a CLAUDE_CONFIG_DIR; the one in use goes into new tabs' command."""

    def test_default_only(self) -> None:
        self.assertEqual(ai.logins(), [{"id": "", "name": "Default", "dir": ""}])
        self.assertEqual(ai.login_home(), "")

    def test_add_use_del(self) -> None:
        ai.login_add({"name": "Work Acct"})
        self.assertEqual(ai.logins()[1], {"id": "work-acct", "name": "Work Acct", "dir": "~/.claude-work-acct"})
        self.assertEqual(ai.login_add({"name": "work acct"})["toast"]["kind"], "err")  # same id
        ai.login_use({"id": "work-acct"})
        self.assertEqual(ai.login_home(), "~/.claude-work-acct")
        self.assertEqual(ai.agent_cmd("claude", ["claude", "-n", "t"]),
                         ["/usr/bin/env", f"CLAUDE_CONFIG_DIR={Path.home()}/.claude-work-acct", "claude", "-n", "t"])
        self.assertIs(ai.agent_cmd("second", c := ["second"]), c)  # only Claude
        ai.login_del({"id": "work-acct"})
        self.assertEqual((ai.login_home(), len(ai.logins())), ("", 1))

    def test_env_joins_the_command(self) -> None:
        ai.write(commands={"claude": "A=1 claude --model opus"})
        ai.login_add({"name": "b", "dir": "/x"})
        ai.login_use({"id": "b"})
        self.assertEqual(ai.agent_cmd("claude", ["claude", "-n", "t"]),
                         ["/usr/bin/env", "A=1", "CLAUDE_CONFIG_DIR=/x", "claude", "--model", "opus", "-n", "t"])

    def test_account_asked_with_its_dir(self) -> None:
        core._cache.pop("ai-claude-account/x", None)
        with mock.patch("shutil.which", return_value="/bin/claude"), mock.patch.object(ai, "run", return_value=(0, '{"loggedIn": true}')) as r:
            ai.claude_account(True, "/x")
        self.assertEqual(r.call_args.kwargs["env"], {"CLAUDE_CONFIG_DIR": "/x"})


class McpSet(Base):
    """mcp_set turns the dashboard tools off and on per agent (state.json `mcp_off`)."""

    def test_toggle(self) -> None:
        saved = {}
        with (
            mock.patch.object(ai, "setting", side_effect=lambda k, d=None: saved.get(k, d)),
            mock.patch.object(ai, "set_setting", side_effect=saved.__setitem__),
        ):
            r = ai.mcp_set("second", False)
            self.assertEqual(saved["mcp_off"], ["second"])
            self.assertEqual(r["toast"]["title"], "Dashboard tools off for Second")
            ai.mcp_set("claude", False)
            ai.mcp_set("second", False)  # twice: listed once
            self.assertEqual(saved["mcp_off"], ["claude", "second"])
            self.assertEqual(ai.mcp_set("second", True)["toast"]["title"], "Dashboard tools on for Second")
            self.assertEqual(saved["mcp_off"], ["claude"])
            self.assertEqual(ai.mcp_set("nope", True)["toast"]["kind"], "err")

    def test_status(self) -> None:
        with (
            mock.patch.object(ai, "setting", return_value=["second"]),
            mock.patch.object(ai, "claude_account", return_value={}),
        ):
            d = ai.status({})
        self.assertEqual(d["mcp_off"], ["second"])
        self.assertEqual({a["name"]: a["tools"] for a in d["agents"]}, {"claude": True, "codex": True, "second": True})


NO = {"hidden": [], "tools": True, "dashboard": True}  # every agent gets the dashboard's servers, none off


class McpOwn(Base):
    """Servers added in the MCP view (ai.json `mcp`) and servers off per agent (`mcp_hidden`)."""

    def test_add(self) -> None:
        r = ai.mcp_add({"name": "excalidraw", "cmd": "EXPRESS_SERVER_URL=http://127.0.0.1:3000 npx -y mcp-excalidraw-server"})
        self.assertEqual(r["toast"]["kind"], "ok")
        ai.mcp_add({"name": "web", "cmd": "https://x/mcp\n"})
        ai.mcp_add({"name": "ml", "cmd": "docker run \\\n  -e A=1\n  img"})  # lines may end in \ or not
        self.assertEqual(ai.mcp_own().pop("ml"), {"command": "docker", "args": ["run", "-e", "A=1", "img"]})
        ai.mcp_del("ml")
        self.assertEqual(ai.mcp_own(), {
            "excalidraw": {"command": "npx", "args": ["-y", "mcp-excalidraw-server"], "env": {"EXPRESS_SERVER_URL": "http://127.0.0.1:3000"}},
            "web": {"type": "http", "url": "https://x/mcp"}})
        for q in ({"name": "dashboard", "cmd": "x"}, {"name": "a b", "cmd": "x"}, {"name": "a", "cmd": "A=1"}, {"name": "a", "cmd": "x 'y"}):
            self.assertEqual(ai.mcp_add(q)["toast"]["kind"], "err", q)
        self.assertEqual(len(ai.mcp_own()), 2)

    def test_use_and_del(self) -> None:
        ai.mcp_add({"name": "ex", "cmd": "ex"})
        self.assertEqual(ai.mcp_use("claude", "fs", False)["toast"]["kind"], "err")  # the agent's own: only listed
        self.assertEqual(ai.mcp_use("claude", "ex", False)["toast"]["kind"], "info")
        ai.mcp_use("second", "ex", False)
        self.assertEqual(ai.mcp_hidden(), {"claude": ["ex"], "second": ["ex"]})
        self.assertEqual(ai.agent_mcp("claude"), {})
        self.assertEqual(ai.agent_mcp("other"), {"ex": {"command": "ex", "args": []}})
        ai.mcp_del("ex")
        self.assertEqual((ai.mcp_own(), ai.mcp_hidden()), ({}, {}))
        self.assertNotIn("mcp", ai.saved())
        ai.mcp_add({"name": "ex", "cmd": "ex"})
        self.assertEqual(ai.mcp_use("nope", "ex", False)["toast"]["kind"], "err")

    def test_routes(self) -> None:
        with mock.patch.object(ai, "mcp_use", return_value={"ok": 1}) as mu:
            ai.POST["/ai/mcp/use"]({"agent": "second", "server": "fs", "on": 0})
        mu.assert_called_once_with("second", "fs", False)
        self.assertIs(ai.POST["/ai/mcp/add"], ai.mcp_add)
        self.assertIn(ai.agent_mcp, core.hook("agent_mcp"))


class Mcp(unittest.TestCase):
    """mcp_servers: one entry per installed agent that lists MCP servers."""

    def agents(self, **res) -> dict:
        return {n: core.Agent(n, n.title(), program=(n,), mcp=(lambda r=r: r)) for n, r in res.items()}

    def setUp(self) -> None:
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d)
        for p in (mock.patch.object(ai, "MCP_FILE", d / "mcp.json"), mock.patch.object(ai, "SETTINGS_FILE", d / "ai.json")):
            p.start()
            self.addCleanup(p.stop)

    def data(self, ags: dict, have=("a", "b"), fresh: bool = True) -> dict:
        """The view's data once the background check is done."""
        with mock.patch.dict(ai.AGENTS, ags, clear=True), mock.patch.object(ai, "here", side_effect=lambda a: a.name in have):
            ai.mcp_servers(fresh)
            for _ in range(200):
                if not ai._mcp["busy"]:
                    break
                time.sleep(0.01)
            return ai.mcp_servers()

    def test_rows(self) -> None:
        fs = [{"name": "fs", "st": "ok", "detail": "up", "where": "x"}]
        d = self.data(self.agents(a=fs, b=[], c=[{"name": "hidden", "st": "ok", "detail": "", "where": ""}]))
        self.assertFalse(d["checking"])
        self.assertGreater(d["at"], 0)
        self.assertEqual(d["agents"], [{"name": "a", "label": "A", "servers": fs} | NO, {"name": "b", "label": "B", "servers": []} | NO])  # c is not installed
        self.assertEqual(d["own"], [])

    def test_kept_and_background(self) -> None:
        ags = self.agents(a=[])
        self.data(ags)
        calls = []
        ags["a"].mcp = lambda: calls.append(1) or []
        with mock.patch.dict(ai.AGENTS, ags, clear=True), mock.patch.object(ai, "here", return_value=True):
            self.assertFalse(ai.mcp_servers()["checking"])  # fresh enough: the kept list, no new check
            self.assertEqual(calls, [])
        ai.MCP_FILE.unlink()
        gate = threading.Event()
        ags["a"].mcp = lambda: gate.wait(5) and []
        with mock.patch.dict(ai.AGENTS, ags, clear=True), mock.patch.object(ai, "here", return_value=True):
            d = ai.mcp_servers()  # nothing kept: a check starts, the answer comes at once
            self.assertTrue(d["checking"])
            self.assertEqual(d["agents"], [{"name": "a", "label": "A"} | NO])
            gate.set()
        self.data(ags)  # wait for it

    def test_dashboard(self) -> None:
        ags = self.agents(a=[], b="boom")
        with mock.patch.object(ai, "setting", return_value=["b"]):
            d = self.data(ags)
        self.assertEqual(d["agents"], [{"name": "a", "label": "A", "servers": []} | NO, NO | {"name": "b", "label": "B", "dashboard": False, "error": "boom"}])

    def test_error_and_none(self) -> None:
        self.assertEqual(self.data(self.agents(a="boom"))["agents"], [{"name": "a", "label": "A", "error": "boom"} | NO])

    def test_own_and_hidden(self) -> None:
        ai.write(mcp={"ex": {"command": "npx", "args": ["-y", "ex"], "env": {"A": "1 2"}}, "web": {"type": "http", "url": "https://x/mcp"}},
                 mcp_hidden={"a": ["ex"]})
        d = self.data(self.agents(a=[]))
        self.assertEqual(d["own"], [{"name": "ex", "line": "'A=1 2' npx -y ex", "text": "'A=1 2' npx \\\n  -y ex"},
                                    {"name": "web", "line": "https://x/mcp", "text": "https://x/mcp"}])
        self.assertEqual(d["agents"][0]["hidden"], ["ex"])
        self.assertEqual(self.data({}), {"empty": "No installed agent lists MCP servers."})

    def test_source(self) -> None:
        with mock.patch.object(ai, "mcp_servers", return_value={"agents": []}) as m:
            self.assertEqual(core.SOURCES["ai.mcp"].fn({"fresh": True}), {"agents": []})
        m.assert_called_once_with(True)
        self.assertNotIn("claude.mcp", core.SOURCES)


class Routes(unittest.TestCase):
    """GET and POST map to the functions."""

    def test_routes(self) -> None:
        self.assertIs(ai.GET["/ai/status"], ai.status)
        self.assertIs(ai.POST["/ai/cmd"], ai.save_cmd)
        with mock.patch.object(ai, "mcp_set", return_value={"ok": 2}) as ms:
            self.assertEqual(ai.POST["/ai/mcp"]({"agent": "second", "on": 1}), {"ok": 2})
        ms.assert_called_once_with("second", True)
        self.assertIn("/ai/status", core.GET)


if __name__ == "__main__":
    unittest.main()
