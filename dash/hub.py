"""Hub: the shared list of workspace dashboards, starting and stopping their servers, and the hub page.

Each workspace runs its own server on its own fixed port, so each keeps its own browser settings. The list is
~/.config/dashboard/workspaces.json: {"workspaces": [{"path": ..., "port": ...}]}. Any server (hub or workspace)
can start and stop the others: a server reports its folder and pid at GET /whoami.
`run.sh` alone serves the hub page on HUB_PORT; folders are opened from the hub page."""

import fcntl
import json
import os
import secrets
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import tomllib

HUB_PORT = int(os.environ.get("DASHBOARD_HUB_PORT") or 8765)
CONFIG = (
    Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "dashboard"
)
LIST = CONFIG / "workspaces.json"
LOGS = (
    Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    / "dashboard"
)
DASHBOARD = Path(__file__).resolve().parent.parent / "dashboard.py"


@contextmanager
def locked():
    """Hold the list's lock file, so two servers do not write it at once."""
    CONFIG.mkdir(parents=True, exist_ok=True)
    with open(LIST.with_suffix(".lock"), "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def load() -> list[dict]:
    """Known workspaces: path and port."""
    try:
        return json.loads(LIST.read_text())["workspaces"]
    except (OSError, ValueError, KeyError):
        return []


def save(ws: list[dict]) -> None:
    """Write the list."""
    LIST.write_text(json.dumps({"workspaces": ws}, indent=2) + "\n")


def whoami(port: int) -> dict | None:
    """What serves the port: {"root", "pid"} for a workspace, {"hub": true, "pid"} for the hub; None if nothing does."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/whoami", timeout=1) as r:
            return json.loads(r.read())
    except (OSError, ValueError):
        return None


def name(path: str) -> str:
    """The workspace's `name` from its config, else the folder name."""
    try:
        return (
            tomllib.loads((Path(path) / ".dashboard" / "config.toml").read_text()).get(
                "name"
            )
            or Path(path).name
        )
    except (OSError, ValueError):
        return Path(path).name


def listing(_q: dict | None = None) -> list[dict]:
    """Known workspaces with name, port and whether their server runs."""
    ws = load()
    with ThreadPoolExecutor(max(len(ws), 1)) as ex:
        up = list(
            ex.map(lambda w: (whoami(w["port"]) or {}).get("root") == w["path"], ws)
        )
    home = str(Path.home())
    return [
        {
            "path": w["path"],
            "short": "~" + w["path"][len(home) :]
            if w["path"].startswith(home)
            else w["path"],
            "name": name(w["path"]),
            "port": w["port"],
            "running": r,
            "exists": Path(w["path"]).is_dir(),
        }
        for w, r in zip(ws, up)
    ]


def port_free(port: int) -> bool:
    """True if nothing listens on the port."""
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


def spawn(cmd: list[str], log: Path, cwd: str) -> None:
    """Start cmd in the background, detached from this process (nohup via sh, which exits at once)."""
    LOGS.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["sh", "-c", 'nohup "$@" >>"$0" 2>&1 </dev/null &', str(log), *cmd],
        cwd=cwd,
        check=False,
    )


def register(path: str, port: int) -> None:
    """Put a workspace server in the list with its port (also one started on its own), so every switcher shows it."""
    with locked():
        ws = load()
        if {"path": path, "port": port} in ws:
            return
        ws = [x for x in ws if x["path"] != path and x["port"] != port]  # its old port; a stale entry on this port
        save([*ws, {"path": path, "port": port}])


