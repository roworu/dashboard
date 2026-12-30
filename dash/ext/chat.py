"""Chats: agent tabs. A coding agent (Claude Code, Codex, any ACP agent) runs as the user's own program, spoken to without a
terminal (dash/agents/); what it says and does is kept as the items of a chat (dash/transcript.py) and drawn by the page
(web/chat.js): text, tool calls, and the permissions it asks for, with buttons. No screen reading: the state of a tab (working,
asks you, idle) is what the agent says. This is Void's way (github.com/voideditor/void, docs/README_api.md).

An agent's adapter is built with a chat's first message and ends with the tab, the project or the server. The agent keeps its
own record of the conversation; the chat keeps its session id and its items (STATE_DIR/chats/<project>/<id>.json), so after a
restart the tab is as it was and the next message continues the session. A message sent while a turn runs waits and goes out
when it ends; Stop interrupts the turn. Agent tabs are started here too (POST /agent, the buttons, MCP tab_new)."""

import json
import os
import re
import secrets
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from dash.agents import Adapter, Ctx, Link
from dash.agents.rpc import RpcError
from dash.core import AGENTS, COND, PROJECTS, STATE_DIR, agent, bump, conf, hook, mcp_server, project_of, rules, run, set_setting, setting, target, toast
from dash.transcript import Transcript

CONF = conf(__name__)
TREES = STATE_DIR / "worktrees"  # <project>/<repo>-<hex>: the git worktree of a repo chat; a closed chat's moves to <project>/.archived
DIR = STATE_DIR / "chats"  # <project>/<id>.json: a chat's tab and its items (mode 600: the conversation)
PREFIX = "chat-"  # a chat's session name: what DASHBOARD_TAB and a child's parent say
CHATS: dict[int, "Chat"] = {}
_next = {"id": 0}
CATALOG: dict[str, tuple[float, list[dict]]] = {}  # agent -> (when, the models its account offers: agents.model_entry)
CATALOG_FOR: dict[str, list[str]] = {}  # agent -> the command its list was asked with: another login lists other models
CATALOG_TTL = 600  # seconds a list of models is kept
_asking: dict[str, threading.Lock] = {}  # agent -> one at a time asks it for its models
_writing = threading.Lock()  # one write of a chat's file at a time: they share a temporary file


@dataclass
class Chat:
    id: int
    project: str
    cwd: Path
    agent: str  # core.AGENTS key
    title: str  # the tab's name unless the user gave one
    tr: Transcript = field(default_factory=Transcript)
    name: str = ""  # given by the user; "" = title
    desc: str = ""  # a short note, given by the user
    parent: str = ""  # session of the tab that started it (MCP tab_new)
    born: float = 0.0
    active: float = 0.0  # the last message: the user's, or the end of the agent's turn
    adapter: Adapter | None = None  # the agent's, made with the first message; None between runs of the server
    link: "ChatLink | None" = None
    queue: list[str] = field(default_factory=list)  # messages waiting for the turn to end (not in the chat yet: they show under it)
    model: str = ""  # picked by the user, the id of a catalog entry; "" = the agent's own choice
    effort: str = ""  # picked by the user, one of the model's efforts; "" = the agent's own choice
    rev: int = 0  # changes of what the tab shows besides its items
    role: str = ""  # a flow's agent role: text added to the system prompt ("" = none)
    tools: list[str] | None = None  # the MCP servers it gets, by name (None = all)
    tree: str = ""  # the repo folder whose worktree is this chat's cwd ("" = none)
    lock: threading.RLock = field(default_factory=threading.RLock)

    @property
    def session(self) -> str:
        """Its name for DASHBOARD_TAB and for the tabs it starts."""
        return f"{PREFIX}{self.id}"


