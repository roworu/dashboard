"""VS Code tabs: openvscode-server in a docker/podman container per folder, shown in an iframe tab of its project."""

import hashlib
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from dash.core import COND, TOOLS, bump, conf, ident, notify, project_of, run, target, toast

CONF = conf(__name__)
CONTAINERFILE = TOOLS / "templates" / "vscode.Containerfile"
# the setup saved in Settings, machine-wide like the image and the volume; over [vscode]
SAVED = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "dashboard" / "vscode.json"
SWITCHES = ("ssh_agent", "known_hosts", "gitconfig", "gh_token")
PACKAGE = re.compile(r"[a-z0-9][a-z0-9.+-]*")  # an apt package name
EDITOR_FILE = "/home/workspace/.openvscode-server/data/Machine/settings.json"
MERGE = ("const fs=require('fs'),[p,d]=process.argv.slice(1);let s={};"
         "try{s=JSON.parse(fs.readFileSync(p,'utf8'))}catch(e){if(e.code!=='ENOENT')process.exit()}"  # JSON with comments: leave it
         "fs.mkdirSync(p.replace(/[^/]+$/,''),{recursive:true});fs.writeFileSync(p,JSON.stringify({...JSON.parse(d),...s},null,2))")


def setup() -> dict:
    """The container setup: switches, packages and editor settings from [vscode], with the ones saved in Settings over them."""
    d = {k: bool(CONF.get(k, k != "gh_token")) for k in SWITCHES} | {"packages": list(CONF.get("packages") or []), "editor": dict(CONF.get("editor") or {})}
    try:
        saved = json.loads(SAVED.read_text())
    except (OSError, ValueError):
        saved = {}
    return d | {k: v for k, v in saved.items() if k in d} if isinstance(saved, dict) else d


def image(packages: list[str]) -> str:
    """The image tag for this recipe; full name: podman cannot ask which registry without a TTY."""
    return "localhost/dashboard-vscode:" + hashlib.sha1((CONTAINERFILE.read_text() + " ".join(packages)).encode()).hexdigest()[:12]


def save_setup(q: dict) -> dict:
    """Save the setup from Settings; new VS Code tabs use it."""
    pk, ed = q.get("packages"), q.get("editor")
    if not isinstance(pk, list) or not all(isinstance(x, str) and PACKAGE.fullmatch(x) for x in pk) or len(pk) > 100:
        return toast("err", "VS Code setup not saved", "packages: apt package names, like ripgrep or python3-venv")
    if not isinstance(ed, dict):
        return toast("err", "VS Code setup not saved", "editor settings: a JSON object")
    SAVED.parent.mkdir(parents=True, exist_ok=True)
    SAVED.write_text(json.dumps({k: bool(q.get(k)) for k in SWITCHES} | {"packages": pk, "editor": ed}, indent=2) + "\n")
    return toast("ok", "VS Code setup saved", "New VS Code tabs use it; a changed package list builds the image again.")


def reset_setup() -> dict:
    """Forget the setup saved in Settings: back to [vscode]."""
    SAVED.unlink(missing_ok=True)
    return toast("ok", "VS Code setup reset", "back to the config file")


VOLUME = CONF.get("volume") or "dashboard-vscode"  # editor home: settings and extensions
EDITORS: dict[str, dict] = {}  # container name -> {id, title, folder, url, step, since, project}


def label(project: str) -> str:
    """The label a project's containers carry, so a restart finds them again."""
    return f"{CONF.get('label') or 'dashboard'}-{ident(project)}"


def runtime() -> str | None:
    """First container CLI whose engine answers: docker, then podman."""
    for rt in ("docker", "podman"):
        if shutil.which(rt) and run([rt, "info"], timeout=20)[0] == 0:
            return rt
    return None


def free_port(folder: Path | None = None) -> int:
    """A free localhost TCP port; for a folder the same one each start when free, so the browser keeps the editor's layout."""
    # The browser keeps VS Code's UI state per origin. 20000-31999 stays below the OS's ephemeral ports.
    base = 20000 + int(hashlib.sha1(str(folder).encode()).hexdigest(), 16) % 12000 if folder else 0
    for port in ([base + i for i in range(10)] if folder else []) + [0]:
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                continue
            return s.getsockname()[1]
    raise OSError("no free port")


