import contextlib
import http.client
import io
import json
import os
import runpy
import shutil
import socket
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from dash import core
from tests import CODE, WS


class Stop(Exception):
    pass


def ext(name: str, **attrs) -> types.SimpleNamespace:
    return types.SimpleNamespace(__name__=f"dash.ext.{name}", **attrs)


class MergeConfTest(unittest.TestCase):
    """merge, conf, enabled, local_host."""

    def test_merge_tables(self) -> None:
        a = {"x": {"a": 1, "b": 2}, "l": [1, 2], "s": 1}
        b = {"x": {"b": 3, "c": 4}, "l": [3], "n": 5}
        self.assertEqual(
            core.merge(a, b), {"x": {"a": 1, "b": 3, "c": 4}, "l": [3], "s": 1, "n": 5}
        )
        self.assertEqual(a["x"], {"a": 1, "b": 2})

    def test_merge_replaces_non_table(self) -> None:
        self.assertEqual(core.merge({"x": 1}, {"x": {"a": 1}}), {"x": {"a": 1}})
        self.assertEqual(core.merge({"x": {"a": 1}}, {"x": 2}), {"x": 2})

    def test_conf(self) -> None:
        with mock.patch.dict(core.CFG, {"foo": {"k": 1}}):
            self.assertEqual(core.conf("dash.ext.foo"), {"k": 1})
            self.assertEqual(core.conf("foo"), {"k": 1})
            self.assertEqual(core.conf("nope"), {})

    def test_enabled(self) -> None:
        with mock.patch.dict(core.CFG, {"extensions": ["a"]}):
            self.assertTrue(core.enabled("a"))
            self.assertFalse(core.enabled("b"))

    def test_local_host(self) -> None:
        for h in ("127.0.0.1", "127.0.0.1:8765", "localhost:1", "[::1]", "[::1]:80"):
            self.assertTrue(core.local_host(h), h)
        for h in ("evil.com", "127.0.0.1.evil.com", "", None, "localhost:x"):
            self.assertFalse(core.local_host(h), h)

    def test_defaults_loaded(self) -> None:
        self.assertIn("work", core.CFG["extensions"])
        self.assertEqual(core.PROJECTS, {"": WS})  # tests run in single mode
        self.assertEqual(core.CONFIGS, [core.TOOLS / "defaults.toml", core.CONFIG_DIR / "config.toml"])  # no project config


class SecretTest(unittest.TestCase):
    """is_secret and clean."""

    def test_secret_lines(self) -> None:
        for line in (
            "token: abcdef12",
            "PASSWORD=hunter22",
            "api-key = 123456",
            "my pat: abcdefg",
            "x aB3dEfGhIjKlMnOpQrStUv y",
            "0123456789abcdef0123456789abcdef",
            "use ghp_abcdefghij1234",
            "AKIAABCDEFGHIJKL",
        ):
            self.assertTrue(core.is_secret(line), line)

    def test_plain_lines(self) -> None:
        for line in (
            "plain text",
            "token: short",
            "see https://x.com/?token=abcdefghijk&AbCdEfGhIjKlMnOpQrStUv1",
            "abcdefghijklmnopqrstuvwxyz",
            "the password is in the vault",
        ):
            self.assertFalse(core.is_secret(line), line)

    def test_clean(self) -> None:
        self.assertEqual(core.clean("a\ntoken: abcdefgh\nb"), "a\nb")