class ChatLink(Link):
    """What an adapter reports to: its chat's transcript, under the server's lock."""

    def __init__(self, c: Chat) -> None:
        self.c, self.transcript, self.dead = c, c.tr, False

    @property
    def live(self) -> bool:
        return not self.dead

    def apply(self, fn) -> None:
        with COND:
            fn(self.c.tr)
            self.c.rev += 1
            bump()

    def ended(self) -> None:
        turn_end(self.c)

    def exited(self, code: int, err: str) -> None:
        on_exit(self.c, code, err)

    def learned(self, model: str, efforts: list[str], default: str) -> None:
        learn(self.c.agent, model, efforts, default)


def new_id() -> int:
    """The next chat number: above every chat kept on disk too."""
    with COND:
        if not _next["id"]:
            _next["id"] = max([int(f.stem) for f in DIR.glob("*/*.json") if f.stem.isdigit()] + [0])
        _next["id"] += 1
        return _next["id"]


def changed(c: Chat) -> None:
    """The tab's state changed: wake the pages (COND held by the caller or not)."""
    with COND:
        c.rev += 1
        bump()


def folder(project: str) -> Path:
    """Where a project's chats are kept (single mode, an agent's MCP server and tests, has the slug \"\")."""
    return DIR / (project or "_")


def file_of(c: Chat) -> Path:
    """Where the chat is kept."""
    return folder(c.project) / f"{c.id}.json"


def save(c: Chat) -> None:
    """Keep the chat (written whole, then moved into place: a reader never sees half of it)."""
    with COND:
        d = {"project": c.project, "cwd": str(c.cwd), "agent": c.agent, "title": c.title, "name": c.name, "desc": c.desc, "parent": c.parent,
             "born": c.born, "active": c.active, "pick_model": c.model, "pick_effort": c.effort, "role": c.role, "tools": c.tools, "tree": c.tree} | c.tr.dump()
    f = file_of(c)
    try:
        with _writing:
            f.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps(d))
            tmp.chmod(0o600)
            tmp.replace(f)
    except OSError as e:
        print(f"chat {c.id}: not saved: {e}", flush=True)


# ---- the agent of a chat ----


def agent_env() -> dict[str, str]:
    """The environment of an agent's program: the server's, less the variables of a Claude Code it may run in."""
    return {k: v for k, v in os.environ.items() if not k.startswith("CLAUDECODE")}


def custom_cmd(agent: str, argv: list[str]) -> list[str]:
    """The agent's command line as Settings sets it (ai: command, login)."""
    for f in hook("agent_cmd"):
        argv = f(agent, argv)
    return argv


def role_file(c: Chat) -> Path:
    """The system prompt file of a chat that has a role, next to the project's (core.rules)."""
    return rules(c.project).with_name(f"{rules(c.project).stem}-chat{c.id}.md")


def context(c: Chat) -> Ctx:
    """What the chat's agent runs with: the project's system prompt, the dashboard's MCP tools and those added in the MCP
    view, the command line saved in Settings, and where it was (its session, its permission mode)."""
    ag = AGENTS[c.agent]
    system = next((f(c.project) for f in hook("agent_system")), "")
    file = next((f(c.project) for f in hook("agent_rules")), None)
    if c.role:  # the role goes below the project's prompt, in a file of its own (Claude takes its system prompt by file)
        system += f"\n## Your role\n\n{c.role}\n"
        file = role_file(c)
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(system)
    # Settings → AI agent: "Dashboard tools". The server learns its tab from its own environment (tab_new, report_back).
    servers = {} if c.agent in setting("mcp_off", []) else {"dashboard": mcp_server(c.project) | {"env": {"DASHBOARD_TAB": c.session, "DASHBOARD_PARENT": c.parent}}}
    for f in hook("agent_mcp"):  # ai: servers added in the MCP view
        servers |= f(c.agent)
    if c.tools is not None:
        servers = {k: v for k, v in servers.items() if k in c.tools}

    def custom(argv: list[str]) -> list[str]:
        return custom_cmd(c.agent, argv)

    env = agent_env() | {"DASHBOARD_TAB": c.session, "DASHBOARD_PARENT": c.parent}
    return Ctx(ag.name, c.project, c.cwd, c.session, c.parent, system, file, servers, env, custom, c.tr.mode, c.tr.session_id, c.model, c.effort)


