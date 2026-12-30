"""Flow: one chart per project for its agents, prompts and automations (web/flow.js).

A project's chart is kept in its store folder (flow.json): roles (an agent with its prompt, model and tools), flows (nodes joined
by edges: a trigger, prompts, agent steps, gates that wait for you, actions) and the places of the widgets (settings of the
project drawn on the chart). A flow runs when its trigger fires: you press Run, a task moves to a column, or the clock says so.
Its agent steps are chats like any other (ext/chat.py), so you can open one and talk to it. Runs are kept in
STATE_DIR/flows/<project>.json (the last RUNS_KEPT)."""

import copy
import json
import re
import threading
import time
from pathlib import Path

from dash import core, notes
from dash.core import AGENTS, COND, PROJECTS, STATE_DIR, bump, toast
from dash.ext import chat, repos, work

FILE = "flow.json"
RUNS_DIR = STATE_DIR / "flows"
RUNS_KEPT = 30
NODES = ("trigger", "prompt", "agent", "gate", "action")
TRIGGERS = ("manual", "task", "schedule")
ACTIONS = ("task_new", "task_status", "note_new", "notify")
DAYS = ("daily", "weekdays")
LIMIT = 200  # nodes, roles and flows at most
TEXT = 20000  # characters of a prompt or a message at most
OUT = 4000  # characters of a step's output kept
EVERY = 2  # seconds between looks at the tasks and the clock
MUTE = 15  # seconds a move made by a flow does not fire task triggers

RUNS: dict[
    str, list[dict]
] = {}  # project -> its runs, newest first (loaded with the first look)
GATES: dict[
    tuple[str, str], dict
] = {}  # (run, node) -> {event, allow}: a gate waits for the page
STOPS: set[str] = set()  # runs asked to stop
MUTED: dict[
    tuple[str, str], tuple[str, float]
] = {}  # (project, task key) -> (column, when) of a move a flow made
_cache: dict[str, tuple[float, dict]] = {}  # project -> (mtime of flow.json, its chart)
_lock = threading.RLock()
_next = {"run": 0}


class StepFailed(Exception):
    """A step ended badly; the message says why (it shows on the node)."""


class StepStopped(Exception):
    """The run was stopped, or a gate said no."""


# ---- the chart on disk ----


def default() -> dict:
    """A new project's chart: one role and a flow that runs it by hand."""
    return {
        "version": 1,
        "widgets": {},
        "roles": [
            {
                "id": "r1",
                "name": "Developer",
                "program": "",
                "model": "",
                "effort": "",
                "mode": "",
                "folder": "",
                "prompt": "",
                "tools": None,
            }
        ],
        "flows": [
            {
                "id": "f1",
                "name": "Flow 1",
                "on": False,
                "nodes": [
                    {
                        "id": "n1",
                        "type": "trigger",
                        "x": 120,
                        "y": 200,
                        "kind": "manual",
                    },
                    {
                        "id": "n2",
                        "type": "agent",
                        "x": 400,
                        "y": 200,
                        "role": "r1",
                        "task": "Say hello and name the folder you are in.",
                    },
                ],
                "edges": [["n1", "n2", ""]],
            }
        ],
    }


def path_of(project: str) -> Path:
    """Where a project's chart is kept: its store folder, so a synced store shares it."""
    return core.home(project) / FILE


def load(project: str) -> dict:
    """A project's chart (the default one if it has none or it is broken); kept until the file changes."""
    f = path_of(project)
    try:
        m = f.stat().st_mtime_ns
        if project in _cache and _cache[project][0] == m:
            return _cache[project][1]
        doc = clean(json.loads(f.read_text()))
    except (OSError, ValueError, TypeError, KeyError):
        return default()
    _cache[project] = (m, doc)
    return doc


def save_doc(project: str, doc: dict) -> None:
    """Write the chart whole, then move it into place."""
    f = path_of(project)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, indent=1))
    tmp.replace(f)
    _cache.pop(project, None)


def text(v, n: int = TEXT) -> str:
    """A value as clipped text."""
    return v[:n] if isinstance(v, str) else ""


