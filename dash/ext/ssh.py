"""SSH: "SSH host" in the New tab menu lists the hosts in ~/.ssh/config (and the files it includes) and which are online;
a host opens an ssh terminal tab. "Ping" in an ssh tab's right-click menu shows the latency. Needs `terminals`."""

import glob
import re
import socket
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dash.core import ROOT, toast
from dash.ext import terminals

SSH_DIR = Path.home() / ".ssh"
STATE: dict[str, dict] = {}  # host -> its last probe, filled in as each one answers
CHECK = {"thread": None}  # the running check, if any


def host_names(path: Path = SSH_DIR / "config", seen: set | None = None) -> list[str]:
    """Host aliases in an ssh config and its Include files, without patterns (*, ?, !)."""
    seen = set() if seen is None else seen
    if path in seen or not path.is_file():
        return []
    seen.add(path)
    names = []
    for line in path.read_text(errors="replace").splitlines():
        m = re.match(r"\s*(\w+)\s*(?:=|\s)\s*(.+)", line)
        if not m:
            continue
        key, rest = m[1].lower(), m[2].split("#")[0].split()
        if key == "include":
            for pat in rest:
                p = Path(pat).expanduser()
                for f in sorted(glob.glob(str(p if p.is_absolute() else SSH_DIR / p))):
                    names += host_names(Path(f), seen)
        elif key == "host":
            names += [h for h in rest if not re.search(r"[*?!]", h)]
    return list(dict.fromkeys(names))


def resolve(name: str) -> dict:
    """The options ssh would use for a host (`ssh -G`): hostname, port, proxyjump, ..."""
    try:
        out = subprocess.run(
            ["ssh", "-G", name], capture_output=True, text=True, timeout=5, check=False
        ).stdout
    except (OSError, subprocess.TimeoutExpired):
        return {}
    return {
        k: v
        for k, _, v in (line.partition(" ") for line in out.splitlines())
        if v and v != "none"
    }


def connect_ms(host: str, port: int, timeout: float = 1.5) -> float | None:
    """Milliseconds to open a TCP connection, None if it fails within timeout (one budget for all of the host's addresses)."""
    t = time.monotonic()
    try:
        addrs = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        return None
    for fam, kind, proto, _, addr in addrs:
        left = timeout - (time.monotonic() - t)
        if left <= 0:
            return None
        try:
            with socket.socket(fam, kind, proto) as s:
                s.settimeout(left)
                s.connect(addr)
            return (time.monotonic() - t) * 1000
        except OSError:
            continue
    return None


def probe(name: str) -> dict:
    """One host for the list: online if its ssh port answers. Hosts behind a jump host are not checked."""
    c = resolve(name)
    via = c.get("proxyjump") or c.get("proxycommand")
    ms = None if via else connect_ms(c.get("hostname", name), int(c.get("port", 22)))
    return {
        "name": name,
        "host": c.get("hostname", name),
        "via": via or "",
        "up": None if via else ms is not None,
        "ms": ms and round(ms),
    }


def check() -> threading.Thread:
    """Probe every host in the background, unless a check is running; each result is kept as soon as it is in."""
    def go(names: list[str]) -> None:
        with ThreadPoolExecutor(max(1, min(32, len(names)))) as pool:
            for name in names:
                pool.submit(lambda n: STATE.__setitem__(n, probe(n)), name)

    th = CHECK["thread"]
    if not (th and th.is_alive()):
        th = CHECK["thread"] = threading.Thread(target=go, args=(host_names(),), daemon=True)
        th.start()
    return th


def hosts(fresh: bool = False) -> dict:
    """Every host with what is known now (pending until its first probe answers), and whether a check still runs."""
    if fresh:
        check()
    th = CHECK["thread"]
    return {"hosts": [STATE.get(n) or {"name": n, "host": n, "via": "", "up": None, "pending": True} for n in host_names()],
            "busy": bool(th and th.is_alive())}


def known(name: str) -> str:
    """name if it is a host from the config (so no ssh options sneak in), else ValueError."""
    if name not in host_names():
        raise ValueError(f"not a host in ~/.ssh/config: {name}")
    return name


def open_host(name: str) -> dict:
    """Start an ssh tab to a host."""
    try:
        name = known(name)
    except ValueError as e:
        return toast("err", str(e))
    return {
        "term": terminals.spawn(name, ROOT, ["ssh", name], name=name, tag=f"ssh:{name}")
    }