def fail(c: Chat, text: str) -> None:
    """End the turn with a note that says why."""
    with COND:
        c.tr.abort(text)
        c.rev += 1
        bump()


def ensure(c: Chat) -> Adapter | None:
    """The chat's adapter, made now if it has none; None (and a note) if it cannot be."""
    if c.adapter:
        return c.adapter
    if not c.cwd.is_dir():
        fail(c, f"The folder is gone: {c.cwd}")
        return None
    if c.agent not in AGENTS or not AGENTS[c.agent].make:
        fail(c, f"{c.agent} is not available.")
        return None
    try:
        link = ChatLink(c)
        c.adapter, c.link = AGENTS[c.agent].make(context(c), link), link
    except (OSError, KeyError, ValueError) as e:
        fail(c, f"Cannot start {AGENTS[c.agent].label}: {e}")
        return None
    return c.adapter


def on_exit(c: Chat, code: int, err: str) -> None:
    """The adapter's process ended by itself."""
    with c.lock:
        with COND:
            c.tr.bg = []  # they ended with the process
            if c.tr.turn or c.tr.asks:
                c.tr.abort(f"The agent stopped ({code}). {err[-400:]}".strip())
            elif code and err:
                c.tr.note(f"The agent exited ({code}). {err[-400:]}", "err")
            c.rev += 1
            bump()
        c.queue.clear()
    save(c)


def turn_end(c: Chat) -> None:
    """A turn ended: keep the chat, and send the message that waited."""
    c.active = int(time.time())
    with c.lock:
        if c.queue and c.adapter:
            text = c.queue.pop(0)
            with COND:
                c.tr.user(text)
                c.rev += 1
                bump()
            if not deliver(c, text):
                fail(c, "The message was not delivered: the agent is not running.")
    save(c)


def deliver(c: Chat, text: str) -> bool:
    """Hand a message to the adapter; False (and a note, if it is an error to say) if it cannot take it."""
    adapter = ensure(c)
    if not adapter:
        return False
    try:
        return adapter.send(text)
    except (OSError, ValueError) as e:
        fail(c, f"Cannot start {AGENTS[c.agent].label}: {e}")
        return False


def send(c: Chat, text: str) -> dict:
    """The user's message: sent now, or when the turn in progress ends."""
    text = text.strip()
    if not text:
        return {}
    with c.lock:
        c.active = int(time.time())
        if c.tr.turn or c.queue:  # the turn's end sends it (in order)
            c.queue.append(text)
            changed(c)
            return {}
        with COND:
            c.tr.user(text)
        if c.tree and sum(i["k"] == "user" for i in c.tr.items) == 1:
            name_branch(c, text)
        if not deliver(c, text) and c.tr.turn:
            fail(c, "The message was not delivered: the agent is not running.")
        changed(c)
    return {}


def unqueue(c: Chat, i: int) -> dict:
    """Take back a message that waits."""
    with c.lock:
        if 0 <= i < len(c.queue):
            del c.queue[i]
    changed(c)
    return {}


def interrupt(c: Chat) -> dict:
    """Interrupt the turn in progress; waiting messages go out after it."""
    with c.lock:
        if c.tr.turn and c.adapter:
            c.tr.stopping = True
            c.adapter.interrupt()
    return {}


def answer(c: Chat, req: str, allow: bool, always: bool = False, text: str = "", answers: dict | None = None) -> dict:
    """The user's answer to a permission the agent asks for. A question (AskUserQuestion) is answered with `answers`
    {question: chosen option}; always: also what the agent suggests, so it does not ask again."""
    with c.lock:
        with COND:
            ask = c.tr.answer(req, "allowed" if allow else "denied")
            c.rev += 1
            bump()
        if not ask or not c.adapter:
            return toast("err", "That question is not waiting any more")
        c.adapter.answer(req, allow, ask["input"] | ({"answers": answers} if answers is not None else {}), ask["sug"] if always else None, text)
    return {}