def ident(v, seen: set[str]) -> str:
    """An id that is safe and not used yet; ValueError if not."""
    if (
        not isinstance(v, str)
        or not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", v)
        or v in seen
    ):
        raise ValueError(f"bad or repeated id: {v!r}")
    seen.add(v)
    return v


def num(v, lo: float = -20000, hi: float = 20000) -> float:
    """A coordinate kept in range."""
    return (
        max(lo, min(hi, float(v)))
        if isinstance(v, (int, float)) and not isinstance(v, bool)
        else 0
    )


def clean(d: dict) -> dict:
    """A chart checked and cut to what is known: ids, node types and edges are enforced, text is clipped. ValueError (in plain
    words) for a chart that cannot be kept."""
    if not isinstance(d, dict):
        raise TypeError("the chart is not an object")
    roles, flows, rids, fids = [], [], set(), set()
    for r in d.get("roles", [])[:LIMIT]:
        tools = r.get("tools")
        roles.append(
            {
                "id": ident(r.get("id"), rids),
                "name": text(r.get("name"), 60) or "Agent",
                "program": text(r.get("program"), 40),
                "model": text(r.get("model"), 80),
                "effort": text(r.get("effort"), 20),
                "mode": text(r.get("mode"), 40),
                "folder": text(r.get("folder"), 120),
                "prompt": text(r.get("prompt")),
                "tools": [text(t, 80) for t in tools[:LIMIT]]
                if isinstance(tools, list)
                else None,
            }
        )
    for f in d.get("flows", [])[:LIMIT]:
        nodes, nids = [], set()
        for n in f.get("nodes", [])[:LIMIT]:
            t = n.get("type")
            if t not in NODES:
                raise ValueError(f"unknown node type: {t!r}")
            node = {
                "id": ident(n.get("id"), nids),
                "type": t,
                "x": num(n.get("x")),
                "y": num(n.get("y")),
                "label": text(n.get("label"), 60),
            }
            if t == "trigger":
                node |= {
                    "kind": n.get("kind") if n.get("kind") in TRIGGERS else "manual",
                    "column": n.get("column")
                    if n.get("column") in work.STATES
                    else "doing",
                    "time": n.get("time")
                    if re.fullmatch(r"[0-2]\d:[0-5]\d", str(n.get("time")))
                    else "09:00",
                    "days": n.get("days") if n.get("days") in DAYS else "weekdays",
                }
            elif t == "prompt":
                node["text"] = text(n.get("text"))
            elif t == "agent":
                node |= {"role": text(n.get("role"), 40), "task": text(n.get("task"))}
            elif t == "gate":
                node["text"] = text(n.get("text"), 400)
            else:
                node |= {
                    "kind": n.get("kind") if n.get("kind") in ACTIONS else "notify",
                    "state": n.get("state")
                    if n.get("state") in work.STATES
                    else "doing",
                    "title": text(n.get("title"), 200),
                    "body": text(n.get("body")),
                    "path": text(n.get("path"), 300),
                }
            nodes.append(node)
        edges = []
        for e in f.get("edges", [])[: LIMIT * 4]:
            a, b = e[0], e[1]
            if a not in nids or b not in nids or a == b:
                raise ValueError("an edge joins nodes that are not there")
            if any(n["id"] == b and n["type"] in ("prompt", "trigger") for n in nodes):
                raise ValueError("nothing can lead into a prompt or a trigger")
            edges.append([a, b, text(e[2], 40) if len(e) > 2 else ""])
        if order(nodes, edges) is None:
            raise ValueError(
                f"the flow {text(f.get('name'), 60)!r} goes around in a circle"
            )
        flows.append(
            {
                "id": ident(f.get("id"), fids),
                "name": text(f.get("name"), 60) or "Flow",
                "on": bool(f.get("on")),
                "nodes": nodes,
                "edges": edges,
            }
        )
    widgets = (
        {
            k: {"x": num(v.get("x")), "y": num(v.get("y")), "open": bool(v.get("open"))}
            for k, v in d.get("widgets", {}).items()
            if isinstance(v, dict) and isinstance(k, str) and len(k) < 40
        }
        if isinstance(d.get("widgets"), dict)
        else {}
    )
    return {"version": 1, "roles": roles, "flows": flows, "widgets": widgets}


