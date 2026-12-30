"""Claude Code as a coding agent: `claude -p --input-format stream-json --output-format stream-json`, no terminal.

The user's messages go in as JSON lines on its stdin; what it says and does comes out as JSON lines on its stdout, which the
Translator turns into the events of a chat's transcript. With `--permission-prompt-tool stdio` it asks the host (this) before a
tool runs, as a `can_use_tool` control request, and waits for a control response. A control request `interrupt` ends the turn in
progress; `set_permission_mode` changes what it asks for. It signs in by itself (`claude auth login`): the dashboard never sees
its credentials. One process serves all the turns of a chat, until the tab, the project or the server ends it."""

import json
import re
import subprocess
import threading
import uuid
from collections import deque
from collections.abc import Callable
from pathlib import Path

from dash import core
from dash.agents import Adapter, Ctx, Link, model_entry
from dash.agents.rpc import RpcError
from dash.transcript import Transcript

PROGRAM = ["claude"]  # what runs (tests put a stand-in here)
ARGS = ["-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose", "--include-partial-messages",
        "--permission-prompt-tool", "stdio"]


class Session:
    """One running claude process: write to it, and get every message it prints (on_msg) and its end (on_exit)."""

    def __init__(self, cmd: list[str], cwd: Path, env: dict[str, str], on_msg: Callable[[dict], None], on_exit: Callable[[int, str], None]) -> None:
        self.cmd, self.cwd, self.env, self.on_msg, self.on_exit = cmd, cwd, env, on_msg, on_exit
        self.proc: subprocess.Popen | None = None
        self.err: deque[str] = deque(maxlen=20)  # the last lines it printed on stderr
        self._lock = threading.Lock()  # one line at a time on its input

    def start(self) -> None:
        """Run it; raises OSError if the program cannot start."""
        self.proc = subprocess.Popen(self.cmd, cwd=self.cwd, env=self.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     text=True, encoding="utf-8", errors="replace", bufsize=1, start_new_session=True)
        errs = threading.Thread(target=self._errors, daemon=True)
        errs.start()
        threading.Thread(target=self._read, args=(errs,), daemon=True).start()

    @property
    def alive(self) -> bool:
        """True while the process runs."""
        return self.proc is not None and self.proc.poll() is None

    @property
    def pid(self) -> int:
        """The process id (0 before it started)."""
        return self.proc.pid if self.proc else 0

    def _errors(self) -> None:
        for line in self.proc.stderr:
            self.err.append(line.rstrip())

    def _read(self, errs: threading.Thread) -> None:
        """Hand every line of its output over; at the end, tell how it ended."""
        for line in self.proc.stdout:
            try:
                m = json.loads(line)
            except ValueError:
                continue
            try:
                if isinstance(m, dict):
                    self.on_msg(m)
            except Exception as e:  # noqa: BLE001 (one bad message must not stop the chat)
                print(f"chat: a message was not handled: {e!r}", flush=True)
        code = self.proc.wait()
        errs.join(1)
        for f in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            try:
                f.close()
            except (OSError, ValueError):
                pass
        self.on_exit(code, "\n".join(self.err))

    def write(self, obj: dict) -> bool:
        """Send one JSON line; False if the process is gone."""
        with self._lock:
            try:
                self.proc.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
                self.proc.stdin.flush()
                return True
            except (OSError, ValueError, AttributeError):
                return False

    def send(self, text: str) -> bool:
        """The user's message."""
        return self.write({"type": "user", "message": {"role": "user", "content": text}})

    def control(self, subtype: str, **fields) -> str:
        """A control request; returns its id."""
        rid = uuid.uuid4().hex
        self.write({"type": "control_request", "request_id": rid, "request": {"subtype": subtype, **fields}})
        return rid

    def interrupt(self) -> None:
        """End the turn in progress; what runs is stopped and the chat goes on."""
        self.control("interrupt")

    def set_mode(self, mode: str) -> None:
        """default, acceptEdits, plan, ...: what it asks the user for."""
        self.control("set_permission_mode", mode=mode)

    def set_model(self, model: str) -> None:
        """The model of the next requests ("" = the default one); the turn in progress is not cut."""
        self.control("set_model", **({"model": model} if model else {}))

    def set_effort(self, effort: str) -> None:
        """How hard it thinks (low ... max); "" takes the setting away."""
        self.control("apply_flag_settings", settings={"effortLevel": effort or None})

    def allow(self, rid: str, tool_input: dict, permissions: list | None = None) -> None:
        """Answer a permission request: run the tool (with these settings changes, if any)."""
        r = {"behavior": "allow", "updatedInput": tool_input} | ({"updatedPermissions": permissions} if permissions else {})
        self.write({"type": "control_response", "response": {"subtype": "success", "request_id": rid, "response": r}})

    def deny(self, rid: str, message: str = "") -> None:
        """Answer a permission request: do not run the tool."""
        r = {"behavior": "deny", "message": message or "The user denied this action."}
        self.write({"type": "control_response", "response": {"subtype": "success", "request_id": rid, "response": r}})

    def close(self, grace: float = 3.0) -> None:
        """Close its input and let it end; stop it if it does not."""
        if not self.proc:
            return
        try:
            self.proc.stdin.close()
        except (OSError, ValueError):
            pass
        try:
            self.proc.wait(grace)
        except subprocess.TimeoutExpired:
            self.proc.terminate()
            try:
                self.proc.wait(grace)
            except subprocess.TimeoutExpired:
                self.proc.kill()


