import json
import shutil
import tempfile
import threading
import time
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


class ModelName(unittest.TestCase):
    """model_name reads the model from server arguments."""

    def test_names(self) -> None:
        for args, want in {
            "-hf unsloth/Qwen4-35B-A3B-GGUF:UD-Q3_K_XL -c 1": "Qwen4-35B-A3B · UD-Q3_K_XL",
            "--hf-repo a/B-GGUF": "B",
            "-m ~/m/llama-3-8b.Q4.gguf": "llama-3-8b.Q4",
            "--model Qwen/Qwen3-8B": "Qwen3-8B",
            "serve x": "",
            "-m": "",
            '"bad': "",
        }.items():
            self.assertEqual(ai.model_name(args), want, args)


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
            {1: term(1), 3: term(3), 2: term(2), 4: term(4, tag="x:y")}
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
            mock.patch.object(ai, "probe", return_value=("down", [])),
        ):
            d = ai.status({"fresh": ["1"]})
        acct.assert_called_once_with(True)
        self.assertEqual(d["agent"], "claude")
        self.assertEqual(d["account"], {"loggedIn": True})
        self.assertEqual([a["name"] for a in d["agents"]], ["claude", "pi"])
        self.assertEqual(
            {a["name"]: a["local"] for a in d["agents"]}, {"claude": False, "pi": True}
        )
        self.assertEqual(d["state"], "down")  # pi's card shows the server too

    def test_only_claude(self) -> None:
        with (
            mock.patch.dict(core.AGENTS, {"claude": core.AGENTS["claude"]}, clear=True),
            mock.patch.object(ai, "agent", return_value=core.AGENTS["claude"]),
            mock.patch.object(ai, "claude_account", return_value={"loggedIn": False}),
        ):
            d = ai.status({})
        self.assertEqual(d["account"], {"loggedIn": False})
        self.assertNotIn("state", d)

    def test_model_and_presets(self) -> None:
        s = {"cmd": "llama-server", "args": "-hf org/Qwen-8B-GGUF:Q4_K_M -c 32768"}
        with (
            mock.patch.object(ai, "settings", return_value=s),
            mock.patch.object(ai, "MODELS", [s, {"cmd": "vllm", "args": "serve x"}]),
        ):
            d = self.pi("down")
        self.assertEqual((d["model"], d["ctx"], d["port"]), ("Qwen-8B · Q4_K_M", 32768, ai.PORT))
        self.assertEqual([p["label"] for p in d["presets"]], ["Qwen-8B · Q4_K_M · 32k context", "vllm"])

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
        self.assertEqual(args[1], Path.home())
        self.assertEqual(args[2], ["sh", "-c", "x y", str(Path.home() / "m.gguf")])
        self.assertEqual(kw, {"name": "local model", "tag": ai.TAG, "project": ""})

    def test_no_project(self) -> None:
        self.save("sh", "-c 1")
        with (
            mock.patch.object(ai, "stop"),
            mock.patch.object(ai, "probe", return_value=("down", [])),
            mock.patch.object(terminals, "spawn") as sp,
            mock.patch.dict(ai.PROJECTS, clear=True),
        ):
            r = ai.start_server()
        self.assertEqual(r["toast"]["title"], "Open a project first")
        sp.assert_not_called()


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


