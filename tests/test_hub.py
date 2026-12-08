import http.client
import json
import os
import shutil
import signal
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from dash import hub
from tests import HOME, TMP


class Base(unittest.TestCase):
    """A temp list file and logs folder per test."""

    def setUp(self) -> None:
        self.dir = TMP / "hub"
        self.dir.mkdir(exist_ok=True)
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        for p in (
            mock.patch.object(hub, "CONFIG", self.dir / "cfg"),
            mock.patch.object(hub, "LIST", self.dir / "cfg" / "workspaces.json"),
            mock.patch.object(hub, "LOGS", self.dir / "logs"),
        ):
            p.start()
            self.addCleanup(p.stop)

    def folder(self, name: str, conf: str = "") -> str:
        p = self.dir / name
        (p / ".dashboard").mkdir(parents=True, exist_ok=True)
        if conf:
            (p / ".dashboard" / "config.toml").write_text(conf)
        return str(p)

    def write(self, ws: list[dict]) -> None:
        hub.CONFIG.mkdir(parents=True, exist_ok=True)
        hub.save(ws)


class Paths(unittest.TestCase):
    """Default files are in the test home."""

    def test_paths(self) -> None:
        self.assertEqual(hub.LIST, HOME / ".config" / "dashboard" / "workspaces.json")
        self.assertEqual(hub.LOGS, HOME / ".local" / "state" / "dashboard")
        self.assertTrue(hub.DASHBOARD.is_file())


class LoadSave(Base):
    """load() and save() round-trip the list."""

    def test_missing(self) -> None:
        self.assertEqual(hub.load(), [])

    def test_bad(self) -> None:
        hub.CONFIG.mkdir(parents=True)
        hub.LIST.write_text("{}")
        self.assertEqual(hub.load(), [])
        hub.LIST.write_text("nope")
        self.assertEqual(hub.load(), [])

    def test_round_trip(self) -> None:
        self.write([{"path": "/a", "port": 1}])
        self.assertEqual(hub.load(), [{"path": "/a", "port": 1}])
        self.assertTrue(hub.LIST.read_text().endswith("\n"))

    def test_locked(self) -> None:
        with hub.locked():
            self.assertTrue(hub.LIST.with_suffix(".lock").exists())


class Name(Base):
    """name() reads the workspace config."""

    def test_config_name(self) -> None:
        self.assertEqual(hub.name(self.folder("a", 'name = "Nice"\n')), "Nice")

    def test_folder_name(self) -> None:
        self.assertEqual(hub.name(self.folder("plain")), "plain")
        self.assertEqual(hub.name(self.folder("empty", 'name = ""\n')), "empty")
        self.assertEqual(hub.name(self.folder("bad", "name = \n")), "bad")
        self.assertEqual(hub.name("/no/such/dir"), "dir")


class Slugs(unittest.TestCase):
    """slugs() makes unique URL names."""

    def test_slugs(self) -> None:
        ws = [
            {"path": p}
            for p in (
                "/x/My Proj",
                "/y/my-proj",
                "/z/workspaces",
                "/w/!!!",
                "/v/my_proj",
                "/u/whoami",
            )
        ]
        self.assertEqual(
            hub.slugs(ws),
            {
                "/x/My Proj": "my-proj",
                "/y/my-proj": "my-proj-2",
                "/z/workspaces": "workspaces-2",
                "/w/!!!": "ws",
                "/v/my_proj": "my-proj-3",
                "/u/whoami": "whoami-2",
            },
        )


class Whoami(unittest.TestCase):
    """whoami() asks a port what serves it."""

    def test_nothing(self) -> None:
        self.assertIsNone(hub.whoami(1))

    def test_answers(self) -> None:
        srv = Backend.start(self, "/w")
        self.assertEqual(hub.whoami(srv.server_port)["root"], "/w")

    def test_bad_json(self) -> None:
        srv = Backend.start(self, "/w", raw=b"nope")
        self.assertIsNone(hub.whoami(srv.server_port))


