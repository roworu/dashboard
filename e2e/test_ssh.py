import json
import re
import socket
import sys
import uuid

from e2e import HOME, TMP, PageTest, expect, server, write

# Fake ssh: `ssh -G <host>` prints the options from hosts.json; `ssh <host>` is a tiny shell that echoes lines.
FAKE_SSH = """#!{py}
import json, sys
H = json.load(open({hosts!r}))
a = sys.argv[1:]
if a[:1] == ["-G"]:
    for k, v in H.get(a[1], {{}}).items():
        print(k, v)
    print("user none")
    sys.exit(0)
print("connected to " + a[-1], flush=True)
for line in sys.stdin:
    print("remote: " + line.strip(), flush=True)
"""
# Fake ping: an rtt line for hosts in ping.json, else no reply.
FAKE_PING = """#!{py}
import json, sys
P = json.load(open({ping!r}))
h = sys.argv[-1]
if h in P:
    print("3 packets transmitted, 3 received, %s%% packet loss" % P[h])
    print("rtt min/avg/max/mdev = 0.100/0.250/0.400/0.050 ms")
    sys.exit(0)
sys.exit(1)
"""


class SshTest(PageTest):
    """SSH hosts from ~/.ssh/config in the New tab menu: online, offline, via a jump host; ssh tabs and Ping."""

    def setUp(self) -> None:
        server()  # its start writes the default fakes
        tag = uuid.uuid4().hex[:6]
        self.up, self.down, self.jump, self.inc = (
            f"up{tag}",
            f"down{tag}",
            f"jump{tag}",
            f"inc{tag}",
        )
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen()
        self.addCleanup(self.listener.close)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            closed = s.getsockname()[1]
        d = TMP / f"ssh-{tag}"
        hosts = {
            self.up: {"hostname": "127.0.0.1", "port": self.listener.getsockname()[1]},
            self.down: {"hostname": "localhost", "port": closed},
            self.jump: {"hostname": "localhost", "port": closed, "proxyjump": "bastion"},
            self.inc: {"hostname": "127.0.0.1", "port": self.listener.getsockname()[1]},
        }
        write(d / "hosts.json", json.dumps(hosts))
        write(d / "ping.json", json.dumps({}))
        self.ping_file = d / "ping.json"
        self.fake(
            "ssh", FAKE_SSH.format(py=sys.executable, hosts=str(d / "hosts.json"))
        )
        self.fake("ping", FAKE_PING.format(py=sys.executable, ping=str(self.ping_file)))
        cfg = HOME / ".ssh" / "config"
        old = cfg.read_text() if cfg.exists() else None
        write(
            cfg,
            f"Include conf.d/*.conf\nHost {self.up} {self.down}  # two\nHost *\n  User x\nHost={self.jump}\nHost !neg pat?\n"
            f"Include {cfg}\n",
        )  # a loop: read once
        write(HOME / ".ssh" / "conf.d" / "a.conf", f"Host {self.inc}\n")
        self.addCleanup(lambda: write(cfg, old) if old is not None else cfg.unlink())
        self.addCleanup(lambda: (HOME / ".ssh" / "conf.d" / "a.conf").unlink())
        super().setUp()

    def open_menu(self):
        self.page.click("#tabs .newtab")
        self.page.locator("#tabmenu .ntitem", has_text="SSH host").click()
        m = self.page.locator("#tabmenu")
        expect(m.locator(".menu-h")).to_have_text("SSH hosts")
        return m

    def item(self, m, name: str):
        return m.locator(f".sshitem[data-a='{name}']")

    def test_hosts_and_states(self) -> None:
        m = self.open_menu()
        expect(m.locator(".sshitem")).to_have_count(4)
        expect(self.item(m, self.inc)).to_be_visible()  # from the Include file
        expect(self.item(m, self.up).locator(".meta")).to_have_text(
            re.compile(r"^\d+ ms$")
        )
        expect(self.item(m, self.up).locator(".wdot")).to_have_class("wdot on")
        expect(self.item(m, self.down).locator(".meta")).to_have_text("offline")
        expect(self.item(m, self.jump).locator(".meta")).to_have_text("via bastion")
        self.assertEqual(self.item(m, self.jump).evaluate("b => b.title || b.dataset.tip"), "localhost")
        self.page.keyboard.press("Escape")
        self.page.mouse.click(700, 500)
        m = self.open_menu()  # known states show at once the next time
        expect(self.item(m, self.down).locator(".meta")).to_have_text("offline")

    def open_tab(self, name: str) -> str:
        before = set(self.page.evaluate("Object.keys(terms)"))
        m = self.open_menu()
        self.item(m, name).click()
        self.page.wait_for_function(
            "n => Object.keys(terms).length > n", arg=len(before)
        )
        tid = next(
            i for i in self.page.evaluate("Object.keys(terms)") if i not in before
        )
        self.addCleanup(lambda: self.post("/term/close", {"id": int(tid)}))
        return tid

    def ping(self, tid: str) -> None:
        self.page.locator(f"#tabs .tab[data-id='{tid}']").click(button="right")
        self.page.locator("#tabmenu button", has_text="Ping").click()

    def test_tab_and_ping(self) -> None:
        tid = self.open_tab(self.up)
        tab = self.page.locator(f"#tabs .tab[data-id='{tid}']")
        expect(tab).to_have_attribute("data-kind", "ssh")
        expect(tab.locator(".sub")).to_have_text(f"ssh · {self.up}")
        self.page.wait_for_function(
            "id => { const b = terms[id].term.buffer.active; let s = ''; for (let i = 0; i < b.length; i++) s += b.getLine(i).translateToString(true); return s.includes('connected to'); }",
            arg=tid,
            timeout=15000,
        )
        self.ping_file.write_text(json.dumps({"127.0.0.1": "0"}))
        self.ping(tid)
        t = self.page.locator("#toasts .toast.ok").first
        expect(t).to_contain_text(f"{self.up}: 0.2 ms")
        expect(t).to_contain_text("min 0.100 / avg 0.250 / max 0.400 ms, 0% lost")

    def test_ping_tcp_fallback(self) -> None:
        tid = self.open_tab(self.up)
        self.ping(tid)  # no ping reply: TCP connect to the ssh port
        expect(self.page.locator("#toasts .toast.ok").first).to_contain_text(
            "no ping reply from 127.0.0.1; TCP connect to port"
        )

    def test_ping_no_reply(self) -> None:
        tid = self.open_tab(self.jump)
        self.ping(tid)
        t = self.page.locator("#toasts .toast.warn").first
        expect(t).to_contain_text(f"{self.jump}: no reply")
        expect(t).to_contain_text("(reached via bastion)")
        expect(self.page.locator("#toasts .toast.notice")).to_have_count(0)  # the "Pinging…" note goes away

    def test_unknown_host(self) -> None:
        # not in the menu, so only a stale page or a crafted request can ask; no ssh options sneak in
        for path in ("/ssh/open", "/ssh/ping"):
            r = self.post(path, {"host": "-oProxyCommand=x"})
            self.assertEqual(r["toast"]["kind"], "err")
            self.assertIn("not a host in ~/.ssh/config", r["toast"]["title"])


class NoSshTest(PageTest):
    """Without ssh installed, hosts show as offline and Ping still answers."""

    def setUp(self) -> None:
        server()
        self.name = "nossh" + uuid.uuid4().hex[:6]
        cfg = HOME / ".ssh" / "config"
        old = cfg.read_text() if cfg.exists() else None
        write(cfg, f"Host {self.name}\n")
        self.addCleanup(lambda: write(cfg, old) if old is not None else cfg.unlink())
        self.fake("ssh", "#!/bin/sh\nexit 127\n")
        self.fake("ping", "#!/bin/sh\nexit 1\n")
        super().setUp()

    def test_offline(self) -> None:
        self.page.click("#tabs .newtab")
        self.page.locator("#tabmenu .ntitem", has_text="SSH host").click()
        it = self.page.locator(f"#tabmenu .sshitem[data-a='{self.name}']")
        expect(it.locator(".meta")).to_have_text("offline")