def order(nodes: list[dict], edges: list[list]) -> list[str] | None:
    """The node ids with every source before its targets; None if the edges go around in a circle."""
    left = {n["id"]: 0 for n in nodes}
    for _, b, *_ in edges:
        left[b] += 1
    out, ready = [], [i for i, c in left.items() if not c]
    while ready:
        i = ready.pop(0)
        out.append(i)
        for a, b, *_ in edges:
            if a == i:
                left[b] -= 1
                if not left[b]:
                    ready.append(b)
    return out if len(out) == len(nodes) else None


# ---- runs ----


def runs_file(project: str) -> Path:
    """Where a project's runs are kept."""
    return RUNS_DIR / f"{core.ident(project)}.json"


def runs_of(project: str) -> list[dict]:
    """A project's runs, newest first; read from disk the first time (a run that was going then is stopped)."""
    with _lock:
        if project not in RUNS:
            try:
                rs = json.loads(runs_file(project).read_text())["runs"]
            except (OSError, ValueError, KeyError, TypeError):
                rs = []
            for r in rs:
                if r.get("state") in ("running", "waiting"):
                    r["state"] = "stopped"
                    for s in r.get("steps", {}).values():
                        if s.get("state") in ("running", "waiting", "pending"):
                            s["state"] = "stopped"
                    r["rev"] = r.get("rev", 0) + 1
            RUNS[project] = rs
        return RUNS[project]


def persist(project: str) -> None:
    """Keep the last runs of a project."""
    with _lock:
        rs = runs_of(project)
        del rs[RUNS_KEPT:]
        try:
            RUNS_DIR.mkdir(parents=True, exist_ok=True)
            runs_file(project).write_text(json.dumps({"runs": rs}))
        except OSError as e:
            print(f"flow runs of {project}: not saved: {e}", flush=True)


def touch(run: dict) -> None:
    """The run changed: wake the pages."""
    with COND:
        run["rev"] += 1
        bump()


def step_set(run: dict, node: str, **kw) -> None:
    """Change a step of a run and tell the pages."""
    with COND:
        run["steps"][node] |= kw
        run["state"] = (
            "waiting"
            if any(s["state"] == "waiting" for s in run["steps"].values())
            else "running"
            if run["state"] == "waiting"
            else run["state"]
        )
        run["rev"] += 1
        bump()


def render(src: str, vars: dict) -> str:
    """Fill {{trigger.task.title}}, {{prev.text}}, {{<node>.text}}: a dotted name looked up in vars; what is not there is empty."""

    def one(m: re.Match) -> str:
        v = vars
        for k in m[1].split("."):
            v = v.get(k) if isinstance(v, dict) else None
        return "" if v is None else str(v)

    return re.sub(r"\{\{\s*([\w-]+(?:\.[\w-]+)*)\s*\}\}", one, src)


def last_text(c: "chat.Chat") -> str:
    """What the agent said last in its turn: the text after the last message of the user."""
    items = c.tr.items
    i = max((i for i, x in enumerate(items) if x["k"] == "user"), default=-1)
    return next((x["text"] for x in reversed(items[i + 1 :]) if x["k"] == "text"), "")


def last_error(c: "chat.Chat") -> str:
    """The error note of the last turn, "" if it ended well."""
    items = c.tr.items
    i = max((i for i, x in enumerate(items) if x["k"] == "user"), default=-1)
    return next(
        (
            x["text"]
            for x in reversed(items[i + 1 :])
            if x["k"] == "note" and x.get("level") == "err"
        ),
        "",
    )


def cwd_of(project: str, folder: str) -> Path:
    """Where a role works: the project, or one of its repos."""
    if not folder:
        return PROJECTS[project]
    d = repos.repo_dir(folder) or repos.repo_dir(core.join(project, folder))
    if not d:
        raise StepFailed(f"unknown folder: {folder}")
    return d