def text_of(content) -> str:
    """The text of a tool result (a string, or a list of text and image blocks)."""
    if isinstance(content, str):
        return content
    return "\n".join(b.get("text", "") if b.get("type") == "text" else f"[{b.get('type', 'block')}]" for b in content or [] if isinstance(b, dict))


def split_name(name: str) -> tuple[str, str | None]:
    """(tool, server) of a tool call: Claude Code names an MCP server's tool `mcp__<server>__<tool>`."""
    m = re.fullmatch(r"mcp__(.+?)__(.+)", name)
    return (m[2], m[1]) if m else (name, None)


class Translator:
    """Claude Code's messages as the events of a transcript."""

    def __init__(self, tr: Transcript) -> None:
        self.tr = tr
        self._tool = ""  # the tool call whose input streams now
        self._names: dict[str, str] = {}  # tool call id -> its name, for what streams
        self._json: dict[str, str] = {}  # tool call id -> its input as it streams in

    def apply(self, m: dict) -> None:
        """Take one message of its output."""
        if m.get("parent_tool_use_id") and m.get("type") in ("assistant", "user", "stream_event"):
            return self._sub(m)
        {"system": self._system, "stream_event": self._stream, "assistant": self._assistant, "user": self._user, "result": self._result,
         "control_request": self._control, "control_cancel_request": lambda m: self.tr.cancel_ask(m.get("request_id", "")), "rate_limit_event": self._limit,
         }.get(m.get("type"), lambda _m: None)(m)

    def _system(self, m: dict) -> None:
        if m.get("subtype") == "init":
            self.tr.init(m.get("session_id", ""), m.get("model", ""), m.get("permissionMode", ""))
        elif m.get("subtype") == "background_tasks_changed":
            self.tr.set_bg(m.get("tasks") or [])
        elif m.get("subtype") == "task_started":
            self.tr.bg_command(m.get("task_id", ""), m.get("tool_use_id", ""))
        elif m.get("subtype") == "compact_boundary":
            self.tr.note("The conversation was compacted to make room.")

    def _stream(self, m: dict) -> None:
        e = m.get("event") or {}
        t = e.get("type")
        if t == "content_block_start":
            b = e.get("content_block") or {}
            if b.get("type") in ("tool_use", "server_tool_use"):
                self._tool, self._names[b["id"]] = b["id"], b.get("name", "")
                name, server = split_name(b.get("name", ""))
                self.tr.tool_start(b["id"], name, {}, server, live=True)
        elif t == "content_block_delta":
            d = e.get("delta") or {}
            if d.get("type") == "text_delta":
                self.tr.speak("text", d.get("text") or "")
            elif d.get("type") == "thinking_delta":
                self.tr.speak("thinking", d.get("thinking") or "")
            elif d.get("type") == "input_json_delta" and self._tool:
                self._json[self._tool] = self._json.get(self._tool, "") + d.get("partial_json", "")
        elif t == "content_block_stop":
            self.tr.end_speech("text")
            self.tr.end_speech("thinking")
            self._tool = ""

    def _assistant(self, m: dict) -> None:
        for b in (m.get("message") or {}).get("content") or []:
            kind = b.get("type")
            if kind in ("text", "thinking"):  # the finished block: it replaces the one that streamed
                self.tr.end_speech(kind, b.get(kind) or None)
            elif kind in ("tool_use", "server_tool_use"):
                self._json.pop(b["id"], None)
                name, server = split_name(b.get("name", ""))
                self.tr.tool_start(b["id"], name, b.get("input") or {}, server)

    def _user(self, m: dict) -> None:
        c = (m.get("message") or {}).get("content")
        if m.get("isReplay") or not isinstance(c, list):
            return
        for b in c:
            if b.get("type") == "tool_result":
                self.tr.tool_end(b.get("tool_use_id", ""), text_of(b.get("content")), bool(b.get("is_error")))

    def _result(self, m: dict) -> None:
        self.tr.init(m.get("session_id", ""))
        error = ""
        if m.get("is_error") or m.get("subtype") not in (None, "success"):
            error = str(m.get("result") or m.get("subtype") or "The turn failed.")
        self.tr.end_turn(error)

    def _control(self, m: dict) -> None:
        r = m.get("request") or {}
        if r.get("subtype") == "can_use_tool":
            tool, server = split_name(r.get("tool_name", ""))
            self.tr.ask(m.get("request_id", ""), r.get("tool_use_id", ""), r.get("display_name") or tool, r.get("input") or {},
                        r.get("permission_suggestions") or [], tool=tool, server=server)

    def _limit(self, m: dict) -> None:
        info = m.get("rate_limit_info") or {}
        if info.get("status") not in (None, "allowed"):
            self.tr.note(f"Rate limit: {info.get('status')}", "warn")

    def _sub(self, m: dict) -> None:
        """A subagent's step: only counted on the tool call that started it."""
        names = [b.get("name") for b in (m.get("message") or {}).get("content") or [] if b.get("type") == "tool_use"]
        if m.get("type") == "assistant" and names:
            for n in names:
                self.tr.sub_step(m["parent_tool_use_id"], n)


