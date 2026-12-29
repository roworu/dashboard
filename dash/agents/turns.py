"""The part of an adapter that runs a turn on a server of its own (ACP agents, Codex): a thread a turn, the permissions it asks the
user for, Stop, and how a turn ends. Void's acp.ts and codex.ts do the same (one server per turn, stopped once the turn is done)."""

import re
import threading
from typing import Any

from dash.agents import Adapter, Ctx, Link
from dash.agents.rpc import RpcError, RpcProcess

CANCEL_GRACE = 3.0  # seconds a cancelled turn has to end by itself before its server is stopped
SIGNED_OUT = re.compile(r"authenticat|not logged in|not signed in|unauthorized|sign in|log in", re.I)
LIMIT = re.compile(r"quota|resource.?exhausted|rate.?limit|usage limit", re.I)


class PerTurn(Adapter):
    """An agent whose turns each run on a server started for it. A subclass says how to talk to the server (converse), how to cancel
    what runs (cancel) and how the agent is called and signed in (label, login)."""

    label = "the agent"
    login = ""

    def __init__(self, ctx: Ctx, link: Link) -> None:
        self.ctx, self.link = ctx, link
        self.server: RpcProcess | None = None
        self.started = False  # the turn is on the server: it can be told to cancel, and what it says is the turn's
        self._running = False  # a turn runs (set before its thread starts, cleared before it tells the chat it ended)
        self._cancelled = False
        self._asks: dict[str, dict] = {}  # permission requests waiting for the user: request id -> {event, tid, outcome}
        self._declined: set[str] = set()
        self._lock = threading.Lock()
        self._n = 0

    # ---- for the subclass ----

    def converse(self, text: str) -> None:
        """Start the server, open the conversation and run the turn on it; returns when the agent has answered."""
        raise NotImplementedError

    def cancel(self) -> None:
        """Tell the agent to end the turn on the server (self.server)."""
        raise NotImplementedError

    # ---- turns ----

    @property
    def busy(self) -> bool:
        """True while a turn runs."""
        return self._running

    def send(self, text: str) -> bool:
        if self._running:
            return False
        self._running, self._cancelled, self.started = True, False, False
        threading.Thread(target=self._turn, args=(text,), daemon=True).start()
        return True

    def _turn(self, text: str) -> None:
        error = ""
        try:
            self.converse(text)
        except RpcError as e:
            error = self.user_error(str(e))
        except Exception as e:  # noqa: BLE001
            error = f"{self.label}: {e}"
        finally:
            self.started = False
            self._release_asks()
            if self.server:
                self.server.stop()
            self._running = False  # the chat may send the next message the moment it hears the turn ended
        if self.link.live:
            self.link.apply(lambda tr: tr.end_turn(error="" if self._cancelled else error))
            self.link.ended()

    def user_error(self, message: str) -> str:
        """An error of the agent in the user's words: signed out, out of plan, or whatever it said."""
        if SIGNED_OUT.search(message):
            return f"Sign in to {self.label} first: run {self.login or 'its login'} in a shell tab. ({message})"
        if LIMIT.search(message):
            return f"You have hit your plan's {self.label} limit: {message}"
        return message if message.startswith(self.label) else f"{self.label}: {message}"

    # ---- what the agent asks the user ----

    def ask(self, tid: str, name: str, tool_input: Any, kinds: list[str], tool: str, server: str | None) -> tuple[bool, bool] | None:
        """Ask the user before a tool runs, and wait for the answer: (allowed, always), or None if nobody answered (the turn was
        cancelled). `kinds` says what it takes to answer for good ("allow_always" shows a button for it)."""
        with self._lock:
            self._n += 1
            req = f"{self.ctx.tab}:{self._n}"
            wait = self._asks[req] = {"event": threading.Event(), "tid": tid, "answer": None}
        sug = [{"kind": k} for k in kinds]
        self.link.apply(lambda tr: (tr.tool_start(tid, tool, tool_input, server), tr.ask(req, tid, name, tool_input, sug, tool=tool, server=server)))
        wait["event"].wait()
        return wait["answer"]

    def answer(self, req: str, allow: bool, tool_input: dict, permissions: list | None, text: str = "") -> None:
        wait = self._asks.pop(req, None)
        if not wait:
            return
        if not allow:
            self._declined.add(wait["tid"])
        wait["answer"] = (allow, bool(permissions))
        wait["event"].set()

    def _release_asks(self) -> None:
        """Nobody answers any more: what waits is cancelled."""
        for wait in list(self._asks.values()):
            wait["event"].set()
        self._asks.clear()

    # ---- its end ----

    def interrupt(self) -> None:
        """Cancel the turn: the agent ends it; if it does not soon, its server is stopped."""
        server = self.server
        if not (self._running and server):
            return
        self._cancelled = True
        self._release_asks()  # a permission it waits for is cancelled
        if not self.started:  # still starting up: nothing to cancel, it is stopped
            return server.stop(0.5)
        self.cancel()
        threading.Timer(CANCEL_GRACE, lambda: server.stop(0.5) if self._running else None).start()

    def close(self, grace: float = 3.0) -> None:
        self._release_asks()
        if self.server:
            self.server.stop(grace)

    @property
    def pid(self) -> int:
        return self.server.proc.pid if self.server and self.server.alive else 0