class Backend(BaseHTTPRequestHandler):
    """A stand-in workspace server: /whoami, and echoes other requests."""

    root = ""
    raw = b""

    @staticmethod
    def start(
        case: unittest.TestCase, root: str, raw: bytes = b""
    ) -> ThreadingHTTPServer:
        cls = type("B", (Backend,), {"root": root, "raw": raw})
        srv = ThreadingHTTPServer(("127.0.0.1", 0), cls)
        threading.Thread(target=srv.serve_forever, args=(0.01,), daemon=True).start()
        case.addCleanup(srv.server_close)
        case.addCleanup(srv.shutdown)
        return srv

    def reply(self, body: bytes, ctype: str = "application/json") -> None:
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Back", "1")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path == "/hop":
            self.send_response(200)
            self.send_header("Keep-Alive", "timeout=5")
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"ok")
        elif self.path == "/whoami":
            self.reply(self.raw or json.dumps({"root": self.root, "pid": 1}).encode())
        else:
            self.reply(
                json.dumps(
                    {
                        "path": self.path,
                        "host": self.headers["Host"],
                        "prefix": self.headers.get("X-Forwarded-Prefix"),
                        "conn": self.headers.get("Connection"),
                    }
                ).encode()
            )

    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.reply(json.dumps({"path": self.path, "body": body.decode()}).encode())

    def log_message(self, *a) -> None:
        pass


class Listing(Base):
    """listing() shows each workspace and whether it runs."""

    def test_empty(self) -> None:
        self.assertEqual(hub.listing(), [])

    def test_rows(self) -> None:
        a = self.folder("a", 'name = "A"\n')
        srv = Backend.start(self, a)
        b = str(HOME / "gone")
        self.write([{"path": a, "port": srv.server_port}, {"path": b, "port": 1}])
        rows = hub.GET["/workspaces"]({})
        self.assertEqual(
            rows[0],
            {
                "path": a,
                "short": a,
                "name": "A",
                "slug": "a",
                "port": srv.server_port,
                "running": True,
                "exists": True,
            },
        )
        self.assertEqual(rows[1]["short"], "~/gone")
        self.assertFalse(rows[1]["running"])
        self.assertFalse(rows[1]["exists"])

    def test_other_root_not_running(self) -> None:
        a = self.folder("a")
        srv = Backend.start(self, "/elsewhere")
        self.write([{"path": a, "port": srv.server_port}])
        self.assertFalse(hub.listing()[0]["running"])


class PortSpawn(Base):
    """port_free() and spawn()."""

    def test_port_free(self) -> None:
        srv = Backend.start(self, "/x")
        self.assertFalse(hub.port_free(srv.server_port))

    def test_spawn(self) -> None:
        with mock.patch("subprocess.run") as r:
            hub.spawn(["prog", "a b"], self.dir / "l.log", "/cwd")
        self.assertTrue(hub.LOGS.is_dir())
        cmd = r.call_args[0][0]
        self.assertEqual(cmd[:2], ["sh", "-c"])
        self.assertEqual(cmd[3:], [str(self.dir / "l.log"), "prog", "a b"])
        self.assertEqual(r.call_args.kwargs["cwd"], "/cwd")

    def test_spawn_real(self) -> None:
        log = self.dir / "out.log"
        hub.spawn([sys.executable, "-c", "print('hi')"], log, str(self.dir))
        for _ in range(100):
            if log.exists() and log.read_text().strip():
                break
            threading.Event().wait(0.05)
        self.assertEqual(log.read_text().strip(), "hi")


class Register(Base):
    """register() keeps one entry per path and per port."""

    def test_register(self) -> None:
        hub.register("/a", 1)
        hub.register("/a", 1)
        self.assertEqual(hub.load(), [{"path": "/a", "port": 1}])
        hub.register("/a", 2)
        self.assertEqual(hub.load(), [{"path": "/a", "port": 2}])
        hub.register("/b", 2)
        self.assertEqual(hub.load(), [{"path": "/b", "port": 2}])
        hub.register("/c", 3)
        self.assertEqual(len(hub.load()), 2)


