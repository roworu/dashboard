"""VS Code tabs: openvscode-server in a docker/podman container per folder, shown in an iframe tab."""

import hashlib
import json
import re
import secrets
import shutil
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from dash.core import COND, SLUG, bump, conf, notify, run, target, toast

CONF = conf(__name__)
CODE_IMAGE = "docker.io/gitpod/openvscode-server:latest"  # full name: podman cannot ask which registry without a TTY
CODE_LABEL = CONF.get("label") or f"dashboard-{SLUG}"  # containers we started carry it, so a restart finds them again
VOLUME = CONF.get("volume") or "dashboard-vscode"  # editor home: settings and extensions
EDITORS: dict[str, dict] = {}  # container name -> {id, title, folder, url}


def runtime() -> str | None:
    """First container CLI whose engine answers: docker, then podman."""
    for rt in ("docker", "podman"):
        if shutil.which(rt) and run([rt, "info"], timeout=20)[0] == 0:
            return rt
    return None


def free_port() -> int:
    """A free localhost TCP port."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_code(kind: str, name: str) -> dict:
    """Open VS Code for a folder in a tab; reuses the editor already open (or starting) on that folder."""
    try:
        t = target(kind, name)
    except ValueError as e:
        return toast("err", str(e))
    if not t.cwd:
        return toast("err", f"no folder for {kind} {name}")
    folder, title = t.cwd.resolve(), t.title
    cname = f"{CODE_LABEL}-code-" + re.sub(r"[^a-z0-9]+", "-", folder.name.lower()).strip("-") + "-" + hashlib.sha1(str(folder).encode()).hexdigest()[:6]
    with COND:
        if cname not in EDITORS:  # the tab shows at once with the start steps; url is set when it is ready
            EDITORS[cname] = {"id": cname, "title": title, "folder": str(folder), "url": "", "step": "Checking the container engine", "since": time.time()}
            bump()
            threading.Thread(target=run_code, args=(cname, title, folder), daemon=True).start()
    return {"editor": cname}


def code_step(cname: str, step: str) -> bool:
    """Show a start step in the editor's tab; False if the tab was closed meanwhile."""
    with COND:
        if cname not in EDITORS:
            return False
        EDITORS[cname]["step"] = step
        bump()
    return True


def code_fail(cname: str, title: str, body: str) -> None:
    """Close a starting editor's tab and say why."""
    with COND:
        EDITORS.pop(cname, None)
        bump()
    notify("err", title, body)