def set_mode(c: Chat, mode: str) -> dict:
    """What the agent asks for: every tool, no file edits, or a plan only (the agent's own modes)."""
    modes = AGENTS[c.agent].modes if c.agent in AGENTS else ()
    if mode not in modes:
        return toast("err", f"unknown mode: {mode}")
    with c.lock:
        adapter = ensure(c)
        if not adapter:
            return toast("err", "Cannot start the agent")
        adapter.set_mode(mode)
        with COND:
            c.tr.mode = mode
    changed(c)
    return {}


def models(c: Chat, fresh: bool = False) -> list[dict]:
    """The models the chat's agent offers the account (agents.model_entry), kept for a while: asking starts the agent's program, which
    takes a moment. [] for an agent that has no list. ValueError (in the user's words) if it cannot say."""
    ag = AGENTS.get(c.agent)
    if not ag or not ag.models:
        return []
    with _asking.setdefault(ag.name, threading.Lock()):  # two pages asking at once ask the agent once
        hit, how = CATALOG.get(ag.name), custom_cmd(ag.name, [ag.name])
        if hit and not fresh and time.time() - hit[0] < CATALOG_TTL and CATALOG_FOR.get(ag.name, how) == how:
            return hit[1]
        try:
            found = ag.models(context(c))
        except (RpcError, OSError, ValueError, KeyError, TypeError) as e:
            raise ValueError(f"Cannot list the models of {ag.label}: {e}") from e
        CATALOG[ag.name], CATALOG_FOR[ag.name] = (time.time(), found), how
        return found


def learn(agent: str, model: str, efforts: list[str], default: str) -> None:
    """An agent said the efforts of a model (ACP agents say them for the model a session is on): add them to its list of models."""
    hit = CATALOG.get(agent)
    for m in hit[1] if hit and model else ():
        if m["id"] == model and efforts and (m["efforts"] != efforts or (default and m["effort"] != default)):
            m["efforts"], m["effort"] = list(efforts), default or m["effort"]


def pick(c: Chat, model: str, effort: str) -> dict:
    """The user's model and effort for the chat ("" = the agent's own choice). The model has to be one the agent lists; an effort it
    does not take is dropped. The agent's process takes them at once if it can (Claude Code), else with the next turn."""
    try:
        found = models(c) if model else []
    except ValueError as e:
        return toast("err", str(e))
    entry = next((m for m in found if m["id"] == model), None)
    if model and found and not entry:
        return toast("err", f"{AGENTS[c.agent].label} does not offer the model {model} to this account")
    if effort and effort not in (entry["efforts"] if entry else []):
        effort = ""
    with c.lock:
        c.model, c.effort = model, effort
        if c.adapter:
            c.adapter.set_model(model, effort)
    changed(c)
    save(c)
    return {}


FILE_SHOWN = 20000  # characters of a context file the panel can unfold


def read_file(path: str) -> str:
    """The start of a file, for the context panel; "" if it cannot be read."""
    try:
        return Path(path).read_text(errors="replace")[:FILE_SHOWN]
    except OSError:
        return ""


LOAD_ORDER = ["Managed", "User", "Project", "Local", "AutoMem", "TeamMem"]  # the types of Claude's memory files, as it loads them