class OpenWs(Base):
    """open_ws() adds a folder and starts its server."""

    def test_no_folder(self) -> None:
        r = hub.POST["/workspaces/open"]({"path": str(self.dir / "nope")})
        self.assertEqual(r["toast"]["title"], "No such folder")

    def test_already_running(self) -> None:
        a = self.folder("a")
        srv = Backend.start(self, a)
        self.write([{"path": a, "port": srv.server_port}])
        with mock.patch.object(hub, "spawn") as sp:
            r = hub.open_ws({"path": f" {a} "})
        self.assertEqual(r, {"port": srv.server_port, "slug": "a", "name": "a"})
        sp.assert_not_called()

    def test_expands_home(self) -> None:
        d = HOME / "proj"
        d.mkdir(exist_ok=True)
        self.addCleanup(shutil.rmtree, d)
        with (
            mock.patch.object(hub, "whoami", return_value=None),
            mock.patch.object(hub, "spawn"),
            mock.patch("time.sleep"),
        ):
            hub.open_ws({"path": "~/proj"})
        self.assertEqual(hub.load()[0]["path"], str(d))

    def test_starts_new(self) -> None:
        a = self.folder("a")
        self.write([{"path": "/other", "port": hub.HUB_PORT + 1}])
        answers = iter([None, None, {"root": a}])
        with (
            mock.patch.object(hub, "whoami", side_effect=lambda p: next(answers)),
            mock.patch.object(hub, "port_free", return_value=True),
            mock.patch.object(hub, "spawn") as sp,
            mock.patch("time.sleep"),
        ):
            r = hub.open_ws({"path": a})
        self.assertEqual(r, {"port": hub.HUB_PORT + 2, "slug": "a", "name": "a"})
        cmd, log, cwd = sp.call_args[0]
        self.assertEqual(
            cmd, [sys.executable, str(hub.DASHBOARD), a, str(hub.HUB_PORT + 2)]
        )
        self.assertEqual(log, hub.LOGS / f"a-{hub.HUB_PORT + 2}.log")
        self.assertEqual(cwd, a)
        self.assertIn({"path": a, "port": hub.HUB_PORT + 2}, hub.load())

    def test_port_taken_gets_new(self) -> None:
        a = self.folder("a")
        self.write([{"path": a, "port": hub.HUB_PORT + 1}])
        free = {hub.HUB_PORT + 1: False, hub.HUB_PORT + 2: False}
        with (
            mock.patch.object(hub, "whoami", return_value=None),
            mock.patch.object(
                hub, "port_free", side_effect=lambda p: free.get(p, True)
            ),
            mock.patch.object(hub, "spawn"),
            mock.patch("time.sleep"),
        ):
            r = hub.open_ws({"path": a})
        self.assertEqual(r["toast"]["title"], "Dashboard did not start")
        self.assertEqual(hub.load(), [{"path": a, "port": hub.HUB_PORT + 3}])

    def test_keeps_free_port(self) -> None:
        a = self.folder("a")
        self.write([{"path": a, "port": 40000}])
        answers = iter([None, {"root": a}])
        with (
            mock.patch.object(hub, "whoami", side_effect=lambda p: next(answers)),
            mock.patch.object(hub, "port_free", return_value=True),
            mock.patch.object(hub, "spawn"),
            mock.patch("time.sleep"),
        ):
            self.assertEqual(hub.open_ws({"path": a})["port"], 40000)


class StopForget(Base):
    """stop_ws() signals the server; forget_ws() also drops it from the list."""

    def test_not_listed(self) -> None:
        self.assertEqual(hub.stop_ws({"path": "/x"})["toast"]["title"], "Not running")

    def test_not_running(self) -> None:
        self.write([{"path": "/x", "port": 1}])
        with mock.patch.object(hub, "whoami", return_value=None):
            self.assertEqual(
                hub.POST["/workspaces/stop"]({"path": "/x"})["toast"]["title"],
                "Not running",
            )

    def test_other_root(self) -> None:
        self.write([{"path": "/x", "port": 1}])
        with (
            mock.patch.object(hub, "whoami", return_value={"root": "/y", "pid": 5}),
            mock.patch("os.kill") as k,
        ):
            self.assertEqual(
                hub.stop_ws({"path": "/x"})["toast"]["title"], "Not running"
            )
        k.assert_not_called()

    def test_stops_other(self) -> None:
        a = self.folder("a", 'name = "A"\n')
        self.write([{"path": a, "port": 1}])
        with (
            mock.patch.object(hub, "whoami", return_value={"root": a, "pid": 999999}),
            mock.patch("os.kill") as k,
        ):
            r = hub.stop_ws({"path": a})
        k.assert_called_once_with(999999, signal.SIGTERM)
        self.assertEqual(r["toast"]["title"], "Stopped A")

    def test_stops_self_later(self) -> None:
        self.write([{"path": "/x", "port": 1}])
        with (
            mock.patch.object(
                hub, "whoami", return_value={"root": "/x", "pid": os.getpid()}
            ),
            mock.patch("os.kill") as k,
            mock.patch("threading.Timer") as t,
        ):
            hub.stop_ws({"path": "/x"})
        k.assert_not_called()
        t.assert_called_once_with(0.5, k, (os.getpid(), signal.SIGTERM))
        t.return_value.start.assert_called_once()

    def test_forget(self) -> None:
        self.write([{"path": "/x", "port": 1}, {"path": "/y", "port": 2}])
        with mock.patch.object(hub, "stop_ws") as st:
            r = hub.POST["/workspaces/forget"]({"path": "/x"})
        st.assert_called_once()
        self.assertEqual(r["toast"]["title"], "Removed x")
        self.assertEqual(hub.load(), [{"path": "/y", "port": 2}])