class RunTest(unittest.TestCase):
    """run and cached."""

    def test_run_output(self) -> None:
        code, out = core.run(["sh", "-c", "echo out; echo err >&2; exit 3"])
        self.assertEqual((code, out), (3, "out\nerr"))

    def test_run_cwd_and_env(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            code, out = core.run(
                ["sh", "-c", "pwd; echo $GIT_TERMINAL_PROMPT"], Path(d)
            )
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines(), [os.path.realpath(d), "0"])

    def test_run_no_stdin(self) -> None:
        self.assertEqual(core.run(["cat"], timeout=5), (0, ""))

    def test_run_missing(self) -> None:
        code, out = core.run(["no-such-command-xyz"])
        self.assertEqual(code, 1)
        self.assertIn("no-such-command-xyz", out)

    def test_run_timeout(self) -> None:
        code, out = core.run(["sleep", "5"], timeout=0.2)
        self.assertEqual(code, 1)
        self.assertIn("timed out", out)

    def test_cached(self) -> None:
        calls = []
        fn = lambda: calls.append(1) or len(calls)
        with mock.patch.dict(core._cache, clear=True):
            self.assertEqual(core.cached("k", fn, False), 1)
            self.assertEqual(core.cached("k", fn, False), 1)
            self.assertEqual(core.cached("k", fn, True), 2)
            core._cache["k"] = (time.time() - core.CACHE_TTL - 1, 99)
            self.assertEqual(core.cached("k", fn, False), 3)


class TextTest(unittest.TestCase):
    """esc, toast, ago, inline."""

    def test_esc(self) -> None:
        self.assertEqual(core.esc("<a href='x'>&"), "&lt;a href=&#x27;x&#x27;&gt;&amp;")
        self.assertEqual(core.esc(5), "5")

    def test_toast(self) -> None:
        self.assertEqual(
            core.toast("err", "T"), {"toast": {"kind": "err", "title": "T", "body": ""}}
        )
        self.assertEqual(core.toast("info", "T", "b", term=3)["term"], 3)

    def test_ago(self) -> None:
        now = time.time()
        self.assertEqual(core.ago(now - 30), "just now")
        self.assertEqual(core.ago(now - 600), "10 min ago")
        self.assertEqual(core.ago(now - 7300), "2 h ago")

    def test_inline(self) -> None:
        with mock.patch.object(core, "EXTS", []):
            self.assertEqual(
                core.inline("a <b> [x](http://u) c"),
                'a &lt;b&gt; <a href="http://u" target=_blank>x</a> c',
            )
            self.assertEqual(core.inline("[x](javascript:alert`1`)"), "[x](javascript:alert`1`)".replace("`1`", "<code>1</code>"))
            self.assertEqual(core.inline("[x](DATA:text/html,hi)"), "[x](DATA:text/html,hi)")
            self.assertIn('href="/kb/a"', core.inline("[x](/kb/a)"))
            self.assertEqual(
                core.inline("`c` and **b**"), "<code>c</code> and <b>b</b>"
            )
            self.assertEqual(
                core.inline("go https://x.y/z now"),
                "go <a href='https://x.y/z' target=_blank>https://x.y/z</a> now",
            )
            self.assertEqual(
                core.inline('[t](http://u "title")'),
                '<a href="http://u" target=_blank>t</a>',
            )
            self.assertEqual(
                core.inline("(https://a.b)"),
                "(<a href='https://a.b' target=_blank>https://a.b</a>)",
            )