def ping(name: str) -> dict:
    """Latency to a host: ICMP ping, else the time to connect to its ssh port."""
    try:
        name = known(name)
    except ValueError as e:
        return toast("err", str(e))
    c = resolve(name)
    host, port = c.get("hostname", name), int(c.get("port", 22))
    try:
        out = subprocess.run(
            ["ping", "-c", "3", host],
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
        ).stdout
    except (OSError, subprocess.TimeoutExpired):
        out = ""
    rtt, loss = (
        re.search(r"= ([\d.]+)/([\d.]+)/([\d.]+)", out),
        re.search(r"([\d.]+)% packet loss", out),
    )
    if rtt:
        return toast(
            "ok",
            f"{name}: {float(rtt[2]):.1f} ms",
            f"ping {host}: min {rtt[1]} / avg {rtt[2]} / max {rtt[3]} ms"
            + (f", {loss[1]}% lost" if loss else ""),
        )
    tcp = [ms for ms in (connect_ms(host, port, 3) for _ in range(3)) if ms is not None]
    if tcp:
        return toast(
            "ok",
            f"{name}: {sum(tcp) / len(tcp):.1f} ms",
            f"no ping reply from {host}; TCP connect to port {port}: "
            + " / ".join(f"{ms:.1f}" for ms in tcp)
            + " ms",
        )
    via = c.get("proxyjump") or c.get("proxycommand")
    return toast(
        "warn",
        f"{name}: no reply",
        f"{host}:{port} answers neither ping nor TCP"
        + (f" (reached via {via})" if via else ""),
    )


GET = {"/ssh/hosts": lambda q: hosts("fresh" in q)}  # the menu polls it while "busy" to draw hosts as they answer
POST = {
    "/ssh/open": lambda q: open_host(str(q.get("host", ""))),
    "/ssh/ping": lambda q: ping(str(q.get("host", ""))),
}
HELP = [["Ping an SSH tab's host", "right-click the tab", "right-click the tab"]]

CSS = """
.tab[data-kind=ssh] .ticon{color:#94a3b8}
#tabmenu .sshitem{display:flex;align-items:center;gap:8px;min-width:220px}#tabmenu .sshitem .meta{margin-left:auto;font-size:12px}
"""

JS = r"""
TAB_ICONS.ssh = 'M4 4h16v6H4zM4 14h16v6H4zM8 7h.01M8 17h.01';
let sshLast = null;
function sshItems(list) {
  if (!list) return '<p class=meta style="padding:6px 12px">checking hosts…</p>';
  if (!list.length) return '<p class=meta style="padding:6px 12px">no hosts in ~/.ssh/config</p>';
  return list.map(h => `<button class=sshitem data-a="${esc(h.name)}" title="${esc(h.host)}"><span class="wdot${h.up ? ' on' : ''}"></span>${esc(h.name)}`
    + `<span class=meta>${h.pending ? 'checking…' : h.via ? 'via ' + esc(h.via) : h.up ? h.ms + ' ms' : h.up === false ? 'offline' : ''}</span></button>`).join('');
}
function sshMenu() {  // the last known states at once, then each host as its fresh check answers
  const r = NEWTAB.getBoundingClientRect(), pick = h => post('/ssh/open', {host: h}).then(handle);
  const open = () => !$('#tabmenu').hidden && $('#tabmenu .menu-h')?.textContent === 'SSH hosts';
  const draw = () => menuAt(8, r.bottom + 4, '<div class=menu-h>SSH hosts</div>' + sshItems(sshLast), pick);
  draw();
  const poll = (fresh, wait) => setTimeout(() => fetch('/ssh/hosts' + (fresh ? '?fresh=1' : '')).then(x => x.json()).then(d => {
    const changed = JSON.stringify(d.hosts) !== JSON.stringify(sshLast);
    sshLast = d.hosts;
    if (!open()) return;
    if (changed) draw();
    if (d.busy) poll(false, 250);
  }).catch(() => {}), wait);
  poll(true, 0);
}
hooks.newtab.push(() => [{label: 'SSH host', sub: 'a host from ~/.ssh/config', icon: TAB_ICONS.ssh,
                          run: () => setTimeout(sshMenu)}]);  // after this click reaches the document, which closes menus
hooks.tabmenu.push(id => {
  const t = hooks.tabsets.term?.[id], h = t?.tag?.startsWith('ssh:') && t.tag.slice(4);
  return h ? [['ping', 'Ping', () => {
    const wait = toast({kind: 'notice', title: `Pinging ${h}…`});
    post('/ssh/ping', {host: h}).then(r => { wait.remove(); handle(r); });
  }]] : [];
});
"""