def do_agent(run: dict, node: dict, doc: dict, vars: dict, prompts: list[str]) -> dict:
    """An agent step: a chat with the role, sent the prompts joined to it and the node's task; ends with the agent's turn."""
    role = next((r for r in doc["roles"] if r["id"] == node["role"]), None)
    if not role:
        raise StepFailed("this step has no agent role")
    ag = role["program"] or default_agent()
    msg = "\n\n".join(
        x for x in [*prompts, render(node["task"], vars)] if x.strip()
    ) or str(vars.get("prev", {}).get("text", ""))
    if not msg.strip():
        raise StepFailed("nothing to tell the agent: write a task or wire a prompt")
    try:
        c = chat.start_role(
            run["project"],
            ag,
            cwd_of(run["project"], role["folder"]),
            f"{node['label'] or role['name']} · {run['flow_name']}",
            msg,
            role["prompt"],
            role["mode"],
            role["model"],
            role["effort"],
            role["tools"],
        )
    except ValueError as e:
        raise StepFailed(str(e)) from e
    step_set(run, node["id"], chat=c.id)
    waited = False
    while True:
        time.sleep(0.3)
        if run["id"] in STOPS:
            chat.interrupt(c)
            raise StepStopped
        if c.id not in chat.CHATS:
            raise StepFailed("the chat was closed")
        st = c.tr.state
        if st == "ask" and not waited:
            waited = True
            step_set(run, node["id"], state="waiting")
            core.notify(
                "info",
                f"{node['label'] or role['name']} asks you",
                f"Flow {run['flow_name']}: open its chat to answer",
            )
        elif st == "busy" and waited:
            waited = False
            step_set(run, node["id"], state="running")
        elif st == "idle" and not c.queue:
            break
    if err := last_error(c):
        raise StepFailed(err)
    return {"text": last_text(c)[:OUT], "chat": c.id}


def default_agent() -> str:
    """The agent every AI action uses ("" if none)."""
    ag = core.agent()
    return ag.name if ag else ""


def do_gate(run: dict, node: dict, vars: dict) -> dict:
    """A gate: the run waits until the page allows or denies it."""
    g = {"event": threading.Event(), "allow": False}
    GATES[run["id"], node["id"]] = g
    step_set(run, node["id"], state="waiting")
    core.notify(
        "info",
        "A flow waits for you",
        f"{run['flow_name']}: {render(node['text'], vars) or 'allow the next step?'}",
    )
    try:
        while not g["event"].wait(0.3):
            if run["id"] in STOPS:
                raise StepStopped
    finally:
        GATES.pop((run["id"], node["id"]), None)
    if not g["allow"]:
        raise StepStopped("denied")
    step_set(run, node["id"], state="running")
    return {"text": "allowed"}


def do_action(run: dict, node: dict, vars: dict) -> dict:
    """An action: make a task, move one, write a page, or show a toast."""
    project, k = run["project"], node["kind"]
    title, body = render(node["title"], vars), render(node["body"], vars)
    try:
        if k == "notify":
            core.notify("info", title or run["flow_name"], body)
            return {"text": title}
        if k == "task_new":
            r = notes.task_new(title or "New task", project, node["state"], body=body)
            return {"text": r, "path": r.split(" ", 1)[1]}
        if k == "note_new":
            r = notes.note_new(title or "New page", project, body=body)
            return {"text": r, "path": r}
        rel = (
            render(node["path"], vars)
            or str(vars.get("trigger", {}).get("task", {}).get("path", ""))
            or str(vars.get("prev", {}).get("path", ""))
        )
        if not rel:
            raise StepFailed(
                "no task to move: wire a trigger on a task, or give a path"
            )
        MUTED[project, Path(rel).name] = (node["state"], time.time())
        r = notes.task_status(rel, node["state"])
        return {"text": f"{r} → {node['state']}", "path": r}
    except notes.Fail as e:
        raise StepFailed(str(e)) from e