class McpSet(Base):
    """mcp_set turns the dashboard tools off and on per agent (state.json `mcp_off`)."""

    def test_toggle(self) -> None:
        saved = {}
        with (
            mock.patch.object(ai, "setting", side_effect=lambda k, d=None: saved.get(k, d)),
            mock.patch.object(ai, "set_setting", side_effect=saved.__setitem__),
        ):
            r = ai.mcp_set("pi", False)
            self.assertEqual(saved["mcp_off"], ["pi"])
            self.assertEqual(r["toast"]["title"], "Dashboard tools off for pi")
            ai.mcp_set("claude", False)
            ai.mcp_set("pi", False)  # twice: listed once
            self.assertEqual(saved["mcp_off"], ["claude", "pi"])
            self.assertEqual(ai.mcp_set("pi", True)["toast"]["title"], "Dashboard tools on for pi")
            self.assertEqual(saved["mcp_off"], ["claude"])
            self.assertEqual(ai.mcp_set("nope", True)["toast"]["kind"], "err")
            with mock.patch.object(core.AGENTS["pi"], "tools", None):
                self.assertEqual(ai.mcp_set("pi", True)["toast"]["kind"], "err")

    def test_status(self) -> None:
        with (
            mock.patch.object(ai, "setting", return_value=["pi"]),
            mock.patch.object(ai, "claude_account", return_value={}),
            mock.patch.object(ai, "probe", return_value=("down", [])),
        ):
            d = ai.status({})
        self.assertEqual(d["mcp_off"], ["pi"])
        self.assertEqual({a["name"]: a["tools"] for a in d["agents"]}, {"claude": True, "pi": True})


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


class Presets(Base):
    """presets(), save_presets() and save_pi(): kept in the settings file next to the command."""

    def test_presets(self) -> None:
        with mock.patch.object(ai, "MODELS", [{"cmd": "cfg"}]):
            self.assertEqual(ai.presets(), [{"cmd": "cfg"}])  # the config until edited
            self.assertEqual(ai.settings()["cmd"], "cfg")
            r = ai.save_presets({"presets": [{"name": " Big ", "cmd": "a", "args": "-c 8"}, {"cmd": "b"}]})
            self.assertEqual(r["toast"]["title"], "Saved 2 presets")
            self.assertEqual(ai.presets(), [{"name": "Big", "cmd": "a", "args": "-c 8"}, {"name": "", "cmd": "b", "args": ""}])
            self.assertEqual(ai.settings()["cmd"], "a")  # the first saved one is the default now
            ai.save({"cmd": "z", "args": ""})
            self.assertEqual(len(ai.presets()), 2)  # saving the command keeps the presets
            self.assertEqual(ai.save_presets({"presets": []})["toast"]["title"], "Saved 0 presets")
            self.assertEqual(ai.presets(), [])  # deleting all is a list too, not the config's

    def test_presets_rejected(self) -> None:
        for q in ({}, {"presets": "x"}, {"presets": [{"cmd": ""}]}, {"presets": [{"cmd": "a\nb"}]}, {"presets": [1]},
                  {"presets": [{"cmd": "a"}] * 51}):
            self.assertEqual(ai.save_presets(q)["toast"]["kind"], "err", q)
        self.assertFalse(self.file.exists())

    def test_status_labels(self) -> None:
        ai.save_presets({"presets": [{"name": "Mine", "cmd": "a"}, {"cmd": "llama-server", "args": "-hf o/M-GGUF:Q4 -c 8192"}]})
        with mock.patch.object(ai, "agent", return_value=core.AGENTS["pi"]), mock.patch.object(ai, "probe", return_value=("down", [])):
            d = ai.status({})
        self.assertEqual([p["label"] for p in d["presets"]], ["Mine", "M · Q4 · 8k context"])
        self.assertEqual(list(d["levels"]), list(ai.PI_LEVELS))
        self.assertEqual(set(d["pi"]), {"thinking", "level", "args"})

    def test_pi_options(self) -> None:
        with mock.patch.object(ai, "conf", return_value={"thinking": ["low", "nope"]}):
            self.assertEqual(ai.pi_options(), {"thinking": ["low"], "level": "", "args": ""})  # from [pi], unknown dropped
            r = ai.save_pi({"thinking": ["high", "low"], "level": "low", "args": "--a b"})
            self.assertEqual(r["toast"]["title"], "pi options saved")
            self.assertEqual(ai.pi_options(), {"thinking": ["low", "high"], "level": "low", "args": "--a b"})
            ai.save_pi({"thinking": [], "level": "", "args": ""})
            self.assertEqual(ai.pi_options()["thinking"], [])  # none: pi's own list, not [pi]'s
        for q in ({"thinking": ["nope"]}, {"thinking": "low"}, {"level": "x"}, {"args": "a\nb"}):
            self.assertEqual(ai.save_pi(q)["toast"]["kind"], "err", q)
        self.assertEqual(ai.save_pi({"args": "'open"})["toast"]["title"], "Bad arguments")


