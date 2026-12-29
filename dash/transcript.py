"""A chat with an agent as a list of items, built from what any agent says and does.

An adapter (dash/agents/: Claude Code, ACP agents, Codex) reports its turn through the event methods below, the same few
events whatever the agent speaks: its words, its tool calls and their ends, what it asks the user, the turn's end. The page
draws the items (web/chat.js). Every change gets a number (seq), so a page asks only for what changed since it last looked.

Items (dicts; keys starting with "_" stay on the server):
  user      {text}
  text      {text, live}         the agent's words; live while they stream
  thinking  {text, live}
  tool      {name, server, input, status (running | ok | err | denied | stopped), result, perm, sub}
            perm: {req, state (pending | allowed | denied | cancelled), name, sug}: a permission the user is asked for
  note      {text, level (info | warn | err)}
"""

from typing import Any

MAX_TEXT = 20_000  # characters kept of a tool's result or of one input value


def cut(v: Any) -> Any:
    """A value with every long string in it shortened (a tool's input can hold a whole file)."""
    if isinstance(v, str):
        return v if len(v) <= MAX_TEXT else v[:MAX_TEXT] + f"… ({len(v) - MAX_TEXT} more characters)"
    if isinstance(v, dict):
        return {k: cut(x) for k, x in v.items()}
    if isinstance(v, list):
        return [cut(x) for x in v]
    return v


