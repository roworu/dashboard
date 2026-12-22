"""MCP server (stdio, JSON-RPC lines) with the task and note tools of one project: dashboard.py --mcp <project folder>.

Agent tabs get it (core.Agent.tools: claude --mcp-config, pi templates/pi-mcp.ts). The tools are the actions in
dash/notes.py. The scope defaults to the repo the agent runs in (its folder), else the project. tab_new asks the
running server (core.SERVER_FILE) to start another agent tab under this one; a tab started so gets report_back, which
sends its results to that tab. The agent's tmux session sets DASHBOARD_TAB and DASHBOARD_PARENT (terminals.spawn)."""

import json
import os
import select
import sys
import urllib.request
from pathlib import Path

from dash import core, notes, projects
from dash.ext import work
from dash.ext.repos import repos

INSTRUCTIONS = """Tasks and knowledge base pages of this dashboard project. Use these tools, not file edits, to create
tasks and pages and to change a task's status; edit an existing task or page as a plain file, then run `check` with fix.
A task is a checklist of work with a number (#12): next steps and follow-ups go into a task, never into a page.
A page holds what stays true (how things work, decisions and why, gotchas), not a log of what a session did."""
RESTART_EVERY = 5  # seconds between checks for new code while idle
REPO = {"type": "string", "description": "a repo name, \"\" for the project; default: the repo this agent runs in"}
TAGS = {"type": "string", "description": "comma separated"}
TOOLS = {
    "task_list": ("Open tasks: number, state, steps done, path, title.",
                  {"repo": REPO | {"description": REPO["description"] + "; \"*\" for all"}, "all": {"type": "boolean", "description": "done ones too"}}, []),
    "task_new": ("Write a new task; returns its number and path.",
                 {"title": {"type": "string"}, "body": {"type": "string", "description": "markdown under the title: `- [ ] step` lines, links to tickets, PRs, [[page-name]]"},
                  "status": {"type": "string", "enum": ["backlog", "todo", "doing"], "description": "board column (default todo); follow-ups: backlog"},
                  "tags": TAGS, "repo": REPO}, ["title"]),
    "task_status": ("Move a task to a board column. Set doing when you start; done moves it to done/ and fixes links to it.",
                    {"task": {"type": "string", "description": "its number (12 or #12) or path"},
                     "state": {"type": "string", "enum": list(work.STATES)}}, ["task", "state"]),
    "note_list": ("Knowledge base pages and the line that says what each is about.", {"repo": REPO | {"description": REPO["description"] + "; \"*\" for all"}}, []),
    "note_new": ("Write a new knowledge base page (one per topic) and link it from home; returns its path.",
                 {"title": {"type": "string"}, "body": {"type": "string", "description": "markdown under the title; the first line says what the page is about"},
                  "tags": TAGS, "repo": REPO}, ["title"]),
    "search": ("Search tasks (done ones too) and pages for all the words of a query, best first; shows matching lines.",
               {"query": {"type": "string", "description": "words, any case; each must appear"},
                "kind": {"type": "string", "enum": ["task", "note"], "description": "only tasks or only pages; default both"},
                "repo": REPO | {"description": "a repo name, \"\" for the project; default \"*\": all"}}, ["query"]),
    "tab_new": ("Start a new agent tab in the dashboard for one task. It works on its own, in a repo's folder, on a PR (it reads "
                "the PR first) or in the project folder, and calls report_back when done: its report arrives here as a message. "
                "Use it to hand off work to a repo or PR. It does not see this chat: give it all it needs.",
                {"kind": {"type": "string", "enum": ["repo", "pr", "root"], "description": "where it runs; root: the project folder"},
                 "name": {"type": "string", "description": "repo: its name; pr: [owner/]repo#n; root: \"\""},
                 "task": {"type": "string", "description": "what to do"},
                 "done_when": {"type": "string", "description": "the criteria that say the task is finished (e.g. tests pass, PR opened)"},
                 "context": {"type": "string", "description": "what it needs to know: tickets, links, decisions, constraints"}},
                ["kind", "task", "done_when"]),
    "report_back": ("Send your results to the agent tab that started you (with tab_new). Call it once its task is done, "
                    "or when you are blocked and need its answer.",
                    {"message": {"type": "string", "description": "what you did and found: results, changed files, PR links, open questions"}},
                    ["message"]),
    "check": ("Find format problems in all tasks and pages; fix repairs dates, status lines, task numbers and links from home.",
              {"fix": {"type": "boolean"}}, []),
}


def here() -> str:
    """The repo this server runs in (its folder is the agent's), else "" (the project)."""
    cwd = Path.cwd().resolve()
    return next((k for k, p in repos().items() if cwd == p.resolve() or p.resolve() in cwd.parents), "")


