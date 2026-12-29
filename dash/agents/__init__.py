"""Coding agents as chat tabs: one adapter per way of talking to an agent, all driving a chat's transcript with the same events.

Void (github.com/voideditor/void, docs/README_api.md) runs coding agents the same way: the user's own program, signed in as
the user is, one reply a turn of it in the chat's folder, with the app's system prompt and tools, and what it says and does
shown as a chat, never as a terminal. Here:
  agents/claude.py   Claude Code: `claude -p` speaking stream-json (the SDK's transport); one process for a chat's turns.
  agents/acp.py      any agent that speaks the Agent Client Protocol (agentclientprotocol.com); one server a turn.
  agents/codex.py    Codex's `codex app-server`; one a turn.
  agents/rpc.py      the JSON-RPC over stdio the last two use.
An adapter is built for a chat with make(ctx, link): `ctx` says where and with what (folder, system prompt, the MCP servers, the
program's command line), `link` is how it reports (Transcript events, under the server's lock) and tells when a turn ended. It
takes the user's messages (send), stops a turn (interrupt) and answers the permissions it asked for (answer)."""

import os
import shutil
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from dash import core
from dash.transcript import Transcript


def find(programs: Iterable[str]) -> str | None:
    """Where one of these programs is: on PATH, else where installers put programs ([agents] extra_path: the server's own PATH can be
    short, as when it was started from a desktop app, or before an agent was installed). None if it is not here."""
    extra = [os.path.expanduser(d) for d in core.conf("agents").get("extra_path", [])]
    path = os.pathsep.join([os.environ.get("PATH", ""), *extra])
    return next((p for name in programs if (p := shutil.which(name, path=path))), None)


@dataclass
class Ctx:
    """What an adapter needs to run a chat's turns."""

    agent: str  # core.AGENTS key
    project: str
    cwd: Path
    tab: str  # the chat's session name: DASHBOARD_TAB for what it starts
    parent: str  # the session of the tab that started it
    system: str  # the project's system prompt (the dashboard's, then the project's notes)
    system_file: Path | None  # the same, as a file outside the project
    mcp: dict[str, dict]  # the MCP servers for this run, by name: {command, args, env?}
    env: dict[str, str]  # the environment of the agent's program
    custom: Callable[[list[str]], list[str]]  # applies the command line saved in Settings (env vars, program, flags)
    mode: str = ""  # the permission mode asked for ("" = the agent's own)
    session: str = ""  # the agent's own id of the conversation to go on with ("" = a new one)
    model: str = ""  # the model picked for the chat, by the id of its catalog entry ("" = the agent's own choice)
    effort: str = ""  # how hard it thinks, one of the model's efforts ("" = the agent's own choice)


def model_entry(id: str, label: str, efforts: Iterable[str] = (), effort: str = "", default: bool = False, note: str = "") -> dict:
    """A model an agent offers, as the picker lists it: the agent's own `id` for it, its `label`, the `efforts` it can think at (least
    first; none = no choice), the `effort` it has when none is picked ("" = not said), whether it is the agent's `default`."""
    return {"id": id, "label": label, "efforts": [e for e in efforts if e], "effort": effort, "default": default, "note": note}


class Link:
    """How an adapter reaches its chat (ext/chat.py gives it). Reports run under the server's lock and wake the pages."""

    transcript: Transcript  # the chat's: only touched through apply

    def apply(self, fn: Callable[[Transcript], None]) -> None:
        """Run fn(transcript): the adapter's events for the chat."""
        raise NotImplementedError

    def ended(self) -> None:
        """A turn ended: the chat sends the message that waited, and keeps itself."""
        raise NotImplementedError

    def exited(self, code: int, err: str) -> None:
        """The adapter's process ended by itself (or died): say so if it was mid-turn."""
        raise NotImplementedError

    @property
    def live(self) -> bool:
        """False once the chat dropped this adapter: it reports no more."""
        return True

    def learned(self, model: str, efforts: list[str], default: str) -> None:
        """The efforts the agent offers for `model` (and the one it has unless told), where it says them only for the model a
        session is on (ACP): the chat adds them to the models it lists."""


class Adapter:
    """One chat's agent. Everything it does for a chat goes through these."""

    modes: tuple[str, ...] = ()  # the permission modes it offers (what it asks the user before a tool)
    model = ""  # what the user picked, as the next turn takes it (set_model)
    effort = ""

    def send(self, text: str) -> bool:
        """The user's message starts a turn (starting what it needs); False if it could not be delivered."""
        raise NotImplementedError

    def interrupt(self) -> None:
        """End the turn in progress; the chat goes on."""

    def set_mode(self, mode: str) -> None:
        """Change what it asks the user before a tool (one of `modes`)."""

    def set_model(self, model: str, effort: str) -> None:
        """The user picked a model and how hard it thinks ("" = the agent's own): the turn that starts next runs on them, and one
        that can take them at once (Claude Code's process) does."""
        self.model, self.effort = model, effort

    def refresh_context(self) -> None:
        """Ask the agent how full its context window is and what fills it, where it can say that now (Transcript.set_context); waits for it."""

    def answer(self, req: str, allow: bool, tool_input: dict, permissions: list | None, text: str = "") -> None:
        """The user's answer to a permission the agent asked for (Transcript.ask)."""

    def close(self, grace: float = 3.0) -> None:
        """End it: its process, with a moment to end by itself."""

    def terminate(self) -> None:
        """End it at once (the server restarts)."""
        self.close(0.5)

    @property
    def alive(self) -> bool:
        """True while it can take a message without starting up again."""
        return True

    @property
    def pid(self) -> int:
        """Its process id, 0 if it has none now."""
        return 0