class Transcript:
    """The items of one chat, the state of its turn and what the agent told about itself."""

    def __init__(self) -> None:
        self.items: list[dict] = []
        self.seq = 0  # number of the last change
        self.log: list[tuple[int, int]] = []  # (seq, index of the item it changed), oldest first
        self.turn = False  # a turn runs: from the user's message to the agent's end of it
        self.asks: dict[str, dict] = {}  # permission requests waiting for the user: request id -> its request
        self.session_id = ""  # the agent's own id of the conversation, to go on with
        self.model = ""
        self.mode = ""  # permission mode
        self.context: dict | None = None  # how full the agent's context window is, and what fills it (set_context)
        self.stopping = False  # the user stopped this turn
        self.bg: list[dict] = []  # tasks the agent runs in the background now [{id, text, kind, start, cmd}]: not kept, they end with its process
        self._tools: dict[str, int] = {}  # tool call id -> item index
        self._live: dict[str, int] = {}  # "text" / "thinking" -> index of the item streaming now

    # ---- items ----

    def touch(self, i: int) -> dict:
        """Mark item i changed."""
        self.seq += 1
        self.items[i]["seq"] = self.seq
        self.log.append((self.seq, i))
        if len(self.log) > 4000 + 4 * len(self.items):  # streaming adds a line per word: keep the log short
            self.log = sorted((it["seq"], k) for k, it in enumerate(self.items))
        return self.items[i]

    def add(self, **item: Any) -> int:
        """Append an item; return its index."""
        self.items.append({"id": f"i{len(self.items) + 1}", **item})
        self.touch(len(self.items) - 1)
        return len(self.items) - 1

    def since(self, seq: int) -> list[dict]:
        """The items changed after seq, oldest change first, without their private keys."""
        if seq >= self.seq:
            return []
        first = next((k for k, (s, _) in enumerate(self.log) if s > seq), len(self.log))
        idx = dict.fromkeys(i for _, i in self.log[first:])
        return [{k: v for k, v in self.items[i].items() if not k.startswith("_")} for i in sorted(idx)]

    @property
    def state(self) -> str:
        """ask (waits for the user's answer), busy (a turn runs) or idle."""
        return "ask" if self.asks else "busy" if self.turn else "idle"

    # ---- what the user does ----

    def user(self, text: str) -> int:
        """The user's message: a turn starts."""
        self.turn, self.stopping = True, False
        return self.add(k="user", text=text)

    def note(self, text: str, level: str = "info") -> None:
        """A line from the dashboard in the chat."""
        self.add(k="note", text=text, level=level)

    def abort(self, text: str = "", level: str = "err") -> None:
        """The agent is gone: end the turn, what ran stops, a waiting permission is cancelled; text says why."""
        self.end_turn()
        if text:
            self.note(text, level)

    def answer(self, req: str, state: str) -> dict | None:
        """The user answered a permission request: its request, or None if it is not waiting."""
        ask = self.asks.pop(req, None)
        i = self._tools.get(ask["tool_use_id"]) if ask else None
        if i is not None and self.items[i].get("perm", {}).get("req") == req:
            self.items[i]["perm"]["state"] = state
            if state == "denied":
                self.items[i]["status"] = "denied"
            self.touch(i)
        return ask

    # ---- what the agent says and does ----

    def init(self, session_id: str = "", model: str = "", mode: str = "") -> None:
        """What the agent tells about its session as it starts: its id, its model, its permission mode."""
        self.session_id, self.model, self.mode = session_id or self.session_id, model or self.model, mode or self.mode

    def speak(self, kind: str, delta: str) -> None:
        """More of its words (kind text) or thoughts (thinking): they stream into one item till end_speech."""
        i = self._live.get(kind)
        if i is None:
            i = self._live[kind] = self.add(k=kind, text="", live=True)
        self.items[i]["text"] += delta
        self.touch(i)

    def end_speech(self, kind: str, text: str | None = None) -> None:
        """What it was saying is done: text, if it gives the whole of it, replaces what streamed."""
        i = self._live.pop(kind, None)
        if i is None:
            if text:
                self.add(k=kind, text=text, live=False)
        else:
            self.items[i].update(text=text or self.items[i]["text"], live=False)
            self.touch(i)

    def tool_start(self, tid: str, name: str, input: Any = None, server: str | None = None, live: bool = False) -> int:
        """A tool call begins (or is said again with more of it known): its name, its server (None: the agent's own tool)
        and its input. Said once it has ended, it is not started again."""
        i = self._tools.get(tid)
        if i is None:
            i = self._tools[tid] = self.add(k="tool", tool=tid, name=name, server=server, input={}, status="running", live=live)
        elif self.items[i].get("status") != "running":
            return i
        self.items[i]["name"] = name or self.items[i]["name"]
        self.items[i]["server"] = server
        if input is not None:
            self.items[i]["input"] = cut(input)
        self.items[i]["live"] = live
        self.touch(i)
        return i

    def tool_end(self, tid: str, output: str, error: bool = False) -> None:
        """A tool call ended with this output."""
        i = self._tools.get(tid)
        if i is None:
            return
        it = self.items[i]
        it["result"], it["live"] = cut(output), False
        if it.get("status") not in ("denied", "stopped"):
            it["status"] = ("stopped" if self.stopping else "err") if error else "ok"
        if error and it.get("perm", {}).get("state") == "pending":
            it["perm"]["state"] = "cancelled" if self.stopping else "denied"
        self.touch(i)

    def sub_step(self, parent: str, name: str) -> None:
        """A step of a subagent: only counted on the tool call that started it."""
        i = self._tools.get(parent)
        if i is not None:
            self.items[i]["sub"] = self.items[i].get("sub", 0) + 1
            self.items[i]["sub_last"] = name
            self.touch(i)

    def ask(self, req: str, tid: str, name: str, input: Any, suggestions: list | None = None, tool: str = "", server: str | None = None) -> None:
        """The agent asks the user before it runs a tool: pending until answered (answer) or cancelled."""
        i = self._tools.get(tid)
        if i is None:
            i = self.tool_start(tid, tool or name, input, server)
        self.items[i]["perm"] = {"req": req, "state": "pending", "name": name, "sug": suggestions or []}
        self.asks[req] = {"tool_use_id": tid, "input": input or {}, "sug": suggestions or [], "tool": tool or name}
        self.touch(i)

    def cancel_ask(self, req: str) -> None:
        """The agent no longer waits for an answer."""
        self.answer(req, "cancelled")

    def set_context(self, used: int, size: int, categories: list[dict] | None = None, files: list[dict] | None = None) -> None:
        """What the agent says of its context window: `used` tokens of `size`; where it says what fills it, `categories` [{id, name, tokens,
        kind (used, deferred, buffer, free)}] and the `files` it read in at the start [{path, type, tokens}] (memory files: CLAUDE.md and the like).
        Each report is the whole picture: it replaces the last. A window of no size is no report."""
        if size <= 0:
            return
        self.context = {"used": max(int(used), 0), "size": int(size), "percent": round(100 * max(int(used), 0) / int(size), 1),
                        "categories": [{k: c.get(k) for k in ("id", "name", "tokens", "kind")} for c in categories or []],
                        "files": [{k: f.get(k) for k in ("path", "type", "tokens")} for f in files or []]}

    def set_bg(self, tasks: list[dict]) -> None:
        """The agent's background tasks as they are now (each report is the whole list)."""
        cmd = {x["id"]: x["cmd"] for x in self.bg if x.get("cmd")}
        self.bg = [{"id": str(t.get("task_id", "")), "text": str(t.get("description") or ""), "kind": str(t.get("task_type") or ""), "start": t.get("start_time"),
                    "cmd": cmd.get(str(t.get("task_id", "")), "")} for t in tasks if isinstance(t, dict)]

    def bg_command(self, task: str, tid: str) -> None:
        """A background task started by the tool call tid: show that call's command with the task."""
        i = self._tools.get(tid)
        cmd = (self.items[i].get("input") or {}).get("command") if i is not None else None
        for x in self.bg:
            if x["id"] == task and isinstance(cmd, str):
                x["cmd"] = cmd

    def end_turn(self, error: str = "") -> None:
        """The agent's turn is over: what still streams, runs or waits ends; error says how a failed turn did."""
        self.turn, self.asks = False, {}
        for i, it in enumerate(self.items):
            if it.get("live") or it.get("status") == "running" or it.get("perm", {}).get("state") == "pending":
                it["live"] = False
                if it.get("status") == "running":
                    it["status"] = "stopped"
                if it.get("perm", {}).get("state") == "pending":
                    it["perm"]["state"] = "cancelled"
                self.touch(i)
        self._live = {}
        if error and not self.stopping:
            self.note(error, "err")
        self.stopping = False

    # ---- kept between runs ----

    def dump(self) -> dict:
        """What a chat file holds."""
        items = [{k: v for k, v in it.items() if not k.startswith("_")} for it in self.items[-500:]]
        return {"items": items, "session_id": self.session_id, "model": self.model, "mode": self.mode, "context": self.context}

    @classmethod
    def load(cls, d: dict) -> "Transcript":
        """A transcript from dump(); nothing in it is live or waiting."""
        t = cls()
        t.session_id, t.model, t.mode = str(d.get("session_id", "")), str(d.get("model", "")), str(d.get("mode", ""))
        if isinstance(d.get("context"), dict) and d["context"].get("size"):
            t.set_context(d["context"].get("used") or 0, d["context"]["size"], d["context"].get("categories"), d["context"].get("files"))
        for it in d.get("items", []):
            if not isinstance(it, dict) or it.get("k") not in ("user", "text", "thinking", "tool", "note"):
                continue
            it = {k: v for k, v in it.items() if k not in ("seq", "id", "live")}
            if it.get("status") == "running":
                it["status"] = "stopped"
            if it.get("perm", {}).get("state") == "pending":
                it["perm"]["state"] = "cancelled"
            i = t.add(**it)
            if it.get("k") == "tool" and it.get("tool"):
                t._tools[it["tool"]] = i
        return t