def context_of(r: dict) -> dict | None:
    """Claude Code's answer to `get_context_usage` (what its /context shows) as set_context takes it: the tokens in its window and of what,
    and the memory files (CLAUDE.md and the like) it read in. None if it says no window."""
    if not isinstance(r, dict) or not r.get("maxTokens"):
        return None
    return {"used": r.get("totalTokens") or 0, "size": r["maxTokens"],
            "categories": [c for c in r.get("categories") or [] if isinstance(c, dict) and c.get("tokens") is not None],
            "files": [f for f in r.get("memoryFiles") or [] if isinstance(f, dict) and f.get("path")]}


def models(ctx: Ctx) -> list[dict]:
    """What the account offers: the models Claude Code lists as it starts (its `initialize` control request: no request to the model),
    each with the efforts it takes. Raises RpcError if it cannot say (not signed in, not installed)."""
    rid, done, got = uuid.uuid4().hex, threading.Event(), {}

    def on_msg(m: dict) -> None:
        r = m.get("response") if m.get("type") == "control_response" else None
        if isinstance(r, dict) and r.get("request_id") == rid:
            got.update(r)
            done.set()

    sess = Session(ctx.custom([*PROGRAM, *core.conf("claude").get("args", []), *ARGS]), ctx.cwd, ctx.env, on_msg, lambda code, err: done.set())
    try:
        sess.start()
    except OSError as e:
        raise RpcError(f"Claude cannot start: {e}") from e
    try:
        sess.write({"type": "control_request", "request_id": rid, "request": {"subtype": "initialize"}})
        done.wait(30)
    finally:
        sess.close(1.0)
    listed = (got.get("response") or {}).get("models")
    if got.get("subtype") != "success" or not isinstance(listed, list):
        raise RpcError(str(got.get("error") or "\n".join(sess.err) or "Claude did not list its models. Is it signed in (claude auth login)?"))
    return [model_entry(str(m["value"]), str(m.get("displayName") or m["value"]), (m.get("supportedEffortLevels") or []) if m.get("supportsEffort") else [],
                        default=m["value"] == "default", note=str(m.get("description") or ""))
            for m in listed if isinstance(m, dict) and m.get("value")]


