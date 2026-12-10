"""MCP server (stdio, JSON-RPC lines) with the task and note tools of one project: dashboard.py --mcp <project folder>.

Agent tabs get it (core.Agent.tools: claude --mcp-config, pi templates/pi-mcp.ts). The tools are the actions in
dash/notes.py. The scope defaults to the repo the agent runs in (its folder), else the project."""

import json
import sys
from pathlib import Path

from dash import notes
from dash.ext import work
from dash.ext.repos import repos

INSTRUCTIONS = """Tasks and knowledge base pages of this dashboard project. Use these tools, not file edits, to create
tasks and pages and to change a task's status; edit an existing task or page as a plain file, then run `check` with fix.
A task is a checklist of work with a number (#12): next steps and follow-ups go into a task, never into a page.
A page holds what stays true (how things work, decisions and why, gotchas), not a log of what a session did."""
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
    "check": ("Find format problems in all tasks and pages; fix repairs dates, status lines, task numbers and links from home.",
              {"fix": {"type": "boolean"}}, []),
}


def here() -> str:
    """The repo this server runs in (its folder is the agent's), else "" (the project)."""
    cwd = Path.cwd().resolve()
    return next((k for k, p in repos().items() if cwd == p.resolve() or p.resolve() in cwd.parents), "")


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
                         for n, (d, props, req) in TOOLS.items()]}
    elif method == "tools/call" and p.get("name") in TOOLS:
        text, err = call(p["name"], p.get("arguments") or {})
        res = {"content": [{"type": "text", "text": text}], "isError": err}
    elif method == "ping":
        res = {}
    else:
        return {"jsonrpc": "2.0", "id": m["id"], "error": {"code": -32601, "message": f"unknown method: {method}"}}
    return {"jsonrpc": "2.0", "id": m["id"], "result": res}


def serve() -> None:
    """Answer JSON-RPC messages, one per line, until stdin closes."""
    work.link_store("")  # as the server does when the project opens: new task and doc folders go to the shared store
    out = sys.stdout
    for line in sys.stdin:
        try:
            m = json.loads(line)
        except ValueError:
            continue
        r = reply(m) if isinstance(m, dict) else None
        if r:
            out.write(json.dumps(r) + "\n")
            out.flush()