class Reset(Base):
    """reset() drops the saved command and arguments, not the presets or pi options."""

    def test_reset(self) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_text(json.dumps({"cmd": "x", "args": "y", "presets": [], "pi": {"level": "low"}}))
        self.assertEqual(ai.reset()["toast"]["title"], "Settings reset")
        self.assertEqual(json.loads(self.file.read_text()), {"presets": [], "pi": {"level": "low"}})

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

    def test_pi_options(self) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_text(json.dumps({"pi": {"thinking": ["high"], "level": "high", "args": "--x 'a b'"}}))
        with mock.patch.object(ai, "conf", return_value={"thinking": ["low"]}):  # saved wins over [pi]
            out = ai.agent_cmd("pi", ["pi", "-n", "t"])
        self.assertEqual(out[-6:], ["--x", "a b", "--thinking", "high", "-n", "t"])
        self.assertEqual([k for k, v in self.env(out)["model"]["thinkingLevelMap"].items() if v], ["high"])

    def test_pi_plain(self) -> None:
        with mock.patch.object(ai, "conf", return_value={}):
            m = self.env(ai.agent_cmd("pi", ["pi"]))
        self.assertIsNone(m["ctx"])
        self.assertEqual(m["model"], {})

    def test_pi_ext_exists(self) -> None:
        self.assertTrue(ai.PI_EXT.is_file())


class Mcp(unittest.TestCase):
    """mcp_servers: one entry per installed agent that lists MCP servers."""

    def agents(self, **res) -> dict:
        return {n: core.Agent(n, n.title(), lambda t, p: [], (n,), mcp=(lambda r=r: r)) for n, r in res.items()}

    def setUp(self) -> None:
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d)
        p = mock.patch.object(ai, "MCP_FILE", d / "mcp.json")
        p.start()
        self.addCleanup(p.stop)

    def data(self, ags: dict, have=("a", "b"), fresh: bool = True) -> dict:
        """The view's data once the background check is done."""
        with mock.patch.dict(ai.AGENTS, ags, clear=True), mock.patch.object(ai, "installed", side_effect=lambda c: c in have):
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
        self.assertEqual(d["agents"], [{"name": "a", "label": "A", "servers": fs}, {"name": "b", "label": "B", "servers": []}])  # c is not installed

    def test_kept_and_background(self) -> None:
        ags = self.agents(a=[])
        self.data(ags)
        calls = []
        ags["a"].mcp = lambda: calls.append(1) or []
        with mock.patch.dict(ai.AGENTS, ags, clear=True), mock.patch.object(ai, "installed", return_value=True):
            self.assertFalse(ai.mcp_servers()["checking"])  # fresh enough: the kept list, no new check
            self.assertEqual(calls, [])
        ai.MCP_FILE.unlink()
        gate = threading.Event()
        ags["a"].mcp = lambda: gate.wait(5) and []
        with mock.patch.dict(ai.AGENTS, ags, clear=True), mock.patch.object(ai, "installed", return_value=True):
            d = ai.mcp_servers()  # nothing kept: a check starts, the answer comes at once
            self.assertTrue(d["checking"])
            self.assertEqual(d["agents"], [{"name": "a", "label": "A"}])
            gate.set()
        self.data(ags)  # wait for it

    def test_dashboard(self) -> None:
        ags = self.agents(a=[], b="boom")
        for ag in ags.values():
            ag.tools = lambda s: []
        with mock.patch.object(ai, "setting", return_value=["b"]):
            d = self.data(ags)
        self.assertEqual(d["agents"], [{"name": "a", "label": "A", "dashboard": True, "servers": []},
                                       {"name": "b", "label": "B", "dashboard": False, "error": "boom"}])

    def test_error_and_none(self) -> None:
        self.assertEqual(self.data(self.agents(a="boom"))["agents"], [{"name": "a", "label": "A", "error": "boom"}])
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