class HandlerTest(Base):
    """The hub server: page, list, token checks and forwarding to workspaces."""

    def setUp(self) -> None:
        super().setUp()
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), hub.Handler)
        threading.Thread(target=self.srv.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)

    def req(
        self, method: str, path: str, body: bytes | None = None, **headers: str
    ) -> http.client.HTTPResponse:
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_port, timeout=10)
        self.addCleanup(c.close)
        h = {"Host": f"127.0.0.1:{self.srv.server_port}"} | {
            k.replace("_", "-"): v for k, v in headers.items()
        }
        c.request(method, path, body, h)
        r = c.getresponse()
        r.data = r.read()
        return r

    def test_page(self) -> None:
        r = self.req("GET", "/")
        self.assertEqual(r.status, 200)
        self.assertIn(json.dumps(hub.TOKEN).encode(), r.data)
        self.assertNotIn(b"__TOKEN__", r.data)

    def test_whoami(self) -> None:
        self.assertEqual(
            json.loads(self.req("GET", "/whoami").data),
            {"hub": True, "pid": os.getpid()},
        )

    def test_list(self) -> None:
        self.assertEqual(json.loads(self.req("GET", "/workspaces?x=1").data), [])

    def test_404(self) -> None:
        self.assertEqual(self.req("GET", "/nope").status, 404)

    def test_foreign_host(self) -> None:
        self.assertEqual(self.req("GET", "/", Host="evil.com").status, 403)
        self.assertEqual(
            self.req("POST", "/workspaces/open", b"{}", Host="evil.com:80").status, 403
        )

    def test_local_hosts(self) -> None:
        self.assertEqual(self.req("GET", "/whoami", Host="localhost:1").status, 200)
        self.assertEqual(self.req("GET", "/whoami", Host="[::1]:8765").status, 200)
        self.assertEqual(self.req("GET", "/whoami", Host="127.0.0.1").status, 200)

    @unittest.expectedFailure
    def test_ipv6_host_without_port(self) -> None:
        # BUG: hub.py:286 rsplit(":") cuts "[::1]" to "[:"; core.local_host accepts it
        self.assertEqual(self.req("GET", "/whoami", Host="[::1]").status, 200)

    def test_post_token(self) -> None:
        self.assertEqual(self.req("POST", "/workspaces/open", b"{}").status, 403)
        self.assertEqual(
            self.req("POST", "/workspaces/open", b"{}", X_Token="bad").status, 403
        )
        self.assertEqual(
            self.req("POST", "/nope", b"{}", X_Token=hub.TOKEN).status, 403
        )

    def test_post_ok(self) -> None:
        r = self.req(
            "POST",
            "/workspaces/stop",
            json.dumps({"path": "/x"}).encode(),
            X_Token=hub.TOKEN,
        )
        self.assertEqual(json.loads(r.data)["toast"]["title"], "Not running")

    def test_post_errors(self) -> None:
        r = self.req(
            "POST", "/workspaces/stop", b"", X_Token=hub.TOKEN
        )  # no path: KeyError
        self.assertEqual(json.loads(r.data)["toast"]["title"], "request failed")
        r = self.req("POST", "/workspaces/stop", b"{bad", X_Token=hub.TOKEN)
        self.assertEqual(json.loads(r.data)["toast"]["kind"], "err")

    def backend(self) -> tuple[str, ThreadingHTTPServer]:
        a = self.folder("proj")
        b = Backend.start(self, a)
        self.write([{"path": a, "port": b.server_port}])
        return a, b

    def test_slug_redirect(self) -> None:
        self.backend()
        r = self.req("GET", "/proj")
        self.assertEqual(r.status, 301)
        self.assertEqual(r.getheader("Location"), "/proj/")

    def test_proxy_get(self) -> None:
        _, b = self.backend()
        r = self.req("GET", "/proj/api/x?y=1", Connection="keep-alive")
        self.assertEqual(r.status, 200)
        self.assertEqual(r.getheader("X-Back"), "1")
        self.assertEqual(r.getheader("Connection"), "close")
        d = json.loads(r.data)
        self.assertEqual(d["path"], "/api/x?y=1")
        self.assertEqual(d["host"], f"127.0.0.1:{b.server_port}")
        self.assertEqual(d["prefix"], "/proj")

    def test_proxy_drops_hop_headers(self) -> None:
        self.backend()
        r = self.req("GET", "/proj/hop")
        self.assertEqual((r.status, r.data), (200, b"ok"))
        self.assertIsNone(r.getheader("Keep-Alive"))

    def test_proxy_root(self) -> None:
        self.backend()
        self.assertEqual(json.loads(self.req("GET", "/proj/").data)["path"], "/")

    def test_proxy_post(self) -> None:
        self.backend()
        r = self.req("POST", "/proj/item/check", b'{"a": 1}', X_Token="ws-token")
        self.assertEqual(
            json.loads(r.data), {"path": "/item/check", "body": '{"a": 1}'}
        )

    def test_proxy_referer(self) -> None:
        self.backend()
        r = self.req(
            "GET",
            "/vendor/x.js",
            Referer=f"http://127.0.0.1:{self.srv.server_port}/proj/",
        )
        self.assertEqual(json.loads(r.data)["path"], "/vendor/x.js")

    def test_referer_not_for_reserved(self) -> None:
        self.backend()
        ref = f"http://127.0.0.1:{self.srv.server_port}/proj/"
        self.assertEqual(
            json.loads(self.req("GET", "/workspaces", Referer=ref).data)[0]["slug"],
            "proj",
        )
        self.assertIn(b"Dashboards", self.req("GET", "/", Referer=ref).data)

    def test_proxy_starts_server(self) -> None:
        a = self.folder("proj")
        b = Backend.start(self, a)
        self.write([{"path": a, "port": 1}])
        real = hub.whoami
        with (
            mock.patch.object(
                hub, "whoami", side_effect=lambda p: None if p == 1 else real(p)
            ),
            mock.patch.object(
                hub, "open_ws", return_value={"port": b.server_port}
            ) as o,
        ):
            r = self.req("GET", "/proj/x")
        o.assert_called_once_with({"path": a})
        self.assertEqual(json.loads(r.data)["path"], "/x")

    def test_proxy_start_fails(self) -> None:
        a = self.folder("proj")
        self.write([{"path": a, "port": 1}])
        with (
            mock.patch.object(hub, "whoami", return_value=None),
            mock.patch.object(
                hub,
                "open_ws",
                return_value={"toast": {"title": "Dashboard did not start"}},
            ),
        ):
            self.assertEqual(self.req("GET", "/proj/x").status, 502)

    def test_proxy_backend_gone(self) -> None:
        a = self.folder("proj")
        self.write([{"path": a, "port": 1}])
        with mock.patch.object(hub, "whoami", return_value={"root": a}), \
                self.assertRaises((http.client.HTTPException, ConnectionError)):
            self.req("GET", "/proj/x")


class Cli(unittest.TestCase):
    """cli() serves the hub."""

    def test_hub(self) -> None:
        with (
            mock.patch.object(hub, "ThreadingHTTPServer") as s,
            mock.patch("builtins.print") as p,
        ):
            hub.cli(["--hub"])
        s.assert_called_once_with(("127.0.0.1", hub.HUB_PORT), hub.Handler)
        s.return_value.serve_forever.assert_called_once()
        p.assert_called_once_with(f"http://127.0.0.1:{hub.HUB_PORT}")

    def test_other(self) -> None:
        with mock.patch.object(hub, "ThreadingHTTPServer") as s:
            hub.cli(["--x"])
        s.assert_not_called()


if __name__ == "__main__":
    unittest.main()