def chat_context(c: Chat, fresh: bool) -> dict:
    """How full the chat's context window is and what fills it (Transcript.set_context), None if the agent has not said; fresh: ask the agent
    now (it can only while its process runs)."""
    adapter = c.adapter
    if fresh and adapter and adapter.alive:
        adapter.refresh_context()
    x = c.tr.context
    if not x:
        return {"context": None}
    ctx = context(c)
    rank = lambda f: LOAD_ORDER.index(f["type"]) if f.get("type") in LOAD_ORDER else len(LOAD_ORDER)
    files = [{**f, "text": read_file(f["path"])} for f in sorted(x.get("files") or [], key=rank)]  # a stable sort: the agent's own order holds inside a type
    if ctx.system:  # what the dashboard adds to the agent is not a file to it, so it is not in its list
        files.insert(0, {"path": str(ctx.system_file or "system prompt"), "type": "Dashboard", "text": ctx.system[:FILE_SHOWN], "tokens": len(ctx.system) // 4, "approx": True})  # a guess: 4 characters a token
    return {"context": {**x, "files": files}}


def chat_models(c: Chat, fresh: bool) -> dict:
    """The models for the picker: {models}, or {models: [], error} in the user's words."""
    try:
        return {"models": models(c, fresh)}
    except ValueError as e:
        return {"models": [], "error": str(e)}


def close(c: Chat) -> dict:
    """End the tab: its agent's process, and what is kept of it."""
    with COND:
        CHATS.pop(c.id, None)
        bump()
    with c.lock:
        adapter, c.adapter = c.adapter, None
        if c.link:
            c.link.dead = True
    if adapter:
        adapter.close(1.0)
    file_of(c).unlink(missing_ok=True)
    if c.role:
        role_file(c).unlink(missing_ok=True)
    if c.tree:
        drop_tree(c)
    return {}


def make_tree(repo: Path, project: str) -> Path:
    """A new worktree of `repo` on the branch agent/<hex> (renamed from the first message, name_branch), from its HEAD; ValueError if git fails."""
    h = secrets.token_hex(2)
    path = TREES / project / f"{repo.name}-{h}"
    code, out = run(["git", "worktree", "add", "-b", f"agent/{h}", str(path)], repo)
    if code:
        raise ValueError(f"no worktree: {out.strip()[-300:]}")
    return path


def name_branch(c: Chat, text: str) -> None:
    """Rename the worktree's branch agent/<hex> after the first words of the chat's first message: <words>-<hex>. Another name stays."""
    code, cur = run(["git", "branch", "--show-current"], c.cwd)
    words = re.findall(r"[a-z0-9]+", text.lower())[:5]
    if code == 0 and cur.startswith("agent/") and words:
        run(["git", "branch", "-m", cur, f"{'-'.join(words)[:40].strip('-')}-{cur[6:]}"], c.cwd)  # fails if the name is taken: the old one stays


def drop_tree(c: Chat) -> None:
    """Archive the chat's worktree (and keep its branch): move it to <project>/.archived, so nothing is lost."""
    dest = TREES / c.project / ".archived" / c.cwd.name
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        dest = dest.with_name(f"{dest.name}-{int(time.time())}")
    run(["git", "worktree", "move", str(c.cwd), str(dest)], Path(c.tree))


def rename(c: Chat, name: str) -> dict:
    """Name a tab (\"\" = its title)."""
    c.name = name.strip()[:80]
    changed(c)
    save(c)
    return {}


def describe(c: Chat, desc: str) -> dict:
    """Set a tab's short note (\"\" = none)."""
    c.desc = " ".join(desc.split())[:120]
    changed(c)
    save(c)
    return {}


def get(i: int) -> Chat:
    """A chat by number; ValueError if there is none (the page shows it as an error)."""
    if i not in CHATS:
        raise ValueError(f"unknown chat: {i}")
    return CHATS[i]


# ---- starting a tab ----


def start_agent(kind: str, name: str, extra: str, which: str = "", project: str = "", parent: str = "", worktree: bool | None = None) -> dict:
    """Start an agent tab (the default agent, or `which`) for a target; every call starts a new chat. The tab belongs to the
    project its folder is in, else to `project` or the first one (a PR whose repo is not cloned). parent: the session of the
    agent tab that asked for it (MCP tab_new). worktree: a repo tab works in its own git worktree (None: [chat] worktrees)."""
    ag = AGENTS.get(which) or agent()
    if not ag:
        return toast("err", "No coding agent extension is enabled")
    if kind == "root" and not name:  # the project's folder: the one asked for, else the first
        name = project if project in PROJECTS else next(iter(PROJECTS), "")
    try:
        t = target(kind, name)
    except ValueError as e:
        return toast("err", str(e))
    project = project_of(t.cwd) or (project if project in PROJECTS else next(iter(PROJECTS), None))
    if project is None:
        return toast("err", "Open a project first")
    title = ag.name if kind == "root" else t.name or t.title
    cwd = t.cwd or PROJECTS[project]
    prompt = " ".join(x for x in (t.prompt, extra.strip()) if x)
    tree = ""
    if kind == "repo" and (CONF.get("worktrees", False) if worktree is None else worktree):
        try:
            tree, cwd = str(cwd), make_tree(cwd, project)
        except ValueError as e:
            return toast("err", str(e))
    c = Chat(new_id(), project, cwd, ag.name, title, parent=parent, born=int(time.time()), tree=tree)
    with COND:
        CHATS[c.id] = c
        bump()
    save(c)
    if prompt:
        send(c, prompt)
    return toast("info", f"Started {ag.label}: {title}", str(cwd), chat=c.id)


def start_role(project: str, which: str, cwd: Path, title: str, text: str, role: str = "", mode: str = "", model: str = "", effort: str = "",
               tools: list[str] | None = None, parent: str = "") -> Chat:
    """Start a chat for a flow's agent step: the agent `which` in `cwd` with a role, a permission mode, a model, an effort and the
    MCP servers it may use, and send it `text`. ValueError if the agent is not here."""
    ag = AGENTS.get(which)
    if not ag or not ag.make:
        raise ValueError(f"{which or 'no agent'} is not available")
    c = Chat(new_id(), project, cwd, ag.name, title, parent=parent, born=int(time.time()), model=model, effort=effort, role=role, tools=tools)
    c.tr.mode = mode if mode in ag.modes else ""
    with COND:
        CHATS[c.id] = c
        bump()
    save(c)
    send(c, text)
    return c


def use_agent(name: str) -> dict:
    """Make `name` the agent for every AI action; all open pages follow."""
    if name not in AGENTS:
        return toast("err", f"unknown agent: {name}")
    set_setting("agent", name)
    with COND:
        bump()
    return toast("info", f"{AGENTS[name].label} is now the agent for all AI actions")


def report(project: str, frm: str, to: str, message: str) -> dict:
    """A child tab's report (MCP report_back) for its parent: a message to the parent's chat."""
    c = next((c for c in CHATS.values() if c.project == project and c.session == to), None)
    if not c:
        return toast("err", "The tab that started this one is closed")
    send(c, f"Report from {tab_label(project, frm) or frm}:\n{message}")
    return toast("info", f"Reported to {c.name or c.title}")


def tab_label(project: str, session: str) -> str:
    """A chat tab's name for a report, \"\" if the session is not a chat of the project."""
    c = next((c for c in CHATS.values() if c.project == project and c.session == session), None)
    return f"{c.name or c.title} (chat {c.id})" if c else ""


# ---- the server's life ----


def project_open(project: str) -> None:
    """Take back the chats kept for a project: tabs as they were, no process until the next message."""
    for f in sorted(folder(project).glob("*.json")) if folder(project).is_dir() else ():
        try:
            d = json.loads(f.read_text())
            if int(f.stem) in CHATS or d["agent"] not in AGENTS or not AGENTS[d["agent"]].make:
                continue
            c = Chat(int(f.stem), project, Path(d["cwd"]), d["agent"], str(d["title"]), Transcript.load(d), str(d.get("name", "")), str(d.get("desc", "")),
                     str(d.get("parent", "")), float(d.get("born") or 0), float(d.get("active") or 0), model=str(d.get("pick_model", "")), effort=str(d.get("pick_effort", "")), role=str(d.get("role", "")),
                     tools=[str(t) for t in d["tools"]] if isinstance(d.get("tools"), list) else None, tree=str(d.get("tree", "")))
        except (OSError, ValueError, KeyError, TypeError) as e:
            print(f"chat {f}: not read: {e!r}", flush=True)
            continue
        with COND:
            CHATS[c.id] = c
            _next["id"] = max(_next["id"], c.id)
            bump()


def project_close(project: str) -> None:
    """A project was closed: end its chats."""
    for c in [c for c in CHATS.values() if c.project == project]:
        close(c)


def stop() -> None:
    """Before a self-reload (COND held): end the agents and keep the chats. A turn in progress is cut off."""
    for c in CHATS.values():
        if c.adapter and (c.adapter.alive or c.tr.turn):
            if c.tr.turn or c.tr.asks:
                c.tr.abort("The dashboard restarted: this turn was cut off. Send a message to go on.", "warn")
            c.link.dead = True
            c.adapter.terminate()
        save(c)


# ---- to the pages ----


def meta(c: Chat) -> dict:
    """What a tab shows besides its items."""
    ag = AGENTS.get(c.agent)
    return {"id": c.id, "project": c.project, "cwd": str(c.cwd), "agent": c.agent, "title": c.title, "session": c.session, "parent": c.parent,
            "name": c.name, "desc": c.desc, "st": c.tr.state, "alive": bool(c.adapter and c.adapter.alive), "born": c.born, "active": c.active,
            "model": c.tr.model, "pick": {"model": c.model, "effort": c.effort}, "ctx": c.tr.context and {k: c.tr.context[k] for k in ("used", "size", "percent")}, "bg": c.tr.bg, "mode": c.tr.mode, "queue": list(c.queue), "modes": list(ag.modes) if ag else []}


def sse(client: dict) -> list[tuple[str, dict]]:
    """Chat events for one page: a chat that is new to it, or changed, with the items changed since, and the agent every AI
    action uses when it changed; COND held."""
    sent: dict[int, tuple[int, int]] = client.setdefault("chats", {})
    msgs = []
    for c in list(CHATS.values()):
        seen = sent.get(c.id)
        if seen != (c.tr.seq, c.rev):
            msgs.append(("chat", meta(c) | {"items": c.tr.since(seen[0] if seen else -1), "all": seen is None}))
            sent[c.id] = (c.tr.seq, c.rev)
    for i in [i for i in sent if i not in CHATS]:
        del sent[i]
        msgs.append(("chat_closed", {"id": i}))
    ag = agent()
    if client.get("agent") != (ag and ag.name):
        client["agent"] = ag and ag.name
        msgs.append(("agent", {"name": client["agent"]}))
    return msgs


HELP = [["New line in an agent", "Shift + Enter", "Shift + Enter"]]  # keys of the composer, for the table in Settings
POST = {
    "/agent": lambda q: start_agent(q.get("kind", ""), q.get("name", ""), q.get("extra", ""), q.get("agent", ""), str(q.get("project", "")), str(q.get("parent", "")), q.get("worktree")),
    "/agent/report": lambda q: report(str(q["project"]), str(q["from"]), str(q["to"]), str(q["message"])),
    "/agent/use": lambda q: use_agent(str(q.get("agent", ""))),
    "/chat/send": lambda q: send(get(int(q["id"])), str(q.get("text", ""))),
    "/chat/stop": lambda q: interrupt(get(int(q["id"]))),
    "/chat/unqueue": lambda q: unqueue(get(int(q["id"])), int(q["index"])),
    "/chat/answer": lambda q: answer(get(int(q["id"])), str(q["req"]), bool(q.get("allow")), bool(q.get("always")), str(q.get("text", "")),
                                     q.get("answers") if isinstance(q.get("answers"), dict) else None),
    "/chat/mode": lambda q: set_mode(get(int(q["id"])), str(q.get("mode", ""))),
    "/chat/models": lambda q: chat_models(get(int(q["id"])), bool(q.get("fresh"))),
    "/chat/context": lambda q: chat_context(get(int(q["id"])), bool(q.get("fresh"))),
    "/chat/model": lambda q: pick(get(int(q["id"])), str(q.get("model", "")), str(q.get("effort", ""))),
    "/chat/close": lambda q: close(get(int(q["id"]))),
    "/chat/rename": lambda q: rename(get(int(q["id"])), str(q.get("name", ""))),
    "/chat/describe": lambda q: describe(get(int(q["id"])), str(q.get("desc", ""))),
}