class RenderMdTest(unittest.TestCase):
    """render_md."""

    def setUp(self) -> None:
        p = mock.patch.object(core, "EXTS", [])
        p.start()
        self.addCleanup(p.stop)

    def md(self, text: str) -> str:
        return core.render_md(list(enumerate(text.splitlines())))

    def test_heading(self) -> None:
        self.assertEqual(
            self.md("# Title\n## Sub\n###### Six"), "<h4>Sub</h4><h6>Six</h6>"
        )

    def test_paragraph_and_blank(self) -> None:
        self.assertEqual(self.md("a\n\nb"), "<p>a</p><p>b</p>")

    def test_checks(self) -> None:
        out = self.md("- [ ] one\n* [x] two\n  - [X] three")
        self.assertEqual(
            out,
            "<ul><li class='chk'><label><input type=checkbox data-md-line=0> one</label></li>"
            "<li class='chk checked'><label><input type=checkbox data-md-line=1 checked> two</label></li>"
            "<li class='chk checked'><label><input type=checkbox data-md-line=2 checked> three</label></li></ul>",
        )

    def test_list(self) -> None:
        self.assertEqual(
            self.md("- a\n1. b\ntext"), "<ul><li>a</li><li>b</li></ul><p>text</p>"
        )

    def test_table(self) -> None:
        self.assertEqual(
            self.md("| a | b |\n|---|:-:|\n| 1 | 2 |"),
            "<table><tr><td>a</td><td>b</td></tr><tr><td>1</td><td>2</td></tr></table>",
        )

    def test_pre(self) -> None:
        self.assertEqual(
            self.md("```\n<x>\n# no\n```\nafter"),
            "<pre>&lt;x&gt;\n# no\n</pre><p>after</p>",
        )

    def test_unclosed_pre(self) -> None:
        self.assertEqual(self.md("```\nx"), "<pre>x\n</pre>")

    def test_secret(self) -> None:
        self.assertEqual(
            self.md("- a\ntoken: abcdefgh"),
            "<ul><li>a</li></ul><p class=meta>🔒 line hidden (looks like a secret)</p>",
        )
        self.assertEqual(
            self.md("```\ntoken: abcdefgh\n```"),
            "<pre>🔒 line hidden (looks like a secret)\n</pre>",
        )

    def test_line_numbers(self) -> None:
        self.assertIn("data-md-line=7", core.render_md([(7, "- [ ] x")]))

    def test_empty(self) -> None:
        self.assertEqual(core.render_md([]), "")


class TargetTest(unittest.TestCase):
    """target and the root target."""

    def test_root(self) -> None:
        t = core.target("root", "")
        self.assertEqual((t.cwd, t.title), (WS, WS.name))

    def test_unknown(self) -> None:
        with self.assertRaisesRegex(ValueError, "unknown kind: nope"):
            core.target("nope", "x")


class SourceDataTest(unittest.TestCase):
    """source_data and forget."""

    def setUp(self) -> None:
        self.calls = []
        for p in (
            mock.patch.dict(core._data_cache, clear=True),
            mock.patch.dict(core.SOURCES),
        ):
            p.start()
            self.addCleanup(p.stop)

    def add(self, fn=None, every: int = 15) -> None:
        fn = fn or (lambda o: self.calls.append(o) or {"n": len(self.calls)})
        core.SOURCES["t.x"] = core.Source(fn, every=every)

    def test_unknown(self) -> None:
        self.assertEqual(core.source_data("t.none"), {"error": "unknown source t.none"})

    def test_cache(self) -> None:
        self.add()
        self.assertEqual(core.source_data("t.x"), {"n": 1})
        self.assertEqual(core.source_data("t.x"), {"n": 1})
        self.assertFalse(self.calls[-1]["fresh"])
        self.assertEqual(core.source_data("t.x", fresh=True), {"n": 2})
        self.assertTrue(self.calls[-1]["fresh"])
        core.forget("t.x")
        self.assertEqual(core._data_cache, {})
        self.assertEqual(core.source_data("t.x"), {"n": 3})

    def test_cache_expires(self) -> None:
        self.add(every=1)
        core.source_data("t.x")
        core._data_cache["t.x"] = (time.time() - 2, {"old": 1})
        self.assertEqual(core.source_data("t.x"), {"n": 2})

    def test_error(self) -> None:
        self.add(fn=lambda o: 1 / 0)
        self.assertIn("ZeroDivisionError", core.source_data("t.x")["error"])

    def test_forget_only_that_source(self) -> None:
        core._data_cache["t.x"] = (0, {})
        core._data_cache["t.xy"] = (0, {})
        core.forget("t.x")
        self.assertEqual(list(core._data_cache), ["t.xy"])


