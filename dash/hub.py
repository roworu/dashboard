"""Hub: the shared list of workspace dashboards, starting and stopping their servers, and the hub page.

The hub is the only page you open: HUB_PORT serves the list at / and each workspace at /<slug>/, forwarded to that
workspace's own server on a private port (started on the first visit). The list is ~/.config/dashboard/workspaces.json:
{"workspaces": [{"path": ..., "port": ...}]}. Any server (hub or workspace) can start and stop the others: a server
reports its folder and pid at GET /whoami. `run.sh` alone serves the hub; folders are opened from the hub page."""

import fcntl
import http.client
import json
import os
import re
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


def slugs(ws: list[dict]) -> dict[str, str]:
    """path -> URL slug (/<slug>/ on the hub): the folder name, lower case; a later same name gets -2, -3, ..."""
    out: dict[str, str] = {}
    for w in ws:
        base = re.sub(r"[^a-z0-9]+", "-", Path(w["path"]).name.lower()).strip("-") or "ws"
        slug, n = base, 1
        while slug in out.values() or slug in RESERVED:
            n += 1
            slug = f"{base}-{n}"
        out[w["path"]] = slug
    return out


def listing(_q: dict | None = None) -> list[dict]:
    """Known workspaces with name, slug, port and whether their server runs."""
    ws = load()
    with ThreadPoolExecutor(max(len(ws), 1)) as ex:
        up = list(
            ex.map(lambda w: (whoami(w["port"]) or {}).get("root") == w["path"], ws)
        )
    home = str(Path.home())
    sl = slugs(ws)
    return [
        {
            "path": w["path"],
            "short": "~" + w["path"][len(home) :]
            if w["path"].startswith(home)
            else w["path"],
            "name": name(w["path"]),
            "slug": sl[w["path"]],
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
        slug = slugs(ws)[path]
        if (whoami(w["port"]) or {}).get("root") == path:
            return {"port": w["port"], "slug": slug, "name": name(path)}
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
            return {"port": w["port"], "slug": slug, "name": name(path)}
    return {
        "toast": {
            "kind": "err",
            "title": "Dashboard did not start",
            "body": f"See {LOGS}",
        }
    }


def stop_ws(q: dict) -> dict:
    """Stop a workspace's server; it ends its tabs and editors (core.shutdown)."""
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
            "body": "Its tabs and editors are stopped too.",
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


# ---- the hub server: the list, and each workspace forwarded under /<slug>/ ----

RESERVED = {"workspaces", "whoami"}  # hub routes; never a slug
HOP = {"connection", "keep-alive", "transfer-encoding", "te", "trailer", "upgrade", "proxy-connection", "host"}

TOKEN = secrets.token_urlsafe(16)
PAGE = """<!doctype html><html><head><meta charset=utf-8><title>Dashboards</title><style>
body{margin:0;font:14px system-ui,sans-serif;background:#f1f3f4;color:#1f1f1f}
header{background:#f1f3f4;border-bottom:1px solid #e3e3e3;height:44px;display:flex;align-items:center;padding:0 18px;font-weight:600;gap:10px}
header i{width:8px;height:8px;border-radius:50%;background:#188038}
main{max-width:720px;margin:40px auto;padding:0 16px}
section{background:#fff;border:1px solid #e3e3e3;border-radius:8px;padding:18px 20px;margin-bottom:16px}
h2{font-size:11.5px;font-weight:600;text-transform:uppercase;letter-spacing:.05em;color:#5f6368;margin:0 0 12px}.meta{color:#5f6368;font-size:12px}
.row{display:flex;align-items:center;gap:10px;padding:8px;border-radius:6px;cursor:pointer}.row:hover{background:#0000000a}
.row .nm{flex:1;min-width:0}.row .nm div{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.dot{width:8px;height:8px;border-radius:50%;background:#5f6368;opacity:.5;flex:none}.dot.on{background:#188038;opacity:1}
button{font:inherit;font-size:13px;height:28px;border:1px solid #e3e3e3;background:#fff;border-radius:6px;padding:0 10px;cursor:pointer;color:inherit}button:hover{background:#0000000a}
form{display:flex;gap:8px}input{flex:1;font:inherit;font-size:13px;height:28px;box-sizing:border-box;padding:0 10px;border:1px solid #e3e3e3;border-radius:6px;background:inherit;color:inherit}
input:focus{outline:none;border-color:#1a73e8;box-shadow:0 0 0 1px #1a73e8}
#msg{min-height:18px;margin-top:8px}
@media (prefers-color-scheme:dark){body,header{background:#18181a;color:#e3e3e3}header,section,button,input{border-color:#313135}section,button{background:#1f1f22}
h2,.meta{color:#9aa0a6}.row:hover,button:hover{background:#ffffff0d}.dot.on,header i{background:#81c995}input:focus{border-color:#8ab4f8;box-shadow:0 0 0 1px #8ab4f8}}
</style></head><body><header><i></i>Dashboards</header><main>
<section><h2>Open a folder</h2><form id=f><input id=p placeholder="~/Git/project" autofocus><button>Open</button></form><div id=msg class=meta></div></section>
<section><h2>Known workspaces</h2><div id=list>loading…</div></section></main><script>
const TOKEN = __TOKEN__, $ = s => document.querySelector(s);
const esc = s => { const d = document.createElement('div'); d.textContent = s; return d.innerHTML; };
const post = (p, b) => fetch(p, {method: 'POST', headers: {'X-Token': TOKEN, 'Content-Type': 'application/json'}, body: JSON.stringify(b)}).then(r => r.json());
async function open_(path) {
  $('#msg').textContent = 'starting ' + path + '…';
  const r = await post('/workspaces/open', {path});
  if (r.slug) location.href = `/${r.slug}/`;
  else $('#msg').textContent = r.toast.title + ': ' + (r.toast.body || '');
}
async function act(a, path) { const r = await post('/workspaces/' + a, {path}); $('#msg').textContent = r.toast.title; load(); }
async function load() {
  const ws = await (await fetch('/workspaces')).json();
  $('#list').innerHTML = ws.length ? ws.map(w => `<div class=row data-p="${esc(w.path)}"><span class="dot ${w.running ? 'on' : ''}"></span>`
    + `<span class=nm><div><b>${esc(w.name)}</b></div><div class=meta>${esc(w.short)} · /${esc(w.slug)}/${w.exists ? '' : ' · folder missing'}</div></span>`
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

    def target(self) -> tuple[dict, str, str] | None:
        """(workspace, slug, path on its server) for /<slug>/..., or for a stray absolute path whose page was /<slug>/."""
        path = self.path.partition("?")[0]
        ws = load()
        sl = slugs(ws)
        bys = {sl[w["path"]]: w for w in ws}
        first = path.split("/")[1] if path.count("/") >= 1 else ""
        if first in bys:
            return bys[first], first, self.path[len(first) + 1:] or "/"
        ref = re.match(r"https?://[^/]+/([^/?#]+)/", self.headers.get("Referer") or "")
        if ref and ref[1] in bys and first not in RESERVED and path != "/":
            return bys[ref[1]], ref[1], self.path
        return None

    def proxy(self, w: dict, slug: str, rest: str) -> None:
        """Forward this request to the workspace's server (starting it if needed) and stream the answer back."""
        if (whoami(w["port"]) or {}).get("root") != w["path"]:
            res = open_ws({"path": w["path"]})
            if "port" not in res:
                self.send_error(502, res["toast"]["title"])
                return
            w = {**w, "port": res["port"]}
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)) if self.command == "POST" else None
        headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP}
        headers |= {"Host": f"127.0.0.1:{w['port']}", "X-Forwarded-Prefix": "/" + slug}
        conn = http.client.HTTPConnection("127.0.0.1", w["port"], timeout=600)
        try:
            conn.request(self.command, rest, body, headers)
            r = conn.getresponse()
            self.send_response(r.status, r.reason)
            for k, v in r.getheaders():
                if k.lower() not in HOP and not (k.lower() == "content-length" and r.chunked):
                    self.send_header(k, v)
            self.send_header("Connection", "close")
            self.end_headers()
            while chunk := r.read1(65536):  # read1: event streams pass through as they come
                self.wfile.write(chunk)
                self.wfile.flush()
        except (OSError, http.client.HTTPException):
            pass  # the browser or the workspace went away
        finally:
            conn.close()
            self.close_connection = True

    def do_GET(self) -> None:
        """Hub page, the list, whoami; /<slug>/... goes to that workspace."""
        if not self.local():
            return
        path = self.path.partition("?")[0]
        if path.count("/") == 1 and path[1:] in slugs(load()).values():
            self.send_response(301)
            self.send_header("Location", path + "/")
            self.end_headers()
            return
        if t := self.target():
            self.proxy(*t)
            return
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
        """Open, stop, forget (each needs the page token); /<slug>/... goes to that workspace."""
        if not self.local():
            return
        if t := self.target():
            self.proxy(*t)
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