def execute(run: dict, doc: dict, flow: dict, start: str, trig: dict) -> None:
    """Run a flow from one trigger node: the nodes after it, each when every node before it ended well (a failed or skipped one
    skips what follows). Prompt nodes only give their text to the agents they join."""
    nodes = {n["id"]: n for n in flow["nodes"]}
    after = {i: [b for a, b, *_ in flow["edges"] if a == i] for i in nodes}
    live, todo = set(), [start]
    while todo:
        i = todo.pop()
        if i not in live:
            live.add(i)
            todo += after[i]
    ins = {i: [a for a, b, *_ in flow["edges"] if b == i] for i in nodes}
    vars: dict = {"trigger": trig}
    for n in flow["nodes"]:  # a prompt that joins a node of this run counts as done
        if n["type"] == "prompt" and any(b in live for b in after[n["id"]]):
            step_set(run, n["id"], state="ok", out=json.dumps({"text": render(n["text"], vars)})[:OUT])
    try:
        for i in order(flow["nodes"], flow["edges"]) or []:
            n = nodes[i]
            if i not in live:
                continue
            srcs = [a for a in ins[i] if a in live]
            if any(run["steps"][a]["state"] != "ok" for a in srcs):
                step_set(run, i, state="skipped")
                continue
            prompts = [
                render(nodes[a]["text"], vars)
                for a in ins[i]
                if nodes[a]["type"] == "prompt"
            ]
            vars["prev"] = vars[srcs[-1]] if srcs else {}
            t0 = time.time()
            step_set(run, i, state="running", t0=t0)
            try:
                out = (
                    trig
                    if n["type"] == "trigger"
                    else do_agent(run, n, doc, vars, prompts)
                    if n["type"] == "agent"
                    else do_gate(run, n, vars)
                    if n["type"] == "gate"
                    else do_action(run, n, vars)
                )
                vars[i] = out
                step_set(
                    run,
                    i,
                    state="ok",
                    ms=int((time.time() - t0) * 1000),
                    out=json.dumps(out, default=str)[:OUT],
                )
            except StepStopped as e:
                step_set(
                    run,
                    i,
                    state="denied" if str(e) == "denied" else "stopped",
                    ms=int((time.time() - t0) * 1000),
                )
                raise
            except StepFailed as e:
                vars[i] = {"text": ""}
                step_set(
                    run,
                    i,
                    state="failed",
                    ms=int((time.time() - t0) * 1000),
                    out=str(e)[:OUT],
                )
    except StepStopped:
        pass
    except Exception as e:  # noqa: BLE001 (the engine must not leave a run going)
        print(f"flow {run['id']}: {e!r}", flush=True)
        run["error"] = str(e)
    finally:
        with COND:
            for s in run["steps"].values():
                if s["state"] in ("pending", "running", "waiting"):
                    s["state"] = "stopped" if run["id"] in STOPS else "skipped"
            st = [s["state"] for s in run["steps"].values()]
            run["state"] = (
                "failed"
                if "failed" in st or run.get("error")
                else "stopped"
                if "stopped" in st or "denied" in st
                else "ok"
            )
            run["ms"] = int((time.time() - run["at"]) * 1000)
            run["rev"] += 1
            bump()
        STOPS.discard(run["id"])
        persist(run["project"])


def start_run(
    project: str, flow_id: str, node: str = "", trig: dict | None = None
) -> dict:
    """Start a flow from a trigger node ("" = its first one that kind of trigger fits: manual); a toast says if it cannot."""
    if project not in PROJECTS:
        return toast("err", f"unknown project: {project}")
    doc = load(project)
    flow = next((f for f in doc["flows"] if f["id"] == flow_id), None)
    if not flow:
        return toast("err", "unknown flow")
    trig = trig or {"kind": "manual"}
    n = next(
        (
            n
            for n in flow["nodes"]
            if n["type"] == "trigger"
            and (n["id"] == node if node else n["kind"] == trig["kind"])
        ),
        None,
    )
    if not n:
        return toast("err", "This flow has no trigger to run from")
    with _lock:
        _next["run"] += 1
        rid = f"{int(time.time())}-{_next['run']}"
        steps = {
            x["id"]: {"state": "pending", "t0": 0, "ms": 0, "out": "", "chat": 0}
            for x in flow["nodes"]
        }
        run = {
            "id": rid,
            "project": project,
            "flow": flow["id"],
            "flow_name": flow["name"],
            "at": time.time(),
            "ms": 0,
            "state": "running",
            "trigger": trig | {"node": n["id"]},
            "steps": steps,
            "rev": 0,
        }
        runs_of(project).insert(0, run)
    persist(project)
    touch(run)
    threading.Thread(
        target=execute, args=(run, doc, flow, n["id"], trig), daemon=True
    ).start()
    return {}