def agent_sock(rt: str) -> str:
    """The ssh agent socket the engine can mount, or ""."""
    if sys.platform == "darwin":  # the engine runs in a VM: Docker Desktop and colima (start --ssh-agent) forward the agent here
        return "" if rt == "podman" else "/run/host-services/ssh-auth.sock"
    s = os.environ.get("SSH_AUTH_SOCK", "")
    return s if s and Path(s).exists() else ""


def host_args(rt: str, su: dict) -> tuple[list[str], dict[str, str]]:
    """Run args that bring the host's ssh agent, known_hosts, git config and gh token in, as the setup allows, and the
    env the run command needs (the token: in args it would show in ps and docker inspect args)."""
    args, env, home = [], {}, Path.home()
    sock = agent_sock(rt) if su["ssh_agent"] else ""
    if sock:
        args += ["-v", f"{sock}:/ssh-agent", "-e", "SSH_AUTH_SOCK=/ssh-agent"]
    ro = [(home / ".ssh" / "known_hosts", "/etc/ssh/ssh_known_hosts")] if su["known_hosts"] else []
    if su["gitconfig"]:  # the image's /etc/gitconfig includes these
        ro += [(home / ".gitconfig", "/etc/dashboard-git/gitconfig"), (home / ".config" / "git", "/etc/dashboard-git/xdg")]
    args += [x for src, dst in ro if src.exists() for x in ("-v", f"{src.resolve()}:{dst}:ro")]
    if su["gh_token"] and shutil.which("gh"):
        code, tok = run(["gh", "auth", "token"], timeout=10)
        if not code and tok and "\n" not in tok:
            args += ["-e", "GH_TOKEN"]  # docker and podman take the value from their own env
            env["GH_TOKEN"] = tok
    return args, env


def start_code(kind: str, name: str) -> dict:
    """Open VS Code for a folder in a tab of the project it is in; reuses the editor already open (or starting) on that folder."""
    try:
        t = target(kind, name)
    except ValueError as e:
        return toast("err", str(e))
    if not t.cwd:
        return toast("err", f"no folder for {kind} {name}")
    folder, title = t.cwd.resolve(), t.title
    project = project_of(folder)
    if project is None:
        return toast("err", f"{folder} is not in an open project")
    cname = f"{label(project)}-code-" + re.sub(r"[^a-z0-9]+", "-", folder.name.lower()).strip("-") + "-" + hashlib.sha1(str(folder).encode()).hexdigest()[:6]
    with COND:
        if cname not in EDITORS:  # the tab shows at once with the start steps; url is set when it is ready
            EDITORS[cname] = {"id": cname, "title": title, "folder": str(folder), "url": "", "step": "Checking the container engine",
                              "since": time.time(), "project": project}
            bump()
            threading.Thread(target=run_code, args=(cname, title, folder, project), daemon=True).start()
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