class ClaudeAdapter(Adapter):
    """Claude Code for one chat: its process starts with the first message and serves every turn."""

    modes = ("default", "acceptEdits", "plan")

    def __init__(self, ctx: Ctx, link: Link) -> None:
        self.ctx, self.link = ctx, link
        self.mode = ctx.mode
        self.model, self.effort = ctx.model, ctx.effort
        self.sess: Session | None = None
        self.tx = Translator(link.transcript)
        self._waits: dict[str, tuple[threading.Event, list]] = {}  # control requests waiting for their answer: request id -> (event, answers)

    def argv(self) -> list[str]:
        """The program and its arguments: the user's settings first, then the dashboard's system prompt file and MCP servers."""
        conf = core.conf("claude")
        argv = [*PROGRAM, *conf.get("args", []), *ARGS]
        if mode := self.mode if self.mode in self.modes[1:] else conf.get("permission_mode", ""):
            argv += ["--permission-mode", mode]
        argv += self.picked()
        if self.ctx.system_file:
            argv += ["--append-system-prompt-file", str(self.ctx.system_file)]
        if self.ctx.mcp:
            argv += ["--mcp-config", json.dumps({"mcpServers": self.ctx.mcp})]
            if "dashboard" in self.ctx.mcp:  # the dashboard's own tools run without asking, as in Void; everything else asks
                argv += ["--allowedTools", "mcp__dashboard"]
        if sid := self.link.transcript.session_id or self.ctx.session:  # the conversation as it is now
            argv += ["--resume", sid]
        return self.ctx.custom(argv)

    def picked(self) -> list[str]:
        """The model and the effort the user picked, as flags ("default" is what no flag says)."""
        return [*(["--model", self.model] if self.model and self.model != "default" else []), *(["--effort", self.effort] if self.effort else [])]

    def start(self) -> None:
        """Run the process; raises OSError if it cannot start."""
        link = self.link
        sess: Session | None = None

        def on_msg(m: dict) -> None:
            if self.sess is not sess or not link.live:
                return
            if m.get("type") == "control_response":  # the answer to a request of ours (ask)
                r = m.get("response") or {}
                if wait := self._waits.pop(r.get("request_id"), None):
                    wait[1].append(r)
                    wait[0].set()
                return
            link.apply(lambda tr: self.tx.apply(m))
            if m.get("type") == "result":
                link.ended()
                threading.Thread(target=self.refresh_context, daemon=True).start()  # how full it is now (on a thread: the reader cannot wait)

        def on_exit(code: int, err: str) -> None:
            if self.sess is sess and link.live:
                self.sess = None
                link.exited(code, err)

        sess = Session(self.argv(), self.ctx.cwd, self.ctx.env, on_msg, on_exit)
        sess.start()
        self.sess = sess
        if core.setting("remote_control", False):  # headless Claude ignores remoteControlAtStartup: ask for it
            sess.control("remote_control", enabled=True)

    def send(self, text: str) -> bool:
        for _ in range(2):  # a process that ended since the last message: start another
            if not (self.sess and self.sess.alive):
                self.start()
            if self.sess.send(text):
                return True
            self.sess = None
        return False

    def interrupt(self) -> None:
        if self.sess:
            self.sess.interrupt()

    def ask(self, subtype: str, timeout: float = 10.0) -> dict | None:
        """A control request and its answer (the `response` of it); None if the process is gone, says no, or does not answer in time. Not for the
        reader's thread: it waits."""
        sess = self.sess
        if not (sess and sess.alive):
            return None
        rid, done, got = uuid.uuid4().hex, threading.Event(), []
        self._waits[rid] = (done, got)
        if not sess.write({"type": "control_request", "request_id": rid, "request": {"subtype": subtype}}):
            self._waits.pop(rid, None)
            return None
        done.wait(timeout)
        self._waits.pop(rid, None)
        return (got[0].get("response") or {}) if got and got[0].get("subtype") == "success" else None

    def refresh_context(self) -> None:
        if (d := context_of(self.ask("get_context_usage") or {})) and self.link.live:
            self.link.apply(lambda tr: tr.set_context(**d))

    def set_mode(self, mode: str) -> None:
        self.mode = mode
        if self.sess and self.sess.alive:
            self.sess.set_mode(mode)

    def set_model(self, model: str, effort: str) -> None:
        before = (self.model, self.effort)
        self.model, self.effort = model, effort
        if self.sess and self.sess.alive:  # a process that runs takes them at once; a later one starts with them as flags
            if model != before[0]:
                self.sess.set_model(model)
            if effort != before[1]:
                self.sess.set_effort(effort)

    def answer(self, req: str, allow: bool, tool_input: dict, permissions: list | None, text: str = "") -> None:
        if self.sess:
            self.sess.allow(req, tool_input, permissions) if allow else self.sess.deny(req, text)

    def close(self, grace: float = 3.0) -> None:
        sess, self.sess = self.sess, None
        if sess:
            sess.close(grace)

    def terminate(self) -> None:
        if self.sess and self.sess.proc:
            self.sess.proc.terminate()

    @property
    def alive(self) -> bool:
        return bool(self.sess and self.sess.alive)

    @property
    def pid(self) -> int:
        return self.sess.pid if self.sess else 0
