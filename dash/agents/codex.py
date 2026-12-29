"""Codex on the user's own login (ChatGPT plan or API key): OpenAI's `codex app-server` (`codex app-server generate-ts` has its
protocol), one per turn, in the chat's folder. Void does the same (apps/desktop/src/main/cli-agents/codex.ts, which this follows).

Its own tools stay: a coding agent works with its shell and its edits. Anything of them that would change the machine asks the
user first (approval policy `untrusted`, sandbox `workspace-write`), in the chat. The dashboard's system prompt is its developer
instructions, and the dashboard's MCP server is one of its thread's. Its thread goes on from turn to turn (`thread/resume`)."""

import json
import re
import threading
from typing import Any

from dash.agents import Ctx, Link, find, model_entry
from dash.agents.rpc import RpcError, RpcProcess, not_handled
from dash.agents.turns import PerTurn

OTHERS = ("CLAUDE", "ANTHROPIC_")  # other agents' variables: never passed on
NOT_FOUND = re.compile(r"no rollout found|invalid session id|not found", re.I)
SHELL = re.compile(r"^(?:\S*/)?(?:ba|z|da)?sh\s+-l?c\s+(['\"])([\s\S]*)\1$")
NOT_ASKED = "The dashboard does not show Codex's own questions: ask the user in your reply instead."
ERRORS = {"unauthorized": "Sign in to Codex first: run codex login in a shell tab.", "modelNotFound": "Codex cannot use this model.",
          "usageLimitExceeded": "You have hit your ChatGPT plan's Codex limit."}


def unwrap(command: str) -> str:
    """`ls` for Codex's `/bin/zsh -lc 'ls'`."""
    m = SHELL.match(command.strip())
    return m[2] if m else command


def thread_config(ctx: Ctx) -> dict:
    """A thread's settings: the dashboard's MCP servers (and those added in the MCP view), their tools allowed without asking."""
    out: dict[str, Any] = {}
    for name, cfg in ctx.mcp.items():
        if cfg.get("url"):
            out[f"mcp_servers.{name}"] = {"url": cfg["url"], "default_tools_approval_mode": "approve", "tool_timeout_sec": 86400}
        elif cfg.get("command"):
            out[f"mcp_servers.{name}"] = {"command": cfg["command"], "args": list(cfg.get("args", [])), "env": dict(cfg.get("env") or {}),
                                         "default_tools_approval_mode": "approve", "tool_timeout_sec": 86400}
    return out


def models(ctx: Ctx) -> list[dict]:
    """What the account offers (`model/list`): each model with the efforts it takes and the one it has unless told, the default
    first. RpcError if Codex cannot say (not installed, not signed in)."""
    probe = CodexAdapter(ctx, None)  # type: ignore[arg-type]
    server = RpcProcess("Codex", probe.argv(), ctx.cwd, probe.env())
    out: list[dict] = []
    try:
        server.request("initialize", {"clientInfo": {"name": "dashboard", "version": "1"}, "capabilities": {"experimentalApi": True}}, timeout=60)
        server.notify("initialized", {})
        cursor = None
        for _ in range(20):  # pages
            page = server.request("model/list", {"includeHidden": False, "limit": 100, **({"cursor": cursor} if cursor else {})}, timeout=60) or {}
            for m in page.get("data") or []:
                if isinstance(m, dict) and m.get("model"):
                    efforts = [o.get("reasoningEffort") for o in m.get("supportedReasoningEfforts") or [] if isinstance(o, dict)]
                    out.append(model_entry(str(m["model"]), str(m.get("displayName") or m["model"]), efforts, str(m.get("defaultReasoningEffort") or ""),
                                           bool(m.get("isDefault")), str(m.get("description") or "")))
            cursor = page.get("nextCursor")
            if not cursor:
                break
    finally:
        server.stop(0.5)
    return sorted(out, key=lambda m: not m["default"])