def run_code(cname: str, title: str, folder: Path, project: str) -> None:
    """Start the container step by step (shown in the tab), wait until it answers, then show the editor."""
    rt = runtime()
    if not rt:
        return code_fail(cname, "VS Code: no container engine", "Start one in your terminal: colima start (or podman machine start), then try again.")
    su = setup()
    img = image(su["packages"])
    if run([rt, "image", "inspect", img], timeout=30)[0]:
        step = "Building the editor image (first time only)"
        if not code_step(cname, step):
            return
        p = subprocess.Popen([rt, "build", "-t", img, "--build-arg", f"PACKAGES={' '.join(su['packages'])}", "-f", str(CONTAINERFILE), str(CONTAINERFILE.parent)],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        tail: list[str] = []
        for line in p.stdout:  # podman "STEP 2/6: ...", docker "#7 [2/4] RUN ..."
            tail = (tail + [line])[-15:]
            m = re.search(r"(?i)\bstep (\d+)/(\d+)|\[(?:[\w-]+ )?(\d+)/(\d+)\]", line)
            if m:
                code_step(cname, f"{step}: step {m[1] or m[3]} of {m[2] or m[4]}")
        if p.wait():
            return code_fail(cname, "VS Code: building the editor image failed", "".join(tail)[-600:])
    if not code_step(cname, "Starting the container"):
        return
    port, tkn = free_port(folder), secrets.token_urlsafe(16)
    ws = f"/home/workspace/{folder.name}"
    url = f"http://127.0.0.1:{port}/?folder={urllib.parse.quote(ws)}&tkn={tkn}"
    # Commit identity as the host sees it in this folder: path-based includes in the host's git config do not match inside.
    ident = {k: run(["git", "-C", str(folder), "config", f"user.{k}"], timeout=10)[1].strip() for k in ("name", "email")}
    genv = [x for k, v in ident.items() if v and "\n" not in v
            for x in ("-e", f"GIT_AUTHOR_{k.upper()}={v}", "-e", f"GIT_COMMITTER_{k.upper()}={v}")]
    run([rt, "rm", "-f", cname], timeout=30)  # a stopped leftover would block the name
    hargs, henv = host_args(rt, su)
    code, out = run([
        rt, "run", "-d", "--rm", "--init", "--name", cname, "-p", f"127.0.0.1:{port}:3000",
        "--label", f"{label(project)}=1", "--label", f"dash.title={title}", "--label", f"dash.folder={folder}", "--label", f"dash.url={url}",
        # HOME is a named volume (settings, extensions); /home/workspace is uid 1000 in the image, so the new volume is too
        "-v", f"{VOLUME}:/home/workspace", "-v", f"{folder}:{ws}",
        # SELinux hides an unlabeled bind mount; rootless podman maps your uid to root inside: map it to the image user (1000)
        "--security-opt", "label=disable", *(["--userns=keep-id:uid=1000,gid=1000"] if rt == "podman" else []),
        *genv, *hargs,
        # the image's entrypoint adds --without-connection-token; call the server directly to use a token
        "--entrypoint", "/home/.openvscode-server/bin/openvscode-server",
        img, "--host", "0.0.0.0", "--connection-token", tkn, "--disable-workspace-trust",
    ], timeout=120, env=henv)
    if code:
        return code_fail(cname, f"VS Code failed: {title}", out[-600:])
    if not code_step(cname, "Checking the folder mount"):
        run([rt, "rm", "-f", cname], timeout=60)  # closed while starting
        return
    if any(folder.iterdir()) and not run([rt, "exec", cname, "ls", "-A", ws], timeout=30)[1].strip():
        run([rt, "rm", "-f", cname], timeout=60)
        return code_fail(cname, f"VS Code: {folder} is not shared with the container engine",
                         "Colima and podman machine share only your home folder by default; add the folder to their mounts.")
    # keys already there stay, so changes made in VS Code are kept
    run([rt, "exec", cname, "/home/.openvscode-server/node", "-e", MERGE, EDITOR_FILE, json.dumps(su["editor"])], timeout=30)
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


def adopt_code(project: str) -> None:
    """Find a project's editors from earlier runs (their labels hold title, folder and URL)."""
    rt = runtime()
    if not rt:
        return
    code, ids = run([rt, "ps", "-q", "--filter", f"label={label(project)}=1"], timeout=30)
    if code or not ids.split():
        return
    code, raw = run([rt, "inspect", *ids.split()], timeout=30)
    if code:
        return
    with COND:
        for c in json.loads(raw):
            lb = c["Config"]["Labels"] or {}
            cname = c["Name"].lstrip("/")
            EDITORS[cname] = {"id": cname, "title": lb.get("dash.title", cname), "folder": lb.get("dash.folder", ""), "url": lb.get("dash.url", ""), "step": "", "since": 0,
                              "project": project}
        bump()


def project_open(project: str) -> None:
    """Find the project's editors in the background (the engine can be slow to answer)."""
    threading.Thread(target=adopt_code, args=(project,), daemon=True).start()


def project_close(project: str) -> None:
    """A project was closed: remove its editor containers and tabs."""
    with COND:
        for k in [k for k, e in EDITORS.items() if e["project"] == project]:
            EDITORS.pop(k)
        bump()
    rt = runtime()
    code, ids = run([rt, "ps", "-aq", "--filter", f"label={label(project)}=1"], timeout=30) if rt else (1, "")
    if not code and ids.split():
        run([rt, "rm", "-f", *ids.split()], timeout=60)


def sse(client: dict) -> list[tuple[str, dict]]:
    """The editor list, when it changed for this page; COND held."""
    if client.get("eds") == EDITORS:
        return []
    client["eds"] = json.loads(json.dumps(EDITORS))
    return [("editors", list(client["eds"].values()))]


GET = {"/vscode/setup": lambda q: setup() | {"image": image(setup()["packages"])}}
POST = {
    "/vscode/setup": save_setup,
    "/vscode/reset": lambda q: reset_setup(),
    "/code": lambda q: start_code(q.get("kind", ""), str(q.get("name", ""))),
    "/code/stop": lambda q: stop_code(str(q.get("id", ""))),
}
