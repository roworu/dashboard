import socket
import subprocess
import threading
import unittest
from unittest import mock

from dash.ext import ssh, terminals
from tests import HOME, TMP


class Base(unittest.TestCase):
    """A temp ssh dir with a config; state reset each test."""

    def setUp(self) -> None:
        self.dir = TMP / "ssh"
        self.dir.mkdir(exist_ok=True)
        self.cfg = self.dir / "config"
        for p in (
            mock.patch.object(ssh, "SSH_DIR", self.dir),
            mock.patch.dict(ssh.STATE, clear=True),
            mock.patch.dict(ssh.CHECK, {"thread": None}),
        ):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(
            lambda: [f.unlink() for f in self.dir.rglob("*") if f.is_file()]
        )
        # host_names() binds its default path at import: route calls without a path to our config
        real = ssh.host_names
        p = mock.patch.object(
            ssh,
            "host_names",
            side_effect=lambda path=None, seen=None: real(path or self.cfg, seen),
        )
        p.start()
        self.addCleanup(p.stop)
        self.real = real


class Paths(unittest.TestCase):
    """The default ssh dir is inside the test home."""

    def test_dir(self) -> None:
        self.assertEqual(ssh.SSH_DIR, HOME / ".ssh")


class HostNames(Base):
    """host_names() reads Host lines and Include files."""

    def test_missing(self) -> None:
        self.assertEqual(self.real(self.dir / "nope"), [])

    def test_hosts(self) -> None:
        self.cfg.write_text(
            "# comment\nHost a b  # trailing\n  HostName 1.2.3.4\nHost *.x !c d?\nhost=e\nHOST f\nHost a\n\nnot-a-line\n"
        )
        self.assertEqual(self.real(self.cfg), ["a", "b", "e", "f"])

    def test_include_relative_and_glob(self) -> None:
        (self.dir / "conf.d").mkdir(exist_ok=True)
        (self.dir / "conf.d" / "2").write_text("Host two\n")
        (self.dir / "conf.d" / "1").write_text("Host one\n")
        self.cfg.write_text("Include conf.d/*\nHost main\n")
        self.assertEqual(self.real(self.cfg), ["one", "two", "main"])

    def test_include_absolute_and_loop(self) -> None:
        other = self.dir / "other"
        other.write_text(f"Include {self.cfg}\nHost o\n")
        self.cfg.write_text(f"Include {other}\nHost m\n")
        self.assertEqual(self.real(self.cfg), ["o", "m"])

    def test_include_home(self) -> None:
        f = HOME / "inc_ssh"
        f.write_text("Host h\n")
        self.addCleanup(f.unlink)
        self.cfg.write_text("Include ~/inc_ssh\n")
        self.assertEqual(self.real(self.cfg), ["h"])


class Resolve(unittest.TestCase):
    """resolve() parses `ssh -G`."""

    def test_parse(self) -> None:
        out = "hostname 10.0.0.1\nport 2222\nproxyjump none\nuser me\nempty\n"
        with mock.patch("subprocess.run", return_value=mock.Mock(stdout=out)) as r:
            d = ssh.resolve("box")
        self.assertEqual(r.call_args[0][0], ["ssh", "-G", "box"])
        self.assertEqual(d, {"hostname": "10.0.0.1", "port": "2222", "user": "me"})

    def test_fail(self) -> None:
        with mock.patch(
            "subprocess.run", side_effect=subprocess.TimeoutExpired("ssh", 5)
        ):
            self.assertEqual(ssh.resolve("box"), {})
        with mock.patch("subprocess.run", side_effect=OSError()):
            self.assertEqual(ssh.resolve("box"), {})