def server(route: str, q: dict) -> dict:
    """POST to the running dashboard (this project's tabs); its error notice is raised as notes.Fail."""
    try:
        srv = json.loads(core.SERVER_FILE.read_text())
    except (OSError, ValueError) as e:
        raise notes.Fail(f"the dashboard server is not running ({e})") from e
    folder = core.PROJECTS[""]
    q["project"] = next((p["slug"] for p in projects.load() if Path(p["path"]).expanduser().resolve() == folder), "")
    req = urllib.request.Request(f"http://127.0.0.1:{srv['port']}{route}", json.dumps(q).encode(),
                                 {"X-Token": srv["token"], "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            res = json.load(r)
    except OSError as e:
        raise notes.Fail(f"the dashboard server did not answer: {e}") from e
    t = res.get("toast", {})
    if t.get("kind") == "err":
        raise notes.Fail(" ".join(x for x in (t.get("title"), t.get("body")) if x))
    return res


def tab_new(kind: str, name: str, task: str, done_when: str, context: str = "") -> str:
    """Ask the running dashboard to start an agent tab under this one; its message is prompts/handoff.md."""
    message = core.prompt("handoff.md", task=task.strip(), done_when=done_when.strip(), context=context.strip() or "None.")
    res = server("/agent", {"kind": kind, "name": name, "extra": message, "parent": os.environ.get("DASHBOARD_TAB", "")})
    t = res.get("toast", {})
    return f"{t.get('title')} (tab {res.get('term')}, {t.get('body')}). It calls report_back when done: its report arrives here as a message."


def report_back(message: str) -> str:
    """Send a report to the agent tab that started this one."""
    to = os.environ.get("DASHBOARD_PARENT", "")
    if not to:
        raise notes.Fail("no tab started this one")
    return server("/agent/report", {"from": os.environ.get("DASHBOARD_TAB", ""), "to": to, "message": message})["toast"]["title"]


def run(name: str, a: dict) -> str:
    """Run one tool with its arguments; notes.Fail and bad arguments are raised."""
    repo = a.get("repo", here())
    scope = None if repo == "*" else repo
    s = lambda k: str(a.get(k, ""))
    return {
        "task_list": lambda: notes.task_list(scope, bool(a.get("all"))),
        "task_new": lambda: notes.task_new(s("title"), repo, s("status"), s("tags"), s("body")),
        "task_status": lambda: notes.task_status(s("task"), s("state")),
        "note_list": lambda: notes.note_list(scope),
        "note_new": lambda: notes.note_new(s("title"), repo, s("tags"), s("body")),
        "search": lambda: notes.search(s("query"), None if a.get("repo", "*") == "*" else a["repo"], s("kind")),
        "tab_new": lambda: tab_new(s("kind"), s("name"), s("task"), s("done_when"), s("context")),
        "report_back": lambda: report_back(s("message")),
        "check": lambda: notes.check(bool(a.get("fix"))),
    }[name]()


def call(name: str, a: dict) -> tuple[str, bool]:
    """Run one tool: (its text, True if it failed)."""
    try:
        return run(name, a), False
    except notes.Fail as e:
        return str(e), True
    except Exception as e:  # noqa: BLE001 (a broken tool must not stop the server)
        return f"{type(e).__name__}: {e}", True


def reply(m: dict) -> dict | None:
    """The answer to one JSON-RPC message; None for notifications."""
    if "id" not in m:
        return None
    method, p = m.get("method"), m.get("params") or {}
    if method == "initialize":
        res = {"protocolVersion": p.get("protocolVersion", "2025-06-18"), "capabilities": {"tools": {}},
               "serverInfo": {"name": "dashboard", "version": "1"}, "instructions": INSTRUCTIONS}
    elif method == "tools/list":
        res = {"tools": [{"name": n, "description": d, "inputSchema": {"type": "object", "properties": props, "required": req}}
                         for n, (d, props, req) in TOOLS.items() if n != "report_back" or os.environ.get("DASHBOARD_PARENT")]}
    elif method == "tools/call" and p.get("name") in TOOLS:
        text, err = call(p["name"], p.get("arguments") or {})
        res = {"content": [{"type": "text", "text": text}], "isError": err}
    elif method == "ping":
        res = {}
    else:
        return {"jsonrpc": "2.0", "id": m["id"], "error": {"code": -32601, "message": f"unknown method: {method}"}}
    return {"jsonrpc": "2.0", "id": m["id"], "result": res}


def serve() -> None:
    """Answer JSON-RPC messages, one per line, until stdin closes. On new code it restarts itself while idle: it keeps no
    state between messages, so the agent keeps its tools. Raw reads: a buffered stdin could hold a message exec would lose."""
    out, fd, buf, built = sys.stdout, sys.stdin.fileno(), b"", core.build()
    while True:
        if b"\n" not in buf:
            if not buf and not select.select([fd], [], [], RESTART_EVERY)[0]:
                if core.build() != built:
                    built = core.build()
                    if not core.run([sys.executable, "-c", "import dash.mcp"], core.TOOLS)[0]:  # broken code: keep this one
                        os.execv(sys.executable, sys.orig_argv)
                continue
            chunk = os.read(fd, 65536)
            if not chunk:
                return
            buf += chunk
            continue
        raw, buf = buf.split(b"\n", 1)
        line = raw.decode(errors="replace")
        try:
            m = json.loads(line)
        except ValueError:
            continue
        r = reply(m) if isinstance(m, dict) else None
        if r:
            out.write(json.dumps(r) + "\n")
            out.flush()