def stop_run(project: str, rid: str) -> dict:
    """Stop a run: its agent steps are interrupted, a gate that waits ends."""
    if any(
        r["id"] == rid and r["state"] in ("running", "waiting")
        for r in runs_of(project)
    ):
        STOPS.add(rid)
    return {}


def gate(project: str, rid: str, node: str, allow: bool) -> dict:
    """Answer a gate that waits."""
    g = GATES.get((rid, node))
    if not g:
        return toast("err", "This gate is not waiting any more")
    g["allow"] = allow
    g["event"].set()
    return {}


# ---- triggers ----


def key_of(it: dict) -> str:
    """A task's name for the triggers: the file name stays when it moves to done/."""
    return f"{it['scope']}:{it['name']}"


def project_of_scope(scope: str) -> str | None:
    """The project a task scope (a project or one of its repos) belongs to."""
    p = scope.split("/")[0]
    return p if p in PROJECTS else "" if "" in PROJECTS else None


def busy(project: str, flow_id: str, key: str) -> bool:
    """A run of the flow for the same task is going."""
    return any(
        r["flow"] == flow_id
        and r["state"] in ("running", "waiting")
        and r["trigger"].get("key") == key
        for r in runs_of(project)
    )


def fire_tasks(known: dict[str, dict[str, str]]) -> None:
    """Start the flows whose task trigger fits a task that moved into its column since the last look (known: the states then)."""
    now: dict[str, dict[str, str]] = {}
    items = work.items_json()
    for it in items:
        if (p := project_of_scope(it["scope"])) is not None:
            now.setdefault(p, {})[key_of(it)] = it["state"]
    for p in now:
        if p not in known:  # a project just seen: its tasks are not moves
            continue
        for it in items:
            k = key_of(it)
            if project_of_scope(it["scope"]) != p or known[p].get(k) == it["state"]:
                continue
            mute = MUTED.get((p, it["name"]))
            if mute and mute == (it["state"], mute[1]) and time.time() - mute[1] < MUTE:
                continue
            for f in load(p)["flows"]:
                for n in f["nodes"] if f["on"] else ():
                    if (
                        n["type"] == "trigger"
                        and n["kind"] == "task"
                        and n["column"] == it["state"]
                        and not busy(p, f["id"], k)
                    ):
                        start_run(
                            p,
                            f["id"],
                            n["id"],
                            {
                                "kind": "task",
                                "key": k,
                                "task": {
                                    x: it[x]
                                    for x in ("title", "path", "state", "id", "scope")
                                },
                            },
                        )
    known.clear()
    known.update(now)


def fire_clock(fired: set[tuple], tm: time.struct_time) -> None:
    """Start the flows whose schedule trigger says this minute (once a minute)."""
    hm = time.strftime("%H:%M", tm)
    for p in list(PROJECTS):
        for f in load(p)["flows"] if PROJECTS.get(p) else ():
            for n in f["nodes"] if f["on"] else ():
                if (
                    n["type"] == "trigger"
                    and n["kind"] == "schedule"
                    and n["time"] == hm
                    and (n["days"] == "daily" or tm.tm_wday < 5)
                    and (p, f["id"], n["id"], time.strftime("%Y%m%d", tm), hm)
                    not in fired
                ):
                    fired.add((p, f["id"], n["id"], time.strftime("%Y%m%d", tm), hm))
                    start_run(p, f["id"], n["id"], {"kind": "schedule", "at": hm})
    if len(fired) > 500:
        fired.clear()