class SettingsTest(unittest.TestCase):
    """setting, set_setting and agent."""

    def setUp(self) -> None:
        d = tempfile.mkdtemp(dir=WS)
        self.addCleanup(lambda: shutil.rmtree(d, ignore_errors=True))
        self.file = Path(d) / "sub" / "state.json"
        p = mock.patch.object(core, "STATE_FILE", self.file)
        p.start()
        self.addCleanup(p.stop)

    def test_missing(self) -> None:
        self.assertEqual(core.setting("a", 1), 1)

    def test_roundtrip(self) -> None:
        core.set_setting("a", [1])
        core.set_setting("b", "x")
        self.assertEqual(core.setting("a"), [1])
        self.assertEqual(json.loads(self.file.read_text()), {"a": [1], "b": "x"})

    def test_broken_file(self) -> None:
        self.file.parent.mkdir()
        self.file.write_text("{bad")
        self.assertIsNone(core.setting("a"))
        core.set_setting("a", 2)
        self.assertEqual(core.setting("a"), 2)

    def test_agent(self) -> None:
        self.assertEqual(core.agent().name, "claude")
        core.set_setting("agent", "second")
        self.assertEqual(core.agent().name, "second")
        core.set_setting("agent", "gone")
        with mock.patch.dict(core.CFG, {"agent": "second"}):
            self.assertEqual(core.agent().name, "second")
        with mock.patch.dict(core.CFG, {"agent": "nope"}):
            self.assertEqual(core.agent().name, "claude")

    def test_no_agents(self) -> None:
        with mock.patch.object(core, "AGENTS", {}):
            self.assertIsNone(core.agent())


class EventsTest(unittest.TestCase):
    """bump and notify."""

    def test_notify(self) -> None:
        v = core._state["version"]
        with mock.patch.object(core, "NOTICES", core.deque(maxlen=2)):
            core.notify("info", "T", "b")
            self.assertEqual(core.NOTICES[-1], (core._state["notes"], {"kind": "info", "title": "T", "body": "b"}))
            core.notify("info", "2")
            core.notify("info", "3")
            self.assertEqual(len(core.NOTICES), 2)  # old ones drop out
        self.assertEqual(core._state["version"], v + 3)


class ExtensionsTest(unittest.TestCase):
    """static_file, short, hook and load."""

    def test_static_vendor(self) -> None:
        self.assertEqual(
            core.static_file("xterm.js"), core.VENDOR / "xterm.js"
        )

    def test_static_config_wins(self) -> None:
        f = core.CONFIG_DIR / "xterm.css"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("x")
        self.addCleanup(f.unlink)
        self.assertEqual(core.static_file("xterm.css"), f)

    def test_static_unlisted(self) -> None:
        self.assertIsNone(core.static_file("xterm.js.missing"))
        self.assertIsNone(core.static_file("../dash/core.py"))
        with mock.patch.dict(core.STATIC, {"nofile.js": "text/javascript"}):
            self.assertIsNone(core.static_file("nofile.js"))

    def test_short(self) -> None:
        self.assertEqual(core.short(ext("abc")), "abc")

    def test_hook(self) -> None:
        a, b = ext("a", start=1), ext("b")
        with mock.patch.object(core, "EXTS", [a, b, ext("c", start=3)]):
            self.assertEqual(core.hook("start"), [1, 3])
            self.assertEqual(core.hook("none"), [])

    def test_loaded(self) -> None:
        self.assertEqual([core.short(m) for m in core.EXTS], core.CFG["extensions"])
        self.assertIn("/data", core.GET)

    def test_load(self) -> None:
        with (
            mock.patch.object(core, "EXTS", []),
            mock.patch.object(core, "GET", {}),
            mock.patch.object(core, "POST", {}),
            mock.patch.object(core, "TARGETS", {}),
            mock.patch.object(core, "STATIC", {}),
            mock.patch.object(core, "AGENTS", {}),
            mock.patch.object(core, "SOURCES", {}),
            mock.patch.dict(core.CFG, {"extensions": ["claude", "links"]}),
        ):
            core.load()
            self.assertEqual(
                [core.short(m) for m in core.EXTS], ["claude", "links"]
            )
            self.assertEqual(list(core.AGENTS), ["claude"])
            self.assertIn("/data", core.GET)
            self.assertIn("links.links", core.SOURCES)