def run_code(cname: str, title: str, folder: Path) -> None:
    """Start the container step by step (shown in the tab), wait until it answers, then show the editor."""
    rt = runtime()
    if not rt:
        return code_fail(cname, "VS Code: no container engine", "Start one in your terminal: colima start (or podman machine start), then try again.")
    if run([rt, "image", "inspect", CODE_IMAGE], timeout=30)[0]:
        if not code_step(cname, f"Pulling {CODE_IMAGE} (first time only)"):
            return
        p = subprocess.Popen([rt, "pull", CODE_IMAGE], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        layers, done = set(), set()
        for line in p.stdout:  # "<layer>: Pulling fs layer" ... "<layer>: Pull complete"
            m = re.match(r"([0-9a-f]{12}): (.+)", line.strip())
            if m:
                layers.add(m[1])
                if m[2] in ("Pull complete", "Already exists", "Download complete"):
                    done.add(m[1])
                code_step(cname, f"Pulling {CODE_IMAGE} (first time only): {len(done)} of {len(layers)} layers")
        if p.wait():
            return code_fail(cname, f"VS Code: pulling {CODE_IMAGE} failed", "Check the network, then try again.")
    if not code_step(cname, "Starting the container"):
        return
    port, tkn = free_port(), secrets.token_urlsafe(16)
    ws = f"/home/workspace/{folder.name}"
    url = f"http://127.0.0.1:{port}/?folder={urllib.parse.quote(ws)}&tkn={tkn}"
    # Commit identity as the host sees it in this folder (it comes from path-based includes there). No SSH keys: push from the host.
    ident = {k: run(["git", "-C", str(folder), "config", f"user.{k}"], timeout=10)[1].strip() for k in ("name", "email")}
    genv = [x for k, v in ident.items() if v and "\n" not in v
            for x in ("-e", f"GIT_AUTHOR_{k.upper()}={v}", "-e", f"GIT_COMMITTER_{k.upper()}={v}")]
    run([rt, "rm", "-f", cname], timeout=30)  # a stopped leftover would block the name
    code, out = run([
        rt, "run", "-d", "--rm", "--init", "--name", cname, "-p", f"127.0.0.1:{port}:3000",
        "--label", f"{CODE_LABEL}=1", "--label", f"dash.title={title}", "--label", f"dash.folder={folder}", "--label", f"dash.url={url}",
        # HOME is a named volume (settings, extensions); /home/workspace is uid 1000 in the image, so the new volume is too
        "-v", f"{VOLUME}:/home/workspace", "-v", f"{folder}:{ws}",
        # SELinux hides an unlabeled bind mount; rootless podman maps your uid to root inside: map it to the image user (1000)
        "--security-opt", "label=disable", *(["--userns=keep-id:uid=1000,gid=1000"] if rt == "podman" else []),
        *genv,
        # the image's entrypoint adds --without-connection-token; call the server directly to use a token
        "--entrypoint", "/home/.openvscode-server/bin/openvscode-server",
        CODE_IMAGE, "--host", "0.0.0.0", "--connection-token", tkn, "--disable-workspace-trust",
    ], timeout=120)
    if code:
        return code_fail(cname, f"VS Code failed: {title}", out[-600:])
    if not code_step(cname, "Checking the folder mount"):
        run([rt, "rm", "-f", cname], timeout=60)  # closed while starting
        return
    if any(folder.iterdir()) and not run([rt, "exec", cname, "ls", "-A", ws], timeout=30)[1].strip():
        run([rt, "rm", "-f", cname], timeout=60)
        return code_fail(cname, f"VS Code: {folder} is not shared with the container engine",
                         "Colima and podman machine share only your home folder by default; add the folder to their mounts.")
    # first run only: follow the system light/dark mode like the dashboard; later changes in VS Code stay
    run([rt, "exec", cname, "sh", "-c", "f=~/.openvscode-server/data/Machine/settings.json; [ -f $f ] || "
         "{ mkdir -p ${f%/*}; echo '{\"window.autoDetectColorScheme\": true}' > $f; }"], timeout=30)
    if not code_step(cname, "Waiting for the editor to answer"):
        run([rt, "rm", "-f", cname], timeout=60)
        return
    for _ in range(120):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2).close()
            break
        except urllib.error.HTTPError:
            break  # any HTTP answer means it is up (it sends 403 to requests without its cookie)
        except OSError:
            time.sleep(0.5)
    with COND:
        if cname not in EDITORS:
            run([rt, "rm", "-f", cname], timeout=60)
            return
        EDITORS[cname].update(url=url, step="")
        bump()


def stop_code(cname: str) -> dict:
    """Stop an editor container and close its tab; files stay in the folder."""
    if cname not in EDITORS:
        return toast("err", f"unknown editor: {cname}")
    rt = runtime() if EDITORS[cname]["url"] else None  # still starting: run_code removes the container itself
    if rt:
        run([rt, "rm", "-f", cname], timeout=60)
    with COND:
        EDITORS.pop(cname, None)
        bump()
    return {}


def adopt_code() -> None:
    """Find editors from earlier runs (their labels hold title, folder and URL)."""
    rt = runtime()
    if not rt:
        return
    code, ids = run([rt, "ps", "-q", "--filter", f"label={CODE_LABEL}=1"], timeout=30)
    if code or not ids.split():
        return
    code, raw = run([rt, "inspect", *ids.split()], timeout=30)
    if code:
        return
    with COND:
        for c in json.loads(raw):
            lb = c["Config"]["Labels"] or {}
            cname = c["Name"].lstrip("/")
            EDITORS[cname] = {"id": cname, "title": lb.get("dash.title", cname), "folder": lb.get("dash.folder", ""), "url": lb.get("dash.url", ""), "step": "", "since": 0}
        bump()


def shutdown() -> None:
    """Stopped from the picker: remove this dashboard's editor containers."""
    rt = runtime()
    code, ids = run([rt, "ps", "-aq", "--filter", f"label={CODE_LABEL}=1"], timeout=30) if rt else (1, "")
    if not code and ids.split():
        run([rt, "rm", "-f", *ids.split()], timeout=60)


def sse(client: dict) -> list[tuple[str, dict]]:
    """The editor list, when it changed for this page; COND held."""
    if client.get("eds") == EDITORS:
        return []
    client["eds"] = json.loads(json.dumps(EDITORS))
    return [("editors", list(client["eds"].values()))]