def open_ws(q: dict) -> dict:
    """Add a folder to the list if new and start its server if it is not running; returns its port."""
    path = str(Path(os.path.expanduser(q["path"].strip())).resolve())
    if not Path(path).is_dir():
        return {"toast": {"kind": "err", "title": "No such folder", "body": path}}
    with locked():
        ws = load()
        w = next((x for x in ws if x["path"] == path), None)
        if not w:
            w = {"path": path, "port": 0}
            ws.append(w)
        if (whoami(w["port"]) or {}).get("root") == path:
            return {"port": w["port"], "name": name(path)}
        if not w["port"] or not port_free(
            w["port"]
        ):  # a new one, or its port is taken by something else
            used = {x["port"] for x in ws}
            w["port"] = next(
                p
                for p in range(HUB_PORT + 1, HUB_PORT + 500)
                if p not in used and port_free(p)
            )
        save(ws)
    spawn(
        [sys.executable, str(DASHBOARD), path, str(w["port"])],
        LOGS / f"{Path(path).name}-{w['port']}.log",
        path,
    )
    for _ in range(60):  # loading the extensions takes a few seconds
        time.sleep(0.25)
        if (whoami(w["port"]) or {}).get("root") == path:
            return {"port": w["port"], "name": name(path)}
    return {
        "toast": {
            "kind": "err",
            "title": "Dashboard did not start",
            "body": f"See {LOGS}",
        }
    }


def stop_ws(q: dict) -> dict:
    """Stop a workspace's server. Its tmux tabs keep running and come back when it starts again."""
    w = next((x for x in load() if x["path"] == q["path"]), None)
    me = whoami(w["port"]) if w else None
    if not me or me.get("root") != q["path"]:
        return {"toast": {"kind": "info", "title": "Not running", "body": q["path"]}}
    if me["pid"] == os.getpid():  # stopping itself: answer first
        threading.Timer(0.5, os.kill, (me["pid"], signal.SIGTERM)).start()
    else:
        os.kill(me["pid"], signal.SIGTERM)
    return {
        "toast": {
            "kind": "ok",
            "title": f"Stopped {name(q['path'])}",
            "body": "Its tabs keep running in tmux.",
        }
    }


def forget_ws(q: dict) -> dict:
    """Stop a workspace's server and remove it from the list."""
    stop_ws(q)
    with locked():
        save([x for x in load() if x["path"] != q["path"]])
    return {"toast": {"kind": "ok", "title": f"Removed {name(q['path'])}"}}


GET = {"/workspaces": listing}
POST = {
    "/workspaces/open": open_ws,
    "/workspaces/stop": stop_ws,
    "/workspaces/forget": forget_ws,
}


# ---- the hub server: no workspace, only the list ----