class ReloadTest(unittest.TestCase):
    """code files, build, check_code, selfcheck, exec_self, restore, reload, version, update, watch_self."""

    def test_code_files(self) -> None:
        files = core.code_files()
        self.assertEqual(files[0], CODE / "dashboard.py")
        self.assertIn(CODE / "dash" / "core.py", files)
        self.assertIn(core.CONFIG_DIR / "config.toml", files)
        self.assertNotIn(WS / ".dashboard" / "config.toml", files)

    def test_build(self) -> None:
        self.assertEqual(
            float(core.build()),
            max(p.stat().st_mtime for p in core.code_files() if p.exists()),
        )

    def test_check_code(self) -> None:
        with mock.patch.object(
            core, "run", return_value=(1, "x" * 2500 + "end")
        ) as run:
            self.assertEqual(core.check_code(), ("x" * 2500 + "end")[-2000:])
        self.assertIn("m.selfcheck()", run.call_args[0][0][2])
        with mock.patch.object(core, "run", return_value=(0, "ok")):
            self.assertIsNone(core.check_code())

    def test_selfcheck(self) -> None:
        checks = []
        with (
            mock.patch.object(core, "EXTS", [ext("x", check=lambda: checks.append(1))]),
            mock.patch.object(core, "version", return_value=""),
        ):
            core.selfcheck()
        self.assertEqual(checks, [1])

    def test_exec_and_restore(self) -> None:
        stopped = []
        token = core.TOKEN
        self.addCleanup(setattr, core, "TOKEN", token)
        with (
            mock.patch.object(core, "EXTS", [ext("fake", stop=lambda: stopped.append(1)), ext("plain")]),
            mock.patch.object(core.os, "execv") as execv,
            mock.patch.dict(os.environ),
        ):
            core.exec_self()
            self.assertEqual((stopped, os.environ[core.TOKEN_ENV]), ([1], token))
            execv.assert_called_once()
            core.TOKEN = "other"
            core.restore()
            self.assertNotIn(core.TOKEN_ENV, os.environ)
        self.assertEqual(core.TOKEN, token)

    def test_restore_none(self) -> None:
        token = core.TOKEN
        core.restore()
        self.assertEqual(core.TOKEN, token)

    def test_reload_server(self) -> None:
        with mock.patch.object(core, "check_code", return_value="boom"):
            r = core.reload_server()
        self.assertEqual((r["toast"]["kind"], r["toast"]["body"]), ("err", "boom"))
        with (
            mock.patch.object(core, "check_code", return_value=None),
            mock.patch.object(core.threading, "Timer") as timer,
        ):
            r = core.reload_server()
        self.assertEqual(r["toast"]["kind"], "info")
        timer.assert_called_once_with(0.3, core.exec_self)
        timer.return_value.start.assert_called_once()

    def test_version(self) -> None:
        with mock.patch.object(
            core, "run", return_value=(0, "abc 2026-12-08\n")
        ) as run:
            self.assertEqual(core.version(), "abc 2026-12-08")
        self.assertEqual(run.call_args[0][1], CODE)
        with mock.patch.object(core, "run", return_value=(128, "fatal")):
            self.assertEqual(core.version(), "")

    def test_update(self) -> None:
        up = (0, "origin/main")
        with mock.patch.object(core, "run", side_effect=[(0, "a 1"), up, (0, ""), (1, "fatal: Not possible to fast-forward, aborting.")]):
            t = core.update()["toast"]
        self.assertEqual((t["kind"], t["title"]), ("err", "Update failed"))
        self.assertIn("cannot fast-forward", t["body"])
        self.assertIn("Not possible to fast-forward", t["body"])  # git's own words stay under it
        with mock.patch.object(core, "run", side_effect=[(0, "a 1"), up, (0, ""), (0, ""), (0, "a 1")]):
            r = core.update()
        self.assertEqual(r["toast"]["title"], "Up to date")
        self.assertNotIn("restart", r)
        with mock.patch.object(core, "run", side_effect=[(0, "a 1"), up, (0, ""), (0, ""), (0, "b 2")]), mock.patch.object(core, "build", side_effect=["1", "1"]):
            r = core.update()
        self.assertEqual(r["toast"]["title"], "Updated")
        self.assertIn("a 1 → b 2", r["toast"]["body"])
        self.assertFalse(r["restart"])  # only web/ files changed: the page reloads by itself
        with mock.patch.object(core, "run", side_effect=[(0, "a 1"), up, (0, ""), (0, ""), (0, "b 2")]), mock.patch.object(core, "build", side_effect=["1", "2"]):
            self.assertTrue(core.update()["restart"])

    def test_update_fetches_one_branch(self) -> None:
        with mock.patch.object(core, "run", side_effect=[(0, "fork/dev"), (0, "")]) as run:
            self.assertEqual(core.fetch_code(), "")
        argv = run.call_args[0][0]
        self.assertIn("fetch", argv)
        self.assertEqual(argv[-2:], ["fork", "+refs/heads/dev:refs/remotes/fork/dev"])
        self.assertIn("--no-tags", argv)

    def test_update_says_why_in_plain_words(self) -> None:
        for out, word in [
            ("error: Your local changes to the following files would be overwritten by merge:\n\tdash/core.py", "Local changes"),
            ("fatal: no upstream configured for branch 'main'", "follows no remote"),
            ("fatal: Unable to create '.git/index.lock': File exists.", "Another git"),
            ("fatal: unable to access 'https://github.com/x/': Could not resolve host: github.com", "cannot be reached"),
            ("fatal: could not read Username for 'https://github.com'", "login"),
        ]:
            self.assertIn(word, core.git_why(out), out)
        self.assertEqual(core.git_why("odd"), "odd")
        self.assertEqual(core.git_why(""), "git failed")

    def test_update_runs_one_at_a_time(self) -> None:
        with core.GIT_LOCK, mock.patch.object(core, "run") as run:
            self.assertEqual(core.update()["toast"]["kind"], "err")
            self.assertIn("error", core.update_check())
        run.assert_not_called()

    def test_watch_self(self) -> None:
        notes = []

        def stop() -> None:
            notes.append(core.WEB)  # the web/ change was taken without a restart
            raise Stop

        with (
            mock.patch.object(core, "build", side_effect=list("aabcccdd")),
            mock.patch.object(core, "web_build", side_effect=["w1"] + ["w2"] * 9),
            mock.patch.object(core, "WEB", "w0"),
            mock.patch.object(core.time, "sleep"),
            mock.patch.object(core, "check_code", side_effect=["err", None]),
            mock.patch.object(
                core, "notify", side_effect=lambda k, t, b="": notes.append((k, b))
            ),
            mock.patch.object(core, "exec_self", side_effect=stop),
            self.assertRaises(Stop),
        ):
            core.watch_self()
        self.assertEqual(notes, [("err", "err"), ("info", "Terminals are kept."), "w2"])