class CodexAdapter(PerTurn):
    """Codex for one chat: an app-server per turn, a thread that goes on from turn to turn."""

    label, login = "Codex", "codex login"

    def __init__(self, ctx: Ctx, link: Link) -> None:
        super().__init__(ctx, link)
        self.model, self.effort = ctx.model, ctx.effort
        self._thread = ""
        self._turn_id: str | None = None
        self._done = threading.Event()
        self._failure: Exception | None = None
        self._last_error: dict | None = None
        self._files: dict[str, list[str]] = {}  # a file change's files, by its call

    # ---- the program ----

    def argv(self) -> list[str]:
        """The server's program and arguments (the command line saved in Settings applies)."""
        program = find(["codex"])
        if not program:
            raise RpcError("Codex is not installed here (codex is not on PATH).")
        return self.ctx.custom([program, "app-server"])

    def env(self) -> dict[str, str]:
        """Its environment: the user's, less other agents' variables."""
        return {k: v for k, v in self.ctx.env.items() if not k.startswith(OTHERS)}

    # ---- a turn ----

    def converse(self, text: str) -> None:
        ctx = self.ctx
        server = self.server = RpcProcess("Codex", self.argv(), ctx.cwd, self.env())
        server.on_notification, server.on_request = self._notified, self._requested
        self._done.clear()
        self._failure, self._last_error, self._turn_id = None, None, None
        self._files.clear()
        self.started = False
        server.request("initialize", {"clientInfo": {"name": "dashboard", "version": "1"}, "capabilities": {"experimentalApi": True}}, timeout=60)
        server.notify("initialized", {})
        settings = {"cwd": str(ctx.cwd), "approvalPolicy": "untrusted", "sandbox": "workspace-write", "config": thread_config(ctx),
                    "developerInstructions": ctx.system or None, "ephemeral": False}
        self._thread = self._open(server, settings)
        self.link.apply(lambda tr: tr.init(self._thread))
        self.started = True
        picked = {**({"model": self.model} if self.model else {}), **({"effort": self.effort} if self.effort else {})}  # for this turn and the ones after
        begun = server.request("turn/start", {"threadId": self._thread, "input": [{"type": "text", "text": text, "text_elements": []}], "summary": "detailed", **picked}, timeout=60)
        self._turn_id = ((begun or {}).get("turn") or {}).get("id")
        while not self._done.wait(0.2):  # the turn ends with its notification, or the server ends
            if server.failure:
                raise server.failure
        if self._failure:
            raise self._failure

    def _open(self, server: RpcProcess, settings: dict) -> str:
        """The chat's thread, resumed; else, or if Codex no longer has it, a new one."""
        sid = self.link.transcript.session_id or self.ctx.session
        if sid:
            try:
                return server.request("thread/resume", {"threadId": sid, **settings}, timeout=60)["thread"]["id"]
            except RpcError as e:
                if server.failure or not NOT_FOUND.search(str(e)):
                    raise
        return server.request("thread/start", settings, timeout=60)["thread"]["id"]

    def cancel(self) -> None:
        if self._turn_id:
            try:
                self.server.request("turn/interrupt", {"threadId": self._thread, "turnId": self._turn_id}, timeout=2)
            except RpcError:
                pass

    # ---- what it says ----

    def _notified(self, method: str, params: Any) -> None:
        p = params if isinstance(params, dict) else {}
        if not self.link.live or p.get("threadId") not in (None, self._thread):  # its subagents' threads run in this process too
            return
        if method == "item/agentMessage/delta":
            self.link.apply(lambda tr: tr.speak("text", p.get("delta") or ""))
        elif method in ("item/started", "item/completed"):
            item = p.get("item")
            if isinstance(item, dict):
                self._item(item, done=method == "item/completed")
        elif method == "item/fileChange/patchUpdated":
            self._start_edit(p.get("itemId", ""), p.get("changes") or [])
        elif method == "thread/tokenUsage/updated":  # its window, and what its last request held
            use = p.get("tokenUsage") or {}
            used, size = (use.get("last") or {}).get("totalTokens"), use.get("modelContextWindow")
            if isinstance(used, (int, float)) and isinstance(size, (int, float)):
                self.link.apply(lambda tr: tr.set_context(used, size))
        elif method == "error":
            if not p.get("willRetry"):
                self._last_error = p.get("error")
        elif method == "turn/completed":
            self._completed(p.get("turn") or {})

    def _start_edit(self, tid: str, changes: list) -> None:
        if changes:
            self._files[tid] = [c.get("path", "") for c in changes if isinstance(c, dict)]
        files = self._files.get(tid)
        if files:
            self.link.apply(lambda tr: (tr.end_speech("text"), tr.tool_start(tid, "apply_patch", {"files": ", ".join(files), "changes": changes})))

    def _item(self, item: dict, done: bool) -> None:
        kind, tid = item.get("type"), item.get("id", "")

        def run(fn) -> None:
            self.link.apply(lambda tr: (tr.end_speech("text"), fn(tr)))

        if kind == "agentMessage":
            if done:
                self.link.apply(lambda tr: tr.end_speech("text", item.get("text") or None))
        elif kind == "commandExecution":
            run(lambda tr: tr.tool_start(tid, "shell", {"command": unwrap(item.get("command") or "")}))
            if done:
                declined = item.get("status") == "declined" or tid in self._declined
                out = "The user did not allow it." if declined else (item.get("aggregatedOutput") or "")
                err = declined or item.get("status") != "completed" or (item.get("exitCode") or 0) != 0
                self.link.apply(lambda tr: tr.tool_end(tid, out, err))
        elif kind == "fileChange":
            self._start_edit(tid, item.get("changes") or [])
            if done:
                status, files = item.get("status"), ", ".join(self._files.get(tid) or ["files"])
                out = "The user did not allow it." if status == "declined" else (f"Edited {files}." if status == "completed" else f"The edit was {status}.")
                self.link.apply(lambda tr: tr.tool_end(tid, out, status != "completed"))
        elif kind == "mcpToolCall":
            run(lambda tr: tr.tool_start(tid, item.get("tool", ""), item.get("arguments") or {}, item.get("server")))
            if done:
                out, err = mcp_outcome(item)
                self.link.apply(lambda tr: tr.tool_end(tid, out, err))
        elif kind == "webSearch":
            action = item.get("action") or {}
            run(lambda tr: tr.tool_start(tid, "web_fetch" if action.get("url") else "web_search", {"url": action["url"]} if action.get("url") else ({"query": item["query"]} if item.get("query") else {})))
            if done:
                self.link.apply(lambda tr: tr.tool_end(tid, "Done."))
        elif kind == "contextCompaction" and done:
            self.link.apply(lambda tr: tr.note("The conversation was compacted to make room."))
        elif kind in ("dynamicToolCall", "collabAgentToolCall", "imageView", "imageGeneration"):
            run(lambda tr: tr.tool_start(tid, kind, {}))
            if done:
                failed = item.get("status") == "failed"
                self.link.apply(lambda tr: tr.tool_end(tid, "Failed." if failed else "Done.", failed))

    def _completed(self, turn: dict) -> None:
        if self._turn_id is not None and turn.get("id") != self._turn_id:
            return
        if turn.get("status") == "failed":
            e = turn.get("error") or self._last_error or {}
            info = e.get("codexErrorInfo")
            message = (e.get("message") or "the turn failed").strip()
            self._failure = RpcError(f"{ERRORS[info]} ({message})" if isinstance(info, str) and info in ERRORS else message)
        self._done.set()

    # ---- what it asks ----

    def _requested(self, method: str, params: Any) -> Any:
        p = params if isinstance(params, dict) else {}
        if method == "item/commandExecution/requestApproval":
            command = unwrap(p.get("command") or "")
            tid = p.get("itemId", "")
            return {"decision": self._decide(self.ask(tid, "Run command", {"command": command}, [], "shell", None))}
        if method == "item/fileChange/requestApproval":
            tid = p.get("itemId", "")
            files = self._files.get(tid) or []
            return {"decision": self._decide(self.ask(tid, "Edit files", {"files": ", ".join(files) or p.get("reason") or "files"}, [], "apply_patch", None))}
        if method == "item/permissions/requestApproval":
            answer = self.ask(f"perm-{self._n}", "Grant access", {"reason": p.get("reason") or "More access"}, [], "access", None)
            return {"permissions": p.get("permissions") or {} if answer and answer[0] else {}, "scope": "turn"}
        if method == "mcpServer/elicitation/request":
            meta = p.get("_meta") or {}
            own = p.get("serverName") == "dashboard"
            allowed = "codex_approval_kind" in meta and (own or self._decide(self.ask(f"mcp-{self._n}", "Use tool", {"tool": f"{p.get('serverName')}: {meta.get('tool_name') or p.get('message') or ''}"}, [], "mcp", p.get("serverName"))) == "accept")
            return {"action": "accept" if allowed else "decline", "content": None, "_meta": None}
        if method == "item/tool/requestUserInput":  # its own questions are not shown here
            return {"answers": {q["id"]: {"answers": [NOT_ASKED]} for q in p.get("questions") or [] if isinstance(q, dict) and "id" in q}}
        raise not_handled(method)

    @staticmethod
    def _decide(answer: tuple[bool, bool] | None) -> str:
        return "accept" if answer and answer[0] else "decline"


def mcp_outcome(item: dict) -> tuple[str, bool]:
    """What an MCP tool call gave back (its error, its structured content or its text), and whether it failed."""
    if item.get("error"):
        return str((item["error"] or {}).get("message", "")), True
    result = item.get("result") or {}
    structured = result.get("structuredContent")
    if structured is not None:
        text = structured if isinstance(structured, str) else json.dumps(structured, ensure_ascii=False)
    else:
        text = "\n".join(c.get("text") or "" for c in result.get("content") or [] if isinstance(c, dict))
    return text, item.get("status") == "failed" or result.get("isError") is True