class ConnectMs(unittest.TestCase):
    """connect_ms() times a TCP connect."""

    def test_open_port(self) -> None:
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen()
        self.addCleanup(srv.close)
        ms = ssh.connect_ms("127.0.0.1", srv.getsockname()[1])
        self.assertIsInstance(ms, float)
        self.assertGreaterEqual(ms, 0)

    def test_closed_port(self) -> None:
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        self.assertIsNone(ssh.connect_ms("127.0.0.1", port))

    def test_bad_host(self) -> None:
        with mock.patch("socket.getaddrinfo", side_effect=socket.gaierror()):
            self.assertIsNone(ssh.connect_ms("nope.invalid", 22))

    def test_no_time_left(self) -> None:
        addr = (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("127.0.0.1", 1))
        with (
            mock.patch("socket.getaddrinfo", return_value=[addr]),
            mock.patch("time.monotonic", side_effect=[0, 5]),
        ):
            self.assertIsNone(ssh.connect_ms("x", 22, 1))


class Probe(unittest.TestCase):
    """probe() checks a host unless it sits behind a jump host."""

    def test_up(self) -> None:
        with (
            mock.patch.object(
                ssh, "resolve", return_value={"hostname": "1.2.3.4", "port": "2200"}
            ),
            mock.patch.object(ssh, "connect_ms", return_value=12.6) as c,
        ):
            d = ssh.probe("a")
        c.assert_called_once_with("1.2.3.4", 2200)
        self.assertEqual(
            d, {"name": "a", "host": "1.2.3.4", "via": "", "up": True, "ms": 13}
        )

    def test_down(self) -> None:
        with (
            mock.patch.object(ssh, "resolve", return_value={}),
            mock.patch.object(ssh, "connect_ms", return_value=None) as c,
        ):
            d = ssh.probe("a")
        c.assert_called_once_with("a", 22)
        self.assertEqual(
            d, {"name": "a", "host": "a", "via": "", "up": False, "ms": None}
        )

    def test_jump(self) -> None:
        with (
            mock.patch.object(ssh, "resolve", return_value={"proxyjump": "bastion"}),
            mock.patch.object(ssh, "connect_ms") as c,
        ):
            d = ssh.probe("a")
        c.assert_not_called()
        self.assertEqual((d["via"], d["up"]), ("bastion", None))
        with mock.patch.object(ssh, "resolve", return_value={"proxycommand": "nc %h"}):
            self.assertEqual(ssh.probe("a")["via"], "nc %h")


class Check(Base):
    """check() and hosts() probe in the background."""

    def test_check_fills_state(self) -> None:
        self.cfg.write_text("Host a b\n")
        with mock.patch.object(
            ssh, "probe", side_effect=lambda n: {"name": n, "up": True}
        ):
            ssh.check().join(5)
        self.assertEqual(
            ssh.STATE, {"a": {"name": "a", "up": True}, "b": {"name": "b", "up": True}}
        )

    def test_no_hosts(self) -> None:
        ssh.check().join(5)
        self.assertEqual(ssh.STATE, {})

    def test_reuses_running(self) -> None:
        ev = threading.Event()
        th = threading.Thread(target=ev.wait, daemon=True)
        th.start()
        self.addCleanup(ev.set)
        ssh.CHECK["thread"] = th
        self.assertIs(ssh.check(), th)

    def test_hosts_pending(self) -> None:
        self.cfg.write_text("Host a b\n")
        ssh.STATE["a"] = {"name": "a", "up": True}
        d = ssh.hosts()
        self.assertEqual(
            d["hosts"],
            [
                {"name": "a", "up": True},
                {"name": "b", "host": "b", "via": "", "up": None, "pending": True},
            ],
        )
        self.assertFalse(d["busy"])

    def test_hosts_fresh(self) -> None:
        with mock.patch.object(ssh, "check") as c:
            ssh.GET["/ssh/hosts"]({"fresh": ["1"]})
            c.assert_called_once()
            ssh.GET["/ssh/hosts"]({})
            c.assert_called_once()

    def test_busy(self) -> None:
        ev = threading.Event()
        th = threading.Thread(target=ev.wait, daemon=True)
        th.start()
        self.addCleanup(ev.set)
        ssh.CHECK["thread"] = th
        self.assertTrue(ssh.hosts()["busy"])