TOKEN = secrets.token_urlsafe(16)
PAGE = """<!doctype html><html><head><meta charset=utf-8><title>Dashboards</title><style>
body{margin:0;font:14px system-ui,sans-serif;background:#f3f4f6;color:#0f172a}
header{background:#0f172a;color:#e2e8f0;height:48px;display:flex;align-items:center;padding:0 18px;font-weight:600;gap:10px}
header i{width:9px;height:9px;border-radius:50%;background:#22c55e;box-shadow:0 0 0 3px #22c55e33}
main{max-width:720px;margin:40px auto;padding:0 16px}
section{background:#fff;border:1px solid #e5e7eb;border-radius:12px;padding:18px 20px;margin-bottom:16px}
h2{font-size:15px;margin:0 0 12px}.meta{color:#64748b;font-size:12px}
.row{display:flex;align-items:center;gap:10px;padding:8px 6px;border-radius:8px;cursor:pointer}.row:hover{background:#f1f5f9}
.row .nm{flex:1;min-width:0}.row .nm div{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.dot{width:8px;height:8px;border-radius:50%;background:#cbd5e1;flex:none}.dot.on{background:#22c55e}
button{font:inherit;border:1px solid #e2e8f0;background:#fff;border-radius:7px;padding:4px 12px;cursor:pointer;color:inherit}button:hover{background:#f8fafc}
form{display:flex;gap:8px}input{flex:1;font:inherit;padding:6px 10px;border:1px solid #e2e8f0;border-radius:7px;background:inherit;color:inherit}
#msg{min-height:18px;margin-top:8px}
@media (prefers-color-scheme:dark){body{background:#0b1120;color:#e2e8f0}section{background:#131a2a;border-color:#243049}
.row:hover{background:#1c2639}button,input{background:#182133;border-color:#2b3954}button:hover{background:#1c2639}.dot{background:#475569}}
</style></head><body><header><i></i>Dashboards</header><main>
<section><h2>Open a folder</h2><form id=f><input id=p placeholder="~/Git/project" autofocus><button>Open</button></form><div id=msg class=meta></div></section>
<section><h2>Known workspaces</h2><div id=list>loading…</div></section></main><script>
const TOKEN = __TOKEN__, $ = s => document.querySelector(s);
const esc = s => { const d = document.createElement('div'); d.textContent = s; return d.innerHTML; };
const post = (p, b) => fetch(p, {method: 'POST', headers: {'X-Token': TOKEN, 'Content-Type': 'application/json'}, body: JSON.stringify(b)}).then(r => r.json());
async function open_(path) {
  $('#msg').textContent = 'starting ' + path + '…';
  const r = await post('/workspaces/open', {path});
  if (r.port) location.href = `http://${location.hostname}:${r.port}/`;
  else $('#msg').textContent = r.toast.title + ': ' + (r.toast.body || '');
}
async function act(a, path) { const r = await post('/workspaces/' + a, {path}); $('#msg').textContent = r.toast.title; load(); }
async function load() {
  const ws = await (await fetch('/workspaces')).json();
  $('#list').innerHTML = ws.length ? ws.map(w => `<div class=row data-p="${esc(w.path)}"><span class="dot ${w.running ? 'on' : ''}"></span>`
    + `<span class=nm><div><b>${esc(w.name)}</b></div><div class=meta>${esc(w.short)} · :${w.port}${w.exists ? '' : ' · folder missing'}</div></span>`
    + (w.running ? `<button data-a=stop>Stop</button>` : '') + `<button data-a=forget title="remove from the list">Remove</button></div>`).join('')
    : '<span class=meta>None yet. Open a folder above.</span>';
}
$('#list').onclick = e => {
  const row = e.target.closest('.row'); if (!row) return;
  const b = e.target.closest('button');
  if (b) act(b.dataset.a, row.dataset.p); else open_(row.dataset.p);
};
$('#f').onsubmit = e => { e.preventDefault(); if ($('#p').value.trim()) open_($('#p').value); };
load(); setInterval(load, 5000);
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def send(self, body: bytes, ctype: str = "application/json") -> None:
        """Send a complete 200 response."""
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def local(self) -> bool:
        """True if the Host header names this machine (blocks DNS rebinding); else answers 403."""
        if (self.headers.get("Host") or "").rsplit(":", 1)[0] in (
            "127.0.0.1",
            "localhost",
            "[::1]",
        ):
            return True
        self.send_error(403)
        return False

    def do_GET(self) -> None:
        """Hub page, the list, whoami."""
        if not self.local():
            return
        path = self.path.partition("?")[0]
        if path == "/":
            self.send(
                PAGE.replace("__TOKEN__", json.dumps(TOKEN)).encode(),
                "text/html; charset=utf-8",
            )
        elif path == "/whoami":
            self.send(json.dumps({"hub": True, "pid": os.getpid()}).encode())
        elif path in GET:
            self.send(json.dumps(GET[path]({})).encode())
        else:
            self.send_error(404)

    def do_POST(self) -> None:
        """Open, stop, forget; each needs the page token."""
        if not self.local():
            return
        if (
            not secrets.compare_digest(self.headers.get("X-Token", ""), TOKEN)
            or self.path not in POST
        ):
            self.send_error(403)
            return
        try:
            res = POST[self.path](
                json.loads(
                    self.rfile.read(int(self.headers.get("Content-Length") or 0))
                    or b"{}"
                )
            )
        except (ValueError, KeyError, TypeError, OSError) as e:
            res = {"toast": {"kind": "err", "title": "request failed", "body": str(e)}}
        self.send(json.dumps(res).encode())

    def log_message(self, *args) -> None:
        pass


def cli(args: list[str]) -> None:
    """--hub: serve the hub page."""
    if args[0] == "--hub":
        print(f"http://127.0.0.1:{HUB_PORT}")
        ThreadingHTTPServer(("127.0.0.1", HUB_PORT), Handler).serve_forever()