def loop() -> None:
    """Look at the tasks and the clock every few seconds, and start the flows they fire."""
    known: dict[str, dict[str, str]] = {}
    seen, fired = -1, set()
    while True:
        time.sleep(EVERY)
        try:
            if seen != work._files["n"] or not known:
                seen = work._files["n"]
                if not known:  # the first look only learns
                    for it in work.items_json():
                        if (p := project_of_scope(it["scope"])) is not None:
                            known.setdefault(p, {})[key_of(it)] = it["state"]
                    known.update({p: known.get(p, {}) for p in PROJECTS})
                else:
                    fire_tasks(known)
            for p in PROJECTS:  # a project opened later: learn its tasks without firing
                known.setdefault(
                    p,
                    {
                        k: it["state"]
                        for it in work.items_json()
                        if project_of_scope(it["scope"]) == p
                        for k in [key_of(it)]
                    },
                )
            fire_clock(fired, time.localtime())
        except Exception as e:  # noqa: BLE001 (a bad flow file must not end the loop)
            print(f"flow loop: {e!r}", flush=True)


# ---- to the pages ----


def agents_info() -> list[dict]:
    """The agents a role can use, with the permission modes of each."""
    from dash.ext import ai

    return [
        {
            "name": a.name,
            "label": a.label,
            "icon": a.icon,
            "color": a.color,
            "modes": list(a.modes),
            "here": bool(a.make and (not a.program or ai.here(a))),
        }
        for a in AGENTS.values()
        if a.make
    ]


def chart(q: dict) -> dict:
    """The chart of a project with its runs and what the nodes can choose from."""
    project = q.get("project", [""])[0]
    if project not in PROJECTS:
        raise ValueError(f"unknown project: {project}")
    cols = {s: 0 for s in work.STATES}
    for it in work.items_json():
        if project_of_scope(it["scope"]) == project and it["state"] in cols:
            cols[it["state"]] += 1
    rs = [r for r in repos.repos() if r.split("/")[0] == project or not project]
    return {
        "name": PROJECTS[project].name,
        "doc": load(project),
        "runs": copy.deepcopy(runs_of(project)),
        "agents": agents_info(),
        "repos": [r.rpartition("/")[2] for r in rs],
        "columns": cols,
        "default": default_agent(),
        "file": str(path_of(project)),
    }


def models(q: dict) -> dict:
    """The models an agent offers (for a role's pick): the same list the chat picker shows."""
    project, which = (
        q.get("project", [""])[0],
        q.get("agent", [""])[0] or default_agent(),
    )
    if project not in PROJECTS or which not in AGENTS:
        return {"models": []}
    return chat.chat_models(chat.Chat(0, project, PROJECTS[project], which, ""), False)


def save(q: dict) -> dict:
    """Keep a project's chart; the page sends it whole."""
    project = str(q.get("project", ""))
    if project not in PROJECTS:
        return toast("err", f"unknown project: {project}")
    try:
        doc = clean(q.get("doc"))
        save_doc(project, doc)
    except (ValueError, TypeError, KeyError, IndexError, OSError) as e:
        return toast("err", "The chart was not saved", str(e))
    return {"doc": doc}


def sse(client: dict) -> list[tuple[str, dict]]:
    """A run that is new to a page or changed: its whole self (COND held). What a page finds when it connects is only the runs
    that go on; the rest it asks for with GET /flow."""
    first = "flow" not in client
    sent: dict[str, int] = client.setdefault("flow", {})
    msgs = []
    for p in list(RUNS):
        for r in RUNS[p]:
            if sent.get(r["id"]) != r["rev"]:
                if not first or r["state"] in ("running", "waiting"):
                    msgs.append(("flow", copy.deepcopy(r)))
                sent[r["id"]] = r["rev"]
    return msgs


def stop() -> None:
    """Before a self-reload: the runs end (the files keep them as stopped)."""
    for p in list(RUNS):
        for r in RUNS[p]:
            if r["state"] in ("running", "waiting"):
                r["state"] = "stopped"
        persist(p)


THREADS = [loop]
GET = {"/flow": chart, "/flow/models": models}
POST = {
    "/flow/save": save,
    "/flow/run": lambda q: start_run(
        str(q.get("project", "")), str(q.get("flow", "")), str(q.get("node", ""))
    ),
    "/flow/stop": lambda q: stop_run(str(q.get("project", "")), str(q.get("run", ""))),
    "/flow/gate": lambda q: gate(
        str(q.get("project", "")),
        str(q.get("run", "")),
        str(q.get("node", "")),
        bool(q.get("allow")),
    ),
}
