import json
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from dash import core
from dash.ext import ai, terminals
from tests import HOME, TMP


def term(tid: int, code: int | None = None, tag: str = ai.TAG) -> terminals.Term:
    return terminals.Term(tid, "local model", TMP, 0, -1, code=code, tag=tag)


class Base(unittest.TestCase):
    """Fresh settings file and terminal list for each test."""

    def setUp(self) -> None:
        self.file = TMP / "ai" / "ai.json"
        p = [
            mock.patch.object(ai, "SETTINGS_FILE", self.file),
            mock.patch.object(ai, "MODELS", []),
            mock.patch.dict(terminals.TERMS, clear=True),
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


class Ctx(unittest.TestCase):
    """ctx() reads the context size from the arguments."""

    def test_flags(self) -> None:
        self.assertEqual(ai.ctx({"args": "-m x -c 8192"}), 8192)
        self.assertEqual(ai.ctx({"args": "--ctx-size=4096"}), 4096)
        self.assertEqual(ai.ctx({"args": "--max-model-len 32768 --port 1"}), 32768)

    def test_none(self) -> None:
        self.assertIsNone(ai.ctx({"args": "-m model.gguf"}))
        self.assertIsNone(ai.ctx({}))

    def test_not_inside_word(self) -> None:
        self.assertIsNone(ai.ctx({"args": "x-c 100"}))


class Settings(Base):
    """settings() puts the saved values over the first preset."""

    def test_empty(self) -> None:
        self.assertEqual(ai.settings(), {"cmd": "", "args": ""})

    def test_preset(self) -> None:
        with mock.patch.object(
            ai, "MODELS", [{"cmd": "llama-server", "args": "-c 10"}]
        ):
            self.assertEqual(ai.settings(), {"cmd": "llama-server", "args": "-c 10"})

    def test_saved_wins(self) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_text(json.dumps({"args": "-c 20"}))
        with mock.patch.object(
            ai, "MODELS", [{"cmd": "llama-server", "args": "-c 10"}]
        ):
            self.assertEqual(ai.settings(), {"cmd": "llama-server", "args": "-c 20"})

    def test_bad_json(self) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_text("{nope")
        self.assertEqual(ai.settings(), {"cmd": "", "args": ""})


class ServerTerm(Base):
    """server_term() picks the newest tab tagged ai:server."""

    def test_none(self) -> None:
        terminals.TERMS[1] = term(1, tag="")
        self.assertIsNone(ai.server_term())

    def test_newest(self) -> None:
        terminals.TERMS.update(
            {1: term(1), 3: term(3), 2: term(2), 4: term(4, tag="ssh:x")}
        )
        self.assertEqual(ai.server_term().id, 3)


class Probe(unittest.TestCase):
    """probe() reads the server's /v1/models."""

    def resp(self, body: bytes) -> mock.MagicMock:
        r = mock.MagicMock()
        r.__enter__.return_value = r
        r.read.return_value = body
        return r

    def test_up(self) -> None:
        with mock.patch(
            "urllib.request.urlopen",
            return_value=self.resp(b'{"data": [{"id": "a"}, {}]}'),
        ):
            self.assertEqual(ai.probe(), ("up", ["a", ""]))

    def test_http_error(self) -> None:
        err = urllib.error.HTTPError("u", 503, "x", None, None)
        with mock.patch("urllib.request.urlopen", side_effect=err):
            self.assertEqual(ai.probe(), ("loading", []))

    def test_timeout(self) -> None:
        with mock.patch("urllib.request.urlopen", side_effect=TimeoutError()):
            self.assertEqual(ai.probe(), ("loading", []))

    def test_down(self) -> None:
        with mock.patch("urllib.request.urlopen", side_effect=ConnectionRefusedError()):
            self.assertEqual(ai.probe(), ("down", []))

    def test_bad_json(self) -> None:
        with mock.patch("urllib.request.urlopen", return_value=self.resp(b"nope")):
            self.assertEqual(ai.probe(), ("down", []))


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
    """status() reports the agent and the server."""

    def test_claude(self) -> None:
        with (
            mock.patch.object(ai, "agent", return_value=core.AGENTS["claude"]),
            mock.patch.object(
                ai, "claude_account", return_value={"loggedIn": True}
            ) as acct,
        ):
            d = ai.status({"fresh": ["1"]})
        acct.assert_called_once_with(True)
        self.assertEqual(d["agent"], "claude")
        self.assertEqual(d["account"], {"loggedIn": True})
        self.assertEqual([a["name"] for a in d["agents"]], ["claude", "pi"])
        self.assertEqual(
            {a["name"]: a["local"] for a in d["agents"]}, {"claude": False, "pi": True}
        )
        self.assertNotIn("state", d)

    def test_no_agent(self) -> None:
        with (
            mock.patch.object(ai, "agent", return_value=None),
            mock.patch.object(ai, "probe", return_value=("down", [])),
        ):
            d = ai.status({})
        self.assertIsNone(d["agent"])
        self.assertEqual(d["state"], "down")

    def pi(self, st: str, t: terminals.Term | None = None) -> dict:
        if t:
            terminals.TERMS[t.id] = t
        with (
            mock.patch.object(ai, "agent", return_value=core.AGENTS["pi"]),
            mock.patch.object(
                ai, "probe", return_value=(st, ["local-model"] if st == "up" else [])
            ),
        ):
            return ai.status({})

    def test_down(self) -> None:
        d = self.pi("down")
        self.assertEqual(d["state"], "down")
        self.assertIsNone(d["term"])
        self.assertFalse(d["elsewhere"])
        self.assertEqual(d["url"], f"http://127.0.0.1:{ai.PORT}/v1")
        self.assertEqual(d["settings"], {"cmd": "", "args": ""})
        self.assertFalse(d["ok"])

    def test_starting(self) -> None:
        d = self.pi("down", term(5))
        self.assertEqual(d["state"], "starting")
        self.assertEqual(d["term"], 5)

    def test_exited(self) -> None:
        self.assertEqual(self.pi("down", term(5, code=1))["state"], "exited")

    def test_up_here(self) -> None:
        d = self.pi("up", term(5))
        self.assertEqual(d["served"], ["local-model"])
        self.assertFalse(d["elsewhere"])

    def test_up_elsewhere(self) -> None:
        self.assertTrue(self.pi("up")["elsewhere"])
        self.assertTrue(self.pi("loading", term(6, code=0))["elsewhere"])


class Stop(Base):
    """stop() closes the server tabs and waits for the port."""

    def test_nothing(self) -> None:
        with (
            mock.patch.object(terminals, "term_close") as close,
            mock.patch.object(ai, "probe") as p,
        ):
            self.assertEqual(ai.stop(), {})
        close.assert_not_called()
        p.assert_not_called()

    def test_closes_all_and_waits(self) -> None:
        terminals.TERMS.update({1: term(1, code=0), 2: term(2), 3: term(3, tag="")})
        states = iter([("up", []), ("down", [])])
        with (
            mock.patch.object(terminals, "term_close") as close,
            mock.patch.object(ai, "probe", side_effect=lambda: next(states)),
            mock.patch("time.sleep") as sl,
        ):
            ai.stop()
        self.assertEqual(sorted(c[0][0] for c in close.call_args_list), [1, 2])
        sl.assert_called_once()

    def test_gives_up(self) -> None:
        terminals.TERMS[2] = term(2)
        with (
            mock.patch.object(terminals, "term_close"),
            mock.patch.object(ai, "probe", return_value=("up", [])) as p,
            mock.patch("time.sleep"),
        ):
            ai.stop()
        self.assertEqual(p.call_count, 60)

    def test_exited_no_wait(self) -> None:
        terminals.TERMS[2] = term(2, code=0)
        with (
            mock.patch.object(terminals, "term_close"),
            mock.patch.object(ai, "probe") as p,
        ):
            ai.stop()
        p.assert_not_called()


class StartServer(Base):
    """start_server() checks the settings and spawns the server tab."""

    def save(self, cmd: str, args: str = "") -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_text(json.dumps({"cmd": cmd, "args": args}))

    def test_no_cmd(self) -> None:
        self.assertEqual(ai.start_server()["toast"]["title"], "No command")

    def test_not_installed(self) -> None:
        self.save("no-such-program-xyz")
        self.assertEqual(
            ai.start_server()["toast"]["title"], "no-such-program-xyz is not installed"
        )

    def test_bad_args(self) -> None:
        self.save("sh", "'unclosed")
        self.assertEqual(ai.start_server()["toast"]["title"], "Bad arguments")

    def test_port_in_use(self) -> None:
        self.save("sh", "-c 1")
        with (
            mock.patch.object(ai, "stop"),
            mock.patch.object(ai, "probe", return_value=("up", [])),
            mock.patch.object(terminals, "spawn") as sp,
        ):
            r = ai.start_server()
        self.assertEqual(r["toast"]["title"], f"Port {ai.PORT} is in use")
        sp.assert_not_called()

    def test_starts(self) -> None:
        self.save("sh", "-c 'x y' ~/m.gguf")
        with (
            mock.patch.object(ai, "stop") as st,
            mock.patch.object(ai, "probe", return_value=("down", [])),
            mock.patch.object(terminals, "spawn") as sp,
        ):
            r = ai.start_server()
        st.assert_called_once()
        self.assertEqual(r["toast"]["kind"], "info")
        self.assertEqual(r["toast"]["title"], "Starting sh")
        args, kw = sp.call_args
        self.assertEqual(args[1], ai.ROOT)
        self.assertEqual(args[2], ["sh", "-c", "x y", str(Path.home() / "m.gguf")])
        self.assertEqual(kw, {"name": "local model", "tag": ai.TAG})


class Save(Base):
    """save() validates and stores the settings."""

    def test_requires_cmd(self) -> None:
        self.assertEqual(ai.save({"args": "x"})["toast"]["kind"], "err")
        self.assertFalse(self.file.exists())

    def test_one_line(self) -> None:
        self.assertEqual(ai.save({"cmd": "a", "args": "x\ny"})["toast"]["kind"], "err")
        self.assertEqual(ai.save({"cmd": "a" * 2001})["toast"]["kind"], "err")

    def test_saved(self) -> None:
        r = ai.save({"cmd": " llama ", "args": " -c 5 ", "other": 1})
        self.assertEqual(r["toast"]["title"], "Saved")
        self.assertEqual(
            json.loads(self.file.read_text()), {"cmd": "llama", "args": "-c 5"}
        )

    def test_restarts_running(self) -> None:
        terminals.TERMS[1] = term(1)
        with mock.patch.object(ai, "start_server", return_value={"x": 1}) as st:
            self.assertEqual(ai.save({"cmd": "llama"}), {"x": 1})
        st.assert_called_once()

    def test_exited_not_restarted(self) -> None:
        terminals.TERMS[1] = term(1, code=0)
        with mock.patch.object(ai, "start_server") as st:
            self.assertEqual(ai.save({"cmd": "llama"})["toast"]["title"], "Saved")
        st.assert_not_called()


class Use(Base):
    """use() switches the agent and stops the server for account agents."""

    def setUp(self) -> None:
        super().setUp()
        self.ok = {"toast": {"kind": "info", "title": "t", "body": ""}}

    def test_pi_keeps_server(self) -> None:
        terminals.TERMS[1] = term(1)
        with (
            mock.patch.object(terminals, "use_agent", return_value=self.ok) as ua,
            mock.patch.object(ai, "stop") as st,
        ):
            self.assertEqual(ai.use("pi"), self.ok)
        ua.assert_called_once_with("pi")
        st.assert_not_called()

    def test_claude_stops_server(self) -> None:
        terminals.TERMS[1] = term(1)
        with (
            mock.patch.object(terminals, "use_agent", return_value=self.ok),
            mock.patch.object(ai, "stop") as st,
        ):
            r = ai.use("claude")
        st.assert_called_once()
        self.assertEqual(r["toast"]["body"], "Local model server stopped.")

    def test_claude_no_server(self) -> None:
        with (
            mock.patch.object(terminals, "use_agent", return_value=self.ok),
            mock.patch.object(ai, "stop") as st,
        ):
            ai.use("claude")
        st.assert_not_called()

    def test_route(self) -> None:
        with mock.patch.object(ai, "use", return_value={}) as u:
            ai.POST["/ai/agent"]({"agent": "pi"})
        u.assert_called_once_with("pi")


class Reset(Base):
    """reset() drops the saved settings."""

    def test_reset(self) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_text("{}")
        self.assertEqual(ai.reset()["toast"]["title"], "Settings reset")
        self.assertFalse(self.file.exists())

    def test_reset_missing(self) -> None:
        self.assertEqual(ai.reset()["toast"]["title"], "Settings reset")

    def test_restarts_running(self) -> None:
        terminals.TERMS[1] = term(1)
        with mock.patch.object(ai, "start_server", return_value={"x": 1}):
            self.assertEqual(ai.reset(), {"x": 1})


class AgentCmd(Base):
    """agent_cmd() points pi tabs at the local server."""

    def test_passthrough(self) -> None:
        cmd = ["claude", "-n", "t"]
        self.assertIs(ai.agent_cmd("claude", cmd), cmd)

    def env(self, out: list[str]) -> dict:
        self.assertEqual(out[0], "/usr/bin/env")
        k, _, v = out[1].partition("=")
        self.assertEqual(k, "DASHBOARD_AI")
        return json.loads(v)

    def test_pi(self) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_text(json.dumps({"cmd": "x", "args": "-c 4096"}))
        with mock.patch.object(
            ai,
            "conf",
            return_value={"thinking": ["low", "high"], "model": {"maxTokens": 9}},
        ):
            out = ai.agent_cmd("pi", ["pi", "-n", "t", "hello"])
        self.assertEqual(
            out[2:],
            [
                "pi",
                "-e",
                str(ai.PI_EXT),
                "--model",
                "dashboard/local-model",
                "-n",
                "t",
                "hello",
            ],
        )
        m = self.env(out)
        self.assertEqual(m["url"], f"http://127.0.0.1:{ai.PORT}/v1")
        self.assertEqual(m["id"], "local-model")
        self.assertEqual(m["ctx"], 4096)
        self.assertEqual(m["model"]["maxTokens"], 9)
        self.assertEqual(
            m["model"]["thinkingLevelMap"],
            {
                "minimal": None,
                "low": "low",
                "medium": None,
                "high": "high",
                "xhigh": None,
                "max": None,
            },
        )

    def test_pi_plain(self) -> None:
        with mock.patch.object(ai, "conf", return_value={}):
            m = self.env(ai.agent_cmd("pi", ["pi"]))
        self.assertIsNone(m["ctx"])
        self.assertEqual(m["model"], {})

    def test_pi_ext_exists(self) -> None:
        self.assertTrue(ai.PI_EXT.is_file())


class Routes(unittest.TestCase):
    """GET and POST map to the functions."""

    def test_routes(self) -> None:
        self.assertIs(ai.GET["/ai/status"], ai.status)
        self.assertIs(ai.POST["/ai/settings"], ai.save)
        for path, fn in (
            ("/ai/start", "start_server"),
            ("/ai/stop", "stop"),
            ("/ai/reset", "reset"),
        ):
            with mock.patch.object(ai, fn, return_value={"ok": 1}):
                self.assertEqual(ai.POST[path]({}), {"ok": 1})
        self.assertIn("/ai/status", core.GET)


if __name__ == "__main__":
    unittest.main()