class Known(Base):
    """known() and open_host() accept only config hosts."""

    def setUp(self) -> None:
        super().setUp()
        self.cfg.write_text("Host box\n")

    def test_known(self) -> None:
        self.assertEqual(ssh.known("box"), "box")
        with self.assertRaises(ValueError):
            ssh.known("-oProxyCommand=x")

    def test_open(self) -> None:
        with mock.patch.object(terminals, "spawn", return_value=7) as sp:
            self.assertEqual(ssh.POST["/ssh/open"]({"host": "box"}), {"term": 7})
        sp.assert_called_once_with(
            "box", ssh.ROOT, ["ssh", "box"], name="box", tag="ssh:box"
        )

    def test_open_unknown(self) -> None:
        with mock.patch.object(terminals, "spawn") as sp:
            self.assertEqual(ssh.open_host("evil")["toast"]["kind"], "err")
        sp.assert_not_called()


class Ping(Base):
    """ping() tries ICMP, then TCP."""

    def setUp(self) -> None:
        super().setUp()
        self.cfg.write_text("Host box\n")
        p = mock.patch.object(
            ssh, "resolve", return_value={"hostname": "10.1.1.1", "port": "2022"}
        )
        p.start()
        self.addCleanup(p.stop)

    def test_unknown(self) -> None:
        self.assertEqual(ssh.ping("x")["toast"]["kind"], "err")

    def test_icmp(self) -> None:
        out = "3 packets transmitted, 3 received, 0% packet loss\nrtt min/avg/max/mdev = 1.0/2.25/3.5/0.1 ms\n"
        with mock.patch("subprocess.run", return_value=mock.Mock(stdout=out)) as r:
            t = ssh.POST["/ssh/ping"]({"host": "box"})["toast"]
        self.assertEqual(r.call_args[0][0], ["ping", "-c", "3", "10.1.1.1"])
        self.assertEqual(t["kind"], "ok")
        self.assertEqual(t["title"], "box: 2.2 ms")
        self.assertEqual(
            t["body"], "ping 10.1.1.1: min 1.0 / avg 2.25 / max 3.5 ms, 0% lost"
        )

    def test_icmp_no_loss_line(self) -> None:
        with mock.patch(
            "subprocess.run", return_value=mock.Mock(stdout="round-trip = 1/2/3 ms")
        ):
            self.assertEqual(
                ssh.ping("box")["toast"]["body"],
                "ping 10.1.1.1: min 1 / avg 2 / max 3 ms",
            )

    def test_tcp(self) -> None:
        with (
            mock.patch("subprocess.run", side_effect=OSError()),
            mock.patch.object(ssh, "connect_ms", side_effect=[1.0, None, 3.0]) as c,
        ):
            t = ssh.ping("box")["toast"]
        c.assert_called_with("10.1.1.1", 2022, 3)
        self.assertEqual(t["title"], "box: 2.0 ms")
        self.assertIn("port 2022: 1.0 / 3.0 ms", t["body"])

    def test_nothing(self) -> None:
        with (
            mock.patch(
                "subprocess.run", side_effect=subprocess.TimeoutExpired("ping", 8)
            ),
            mock.patch.object(ssh, "connect_ms", return_value=None),
        ):
            t = ssh.ping("box")["toast"]
        self.assertEqual((t["kind"], t["title"]), ("warn", "box: no reply"))
        self.assertEqual(t["body"], "10.1.1.1:2022 answers neither ping nor TCP")

    def test_nothing_via(self) -> None:
        with (
            mock.patch.object(ssh, "resolve", return_value={"proxyjump": "bastion"}),
            mock.patch("subprocess.run", return_value=mock.Mock(stdout="")),
            mock.patch.object(ssh, "connect_ms", return_value=None),
        ):
            self.assertEqual(
                ssh.ping("box")["toast"]["body"],
                "box:22 answers neither ping nor TCP (reached via bastion)",
            )


if __name__ == "__main__":
    unittest.main()