THREADS = [adopt_code]
POST = {
    "/code": lambda q: start_code(q.get("kind", ""), str(q.get("name", ""))),
    "/code/stop": lambda q: stop_code(str(q.get("id", ""))),
}


CSS = """
.tab[data-kind=code] .ticon{color:#3b82f6}
.term.code iframe{flex:1;border:0;width:100%;background:#fff}
.term.code{background:transparent}.edwait{margin:auto;text-align:center;max-width:560px;padding:20px}.edwait h3{margin:14px 0 6px;font-size:15px}.edwait .step{margin:0 0 6px}.edwait .spin{margin:0 auto;width:28px;height:28px;border-radius:50%;border:3px solid #3b82f6;border-top-color:transparent;animation:spin .8s linear infinite}
.tab[data-kind=code].busy .ticon{animation:spin 1.6s linear infinite}
"""

JS = r"""
hooks.newtab.push(() => [{label: 'Code', sub: 'VS Code on the workspace root, in a container', icon: 'M16 18l6-6-6-6M8 6l-6 6 6 6',
                          color: '#3b82f6', run: () => post('/code', {kind: 'root'}).then(handle)}]);
const eds = {};  // VS Code tabs by container name
hooks.tabsets.code = eds;
TAB_ICONS.code = 'M16 18l6-6-6-6M8 6l-6 6 6 6';
// VS Code tabs: one iframe per editor container; the server sends the full list when it changes.
// While it starts: a panel with the current step and elapsed time; then the editor iframe.
function edState(o, e) {
  o.tab.querySelector('.sub').textContent = e.url ? 'VS Code' : 'starting…';
  o.tab.classList.toggle('busy', !e.url);
  if (e.url && o.url !== e.url) {
    o.url = e.url; clearInterval(o.timer);
    o.el.innerHTML = `<iframe src="${esc(e.url)}" allow="clipboard-read; clipboard-write"></iframe>`;
  } else if (!e.url) {
    if (!o.el.querySelector('.edwait')) {
      o.el.innerHTML = `<div class=edwait><div class=spin></div><h3>Starting VS Code: ${esc(e.title)}</h3>`
        + `<p class=step></p><p class=meta><span class=el></span> · ${esc(e.folder)}</p></div>`;
      const tick = () => { o.el.querySelector('.el').textContent = Math.round(Date.now() / 1000 - e.since) + ' s'; };
      tick(); o.timer = setInterval(tick, 1000);
    }
    o.el.querySelector('.step').textContent = e.step + '…';
  }
}
function syncEditors(list) {
  for (const id of Object.keys(eds)) if (!list.some(e => e.id === id)) {
    clearInterval(eds[id].timer); eds[id].el.remove(); eds[id].tab.remove(); delete eds[id];
    TS.order = TS.order.filter(i => i !== id); TS.pin = TS.pin.filter(i => i !== id); delete TS.grp[id];
    if (active === id) show('dash');
  }
  for (const e of list) {
    const o = eds[e.id];
    if (o) { edState(o, e); continue; }
    const el = document.createElement('div');
    el.className = 'term code'; el.hidden = !(want === e.id || active === e.id);
    $('#terms').append(el);
    const tab = document.createElement('button');
    tab.className = 'tab'; tab.dataset.id = e.id; tab.dataset.kind = tab.dataset.type = 'code'; tab.draggable = true; tab.title = e.folder;
    tab.innerHTML = `<span class=tic><svg class=ticon viewBox="0 0 24 24"><path d="${TAB_ICONS.code}"/></svg></span>`
      + `<span class=tt><span class=tl>${esc(e.title)}</span><span class=sub>VS Code</span></span>`
      + '<span class=x title="stop and close"><i class="i i-x"></i></span>';
    eds[e.id] = {el, tab, title: e.title, close: (anchor, tab) => confirmClose(anchor, tab, () => post('/code/stop', {id: e.id}).then(handle))};
    edState(eds[e.id], e);
  }
  saveTabs();
  if (eds[want]) { show(want); want = null; }
}
es.addEventListener('editors', e => syncEditors(JSON.parse(e.data)));
hooks.tabmenu.push(id => hooks.tabsets.term?.[id] ? [['code', 'Open folder in VS Code', () => post('/code', {kind: 'term', name: id}).then(handle)]] : []);
"""