class HttpTest(unittest.TestCase):
    """Handler over a real socket."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.srv = core.Server(("127.0.0.1", 0), core.Handler)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.srv.shutdown()
        cls.srv.server_close()

    def req(
        self,
        method: str,
        path: str,
        body: object = None,
        host: str = "127.0.0.1",
        token: str | None = None,
        **headers,
    ):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        h = {"Host": host, **headers}
        if token is not None:
            h["X-Token"] = token
        data = (
            None
            if body is None
            else (body if isinstance(body, bytes) else json.dumps(body).encode())
        )
        c.request(method, path, data, h)
        r = c.getresponse()
        out = r.status, r.getheader("Content-Type"), r.read()
        c.close()
        return out

    def test_bad_host(self) -> None:
        self.assertEqual(self.req("GET", "/", host="evil.com")[0], 403)
        self.assertEqual(
            self.req("POST", "/x", {}, host="evil.com", token=core.TOKEN)[0], 403
        )

    def test_page(self) -> None:
        with mock.patch("dash.page.shell_html", return_value="page") as sh:
            self.assertEqual(self.req("GET", "/")[2], b"page")
            self.assertEqual(self.req("GET", "/?x=1")[2], b"page")
            self.assertEqual(self.req("GET", "/lite")[0], 404)
        self.assertEqual(sh.call_count, 2)

    def test_routes(self) -> None:
        routes = {
            "/t/json": lambda q: {"q": q},
            "/t/raw": lambda q: (b"RAW", "text/plain"),
        }
        with mock.patch.dict(core.GET, routes):
            s, ct, body = self.req("GET", "/t/json?a=1&a=2&b=x")
            self.assertEqual(
                (s, ct, json.loads(body)),
                (200, "application/json", {"q": {"a": ["1", "2"], "b": ["x"]}}),
            )
            self.assertEqual(self.req("GET", "/t/raw")[1:], ("text/plain", b"RAW"))

    def test_static(self) -> None:
        s, ct, body = self.req("GET", "/vendor/xterm.css")
        self.assertEqual((s, ct), (200, "text/css"))
        self.assertEqual(body, (core.VENDOR / "xterm.css").read_bytes())
        self.assertEqual(self.req("GET", "/vendor/../dashboard.py")[0], 404)
        self.assertEqual(self.req("GET", "/nope")[0], 404)

    def test_events_token(self) -> None:
        self.assertEqual(self.req("GET", "/events?token=bad")[0], 404)
        self.assertEqual(self.req("GET", "/events")[0], 404)

    def test_events(self) -> None:
        with mock.patch.object(
            core, "EXTS", [ext("x", sse=lambda client: [("tick", {"n": 1})])]
        ):
            s = socket.create_connection(("127.0.0.1", self.port), timeout=5)
            s.sendall(
                f"GET /events?token={core.TOKEN} HTTP/1.1\r\nHost: localhost\r\n\r\n".encode()
            )
            f = s.makefile("rb")
            buf = b""
            while b"event: tick" not in buf:
                buf += f.readline()
            self.assertIn(b"text/event-stream", buf)
            self.assertIn(
                b"event: hello\ndata: " + json.dumps({"build": core.BUILD, "web": core.WEB}).encode(),
                buf,
            )
            core.notify("info", "hi")
            buf = b""
            while b"event: notice" not in buf:
                buf += f.readline()
            self.assertIn(b'"title": "hi"', f.readline())
            with mock.patch.object(core, "WEB", "new"):  # a web/ change: hello again, so the page reloads
                with core.COND:
                    core.bump()
                buf = b""
                while b"event: hello" not in buf:
                    buf += f.readline()
                self.assertIn(b'"web": "new"', f.readline())
            f.close()
            s.close()
            core.notify("info", "after close")  # the stream ends on the broken pipe
            time.sleep(0.2)

    def test_events_ping(self) -> None:
        h = core.Handler.__new__(core.Handler)
        h.send_response = h.send_header = h.end_headers = lambda *a: None
        writes = []

        class W:
            def write(self, b: bytes) -> None:
                writes.append(b)
                if len(writes) == 3:
                    raise BrokenPipeError

            def flush(self) -> None:
                pass

        h.wfile = W()
        with (
            mock.patch.object(core, "EXTS", []),
            mock.patch.object(core.COND, "wait_for"),
        ):
            h.events()
        self.assertTrue(writes[0].startswith(b"event: hello"))
        self.assertTrue(writes[1].startswith(b"event: projects\ndata: "))  # the project list, once
        self.assertEqual(writes[2], b": ping\n\n")

    def test_post_token(self) -> None:
        self.assertEqual(self.req("POST", "/pull", {})[0], 403)
        self.assertEqual(self.req("POST", "/pull", {}, token="bad")[0], 403)

    def test_post(self) -> None:
        with mock.patch.dict(
            core.POST,
            {"/t/echo": lambda q: {"got": q}, "/t/bad": lambda q: q["missing"]},
        ):
            s, ct, body = self.req("POST", "/t/echo", {"a": 1}, token=core.TOKEN)
            self.assertEqual(
                (s, ct, json.loads(body)), (200, "application/json", {"got": {"a": 1}})
            )
            self.assertEqual(
                json.loads(self.req("POST", "/t/echo", token=core.TOKEN)[2]),
                {"got": {}},
            )
            r = json.loads(self.req("POST", "/t/bad", {}, token=core.TOKEN)[2])
            self.assertEqual(r["toast"]["kind"], "err")
            r = json.loads(self.req("POST", "/t/echo", b"{bad", token=core.TOKEN)[2])
            self.assertEqual(r["toast"]["title"], "request failed")
        self.assertEqual(self.req("POST", "/nope", {}, token=core.TOKEN)[0], 404)

    def test_post_reload_update(self) -> None:
        with (
            mock.patch.object(core, "reload_server", return_value={"r": 1}),
            mock.patch.object(core, "update", return_value={"u": 1}),
        ):
            self.assertEqual(
                json.loads(self.req("POST", "/reload", {}, token=core.TOKEN)[2]),
                {"r": 1},
            )
            self.assertEqual(
                json.loads(self.req("POST", "/update", {}, token=core.TOKEN)[2]),
                {"u": 1},
            )

    def test_handle_error(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            for e in (ValueError("x"), ConnectionResetError()):
                try:
                    raise e
                except (ValueError, ConnectionResetError):
                    self.srv.handle_error(None, None)
        self.assertEqual(out.getvalue(), "request failed: ValueError('x')\n")


class MainTest(unittest.TestCase):
    """main and dashboard.py."""

    def test_main(self) -> None:
        ran = []
        started = threading.Event()
        mod = ext("a", start=lambda: ran.append("start"), THREADS=[started.set])
        out = io.StringIO()
        with (
            mock.patch.object(core, "EXTS", [mod]),
            mock.patch.object(core, "restore") as restore,
            mock.patch.object(core.signal, "signal") as sig,
            mock.patch("dash.projects.start", side_effect=lambda f: ran.append("projects")) as ps,
            mock.patch.object(core, "watch_self"),
            mock.patch.object(core, "Server") as srv,
            contextlib.redirect_stdout(out),
        ):
            srv.return_value.serve_forever.side_effect = KeyboardInterrupt
            core.main()
        restore.assert_called_once()
        self.assertEqual(sig.call_args[0][0], core.signal.SIGTERM)
        with self.assertRaises(SystemExit) as e:  # SIGTERM, like Ctrl+C, keeps the tabs: just exit
            sig.call_args[0][1](15, None)
        self.assertEqual(e.exception.code, 0)
        ps.assert_called_once_with(core.FOLDER)
        srv.assert_called_once_with(("127.0.0.1", core.PORT), core.Handler)
        self.assertTrue(started.wait(2))
        self.assertEqual(ran, ["projects", "start"])  # projects open before the extensions start
        self.assertIn(f"http://127.0.0.1:{core.PORT}", out.getvalue())
        self.assertIn("stopped; tabs keep running", out.getvalue())

    def test_dashboard_import(self) -> None:
        with mock.patch.object(core, "load") as load:
            g = runpy.run_path(str(CODE / "dashboard.py"), run_name="dashmod")
        load.assert_called_once()
        self.assertIs(g["selfcheck"], core.selfcheck)

    def test_dashboard_main(self) -> None:
        with mock.patch.object(core, "load"), mock.patch.object(core, "main") as main:
            runpy.run_path(str(CODE / "dashboard.py"), run_name="__main__")
        main.assert_called_once()

    def test_dashboard_mcp(self) -> None:
        with (
            mock.patch("sys.argv", ["dashboard.py", "--mcp", str(WS)]),
            mock.patch("dash.mcp.serve") as serve,
            mock.patch.object(core, "single") as single,
            mock.patch.object(core, "load") as load,
            self.assertRaises(SystemExit),
        ):
            runpy.run_path(str(CODE / "dashboard.py"), run_name="__main__")
        single.assert_called_once_with(str(WS))  # one project, plain paths
        serve.assert_called_once()
        load.assert_not_called()
        with (
            mock.patch("sys.argv", ["dashboard.py", "--mcp"]),
            self.assertRaisesRegex(SystemExit, "usage"),
        ):
            runpy.run_path(str(CODE / "dashboard.py"), run_name="__main__")


if __name__ == "__main__":
    unittest.main()
