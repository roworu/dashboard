"""Any coding agent that speaks the Agent Client Protocol (agentclientprotocol.com): the program the user installed and signed in
to, started as its ACP server, one per turn, in the chat's folder. Void does the same (apps/desktop/src/main/cli-agents/acp.ts, whose
table of agents this follows). Its own tools stay: ACP has no way to turn them off; what it asks permission for, the user answers
in the chat. The dashboard's MCP server goes along as the session's `mcpServers`.

ACP has no way to take a message into a turn as it goes: a message sent while the agent works waits for the turn's end (the chat
holds it), and Stop is `session/cancel`."""

import dataclasses
import json
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dash.agents import Ctx, Link, find, model_entry
from dash.agents.rpc import RpcError, RpcProcess
from dash.agents.turns import PerTurn

OTHERS = ("CLAUDE", "ANTHROPIC_", "CODEX_")  # other agents' variables: never passed on


@dataclass
class AcpSpec:
    """An agent run over ACP."""

    id: str
    name: str
    programs: list[str]  # looked for on PATH and where installers put programs
    args: list[str] = field(default_factory=list)  # what starts its ACP server
    how: str = ""  # how it is signed in, for Settings
    login: str = ""  # what signs it in, run in a shell tab, where it has no way of its own
    drop: tuple[str, ...] = ()  # variables that would sign it in some other way than its own login
    trust: tuple[str, ...] = ()  # what has it start in a folder it was not told to trust (Cursor)


SPECS = [
    AcpSpec("antigravity", "Antigravity", ["agy", "antigravity"], ["acp", "--process-per-session"], "Google account", "agy", ("GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_GENAI_")),
    AcpSpec("gemini-cli", "Gemini CLI", ["gemini"], ["--acp"], "Gemini CLI's sign-in", "gemini"),
    AcpSpec("copilot-cli", "GitHub Copilot", ["copilot"], ["--acp"], "GitHub Copilot plan", "copilot"),
    AcpSpec("cursor-agent", "Cursor", ["cursor-agent"], ["acp"], "Cursor plan", "cursor-agent login", trust=("--trust",)),
    AcpSpec("opencode-cli", "OpenCode", ["opencode"], ["acp"], "OpenCode's providers", "opencode auth login"),
    AcpSpec("muse-code", "Muse Code", ["muse"], ["acp"], "Meta account", "muse"),
    AcpSpec("droid", "Factory Droid", ["droid"], ["exec", "--output-format", "acp-daemon"], "Factory account", "droid"),
    AcpSpec("amp-cli", "Amp", ["amp-acp"], [], "Amp account"),
    AcpSpec("qwen-code", "Qwen Code", ["qwen"], ["--acp"], "Qwen Code's sign-in", "qwen"),
    AcpSpec("kimi-cli", "Kimi Code", ["kimi"], ["acp"], "Kimi account", "kimi"),
    AcpSpec("kiro-cli", "Kiro", ["kiro-cli"], ["acp"], "Kiro account", "kiro-cli login"),
    AcpSpec("goose", "goose", ["goose"], ["acp"], "goose's providers", "goose configure"),
    AcpSpec("cline", "Cline", ["cline"], ["--acp"], "Cline account", "cline auth"),
    AcpSpec("mistral-vibe", "Mistral Vibe", ["vibe-acp"], [], "Mistral account", "vibe"),
    AcpSpec("grok-cli", "Grok Build", ["grok"], ["agent", "stdio"], "xAI account", "grok"),
    AcpSpec("devin", "Devin", ["devin"], ["acp"], "Devin account", "devin"),
    AcpSpec("pi-cli", "Pi", ["pi-acp"], [], "Pi's providers"),
    AcpSpec("auggie", "Auggie", ["auggie"], ["--acp"], "Augment account", "auggie login"),
    AcpSpec("junie", "Junie", ["junie"], ["--acp=true"], "JetBrains account", "junie"),
    AcpSpec("qoder-cli", "Qoder", ["qodercli"], ["--acp"], "Qoder account", "qodercli"),
    AcpSpec("kilo-cli", "Kilo", ["kilocode", "kilo"], ["acp"], "Kilo account", "kilocode"),
    AcpSpec("codebuddy", "CodeBuddy", ["codebuddy"], ["--acp"], "CodeBuddy account", "codebuddy"),
    AcpSpec("gitlab-duo", "GitLab Duo", ["duo"], ["acp"], "GitLab account", "duo"),
    AcpSpec("cortex-code", "Cortex Code", ["cortex"], ["acp", "serve"], "Snowflake account", "cortex"),
    AcpSpec("poolside-cli", "Poolside", ["pool"], ["acp"], "Poolside account", "pool"),
    AcpSpec("stakpak", "Stakpak", ["stakpak"], ["acp"], "Stakpak account", "stakpak"),
    AcpSpec("vtcode", "VT Code", ["vtcode"], ["acp"], "VT Code's providers", "vtcode"),
    AcpSpec("hermes", "Hermes", ["hermes"], ["acp"], "Hermes account", "hermes"),
    AcpSpec("openhands", "OpenHands", ["openhands"], ["acp"], "OpenHands' providers", "openhands"),
]


# ---- the agent's own tool calls, as ACP has them: what each is, and what it gave back, in the dashboard's words ----

ASKS = {"execute": "Run command", "edit": "Edit files", "delete": "Edit files", "move": "Edit files"}  # what the user is asked to allow, by kind
NAME = re.compile(r"^[\w.-]+$")


def tool_name(call: dict) -> str:
    """Antigravity names the tool; others' titles do ("Run mcp_void_run_tests")."""
    m = re.fullmatch(r"Run (\S+)", call.get("title") or "")
    return call.get("name") or (m[1] if m else "") or call.get("title") or call.get("kind") or "tool"


def describe(call: dict, mcp: str | None) -> tuple[str, str | None, dict]:
    """A call's tool (an MCP tool's without its `mcp_<server>_` prefix, or OpenCode's `<server>_` for the dashboard's), its server
    (None: the agent's own tool) and its input."""
    name = tool_name(call)
    raw = call.get("rawInput") or call.get("args")
    inp = {k: v for k, v in (raw if isinstance(raw, dict) else {}).items() if k != "toolSummary"}
    if name == "call_mcp_tool":
        args = str(inp.get("Arguments") or "")
        try:
            parsed = json.loads(args or "{}")
        except ValueError:
            parsed = {"arguments": args}
        return str(inp.get("ToolName") or ""), str(inp.get("ServerName") or "") or None, parsed if isinstance(parsed, dict) else {"arguments": args}
    app = re.sub(r"[^A-Za-z0-9_]", "_", mcp) + "_" if mcp else ""
    ours = next((p for p in (f"mcp_{app}", app) if app and NAME.match(name) and name.startswith(p)), "")
    if ours:
        return name[len(ours):], mcp, inp
    m = re.fullmatch(r"mcp_([^_]+)_(.+)", name) if NAME.match(name) else None
    diffs = [{"path": p.get("path", ""), "oldText": p.get("oldText") or "", "newText": p["newText"]}
             for p in call.get("content") or [] if isinstance(p, dict) and p.get("type") == "diff" and p.get("newText") is not None]
    return (m[2], m[1], inp) if m else (name, None, inp | ({"diffs": diffs} if diffs else {}))


def output_of(call: dict) -> str:
    """What a finished call gave back: its text, else what it did to files, else its raw output."""
    parts = []
    for p in call.get("content") or []:
        if isinstance(p, dict):
            parts.append(f"Modified {p['path']}" if p.get("type") == "diff" and p.get("path") else ((p.get("content") or {}).get("text") or ""))
    raw = call.get("rawOutput")
    text = raw if isinstance(raw, str) else (json.dumps(raw, ensure_ascii=False) if raw not in (None, "", {}, []) else "")
    return "\n".join(x for x in parts if x) or text or ("Failed." if call.get("status") == "failed" else "Done.")


def failed(call: dict) -> bool:
    """True if the call failed or its command exited with an error."""
    raw = call.get("rawOutput")
    exit_code = raw.get("exit_code") if isinstance(raw, dict) else None
    return call.get("status") == "failed" or (isinstance(exit_code, int) and exit_code != 0)


def ask_name(call: dict, name: str, server: str | None) -> str:
    """What the user is asked to allow."""
    return "Use tool" if server else ASKS.get(call.get("kind") or "", name)


def mcp_params(ctx: Ctx, http: bool) -> list[dict]:
    """The session's MCP servers: stdio ones, as ACP has them (env as a list), and over HTTP where the agent takes that."""
    out = []
    for name, cfg in ctx.mcp.items():
        if cfg.get("url"):
            if http:
                out.append({"type": "http", "name": name, "url": cfg["url"], "headers": []})
        elif cfg.get("command"):
            out.append({"name": name, "command": cfg["command"], "args": list(cfg.get("args", [])), "env": [{"name": k, "value": v} for k, v in (cfg.get("env") or {}).items()]})
    return out


INITIALIZE = {"protocolVersion": 1, "clientCapabilities": {"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False},
              "clientInfo": {"name": "dashboard", "version": "1"}}
SETTLE = 60  # seconds a server has to answer a request that starts or opens a session


def model_option(session: dict) -> dict | None:
    """The session's config option that picks its model (agents say it as `configOptions`, or, the older way, as `models`)."""
    return next((o for o in session.get("configOptions") or [] if o.get("category") == "model" or o.get("id") == "model"), None)


def thought_option(options: list[dict]) -> dict | None:
    """The one that says how hard the model thinks, where the agent lets it be set (OpenCode's variants, Hermes' reasoning effort)."""
    return next((o for o in options if o.get("category") == "thought_level"), None)


def values_of(option: dict) -> list[str]:
    """What a config option can be set to."""
    return [str(o["value"]) for o in option.get("options") or [] if isinstance(o, dict) and "value" in o]


def current_model(session: dict) -> str:
    """The model a session is on."""
    option = model_option(session)
    return str((option or {}).get("currentValue") or (session.get("models") or {}).get("currentModelId") or "")


def catalog_of(session: dict) -> list[dict]:
    """The models a new session offers, the one it is on (the agent's default) first. Only that one has its efforts: the agent says
    them for the model a session is on (the others' are learned as chats run on them, AcpAdapter.learn)."""
    option, current = model_option(session), current_model(session)
    if option:
        found = [(str(o["value"]), str(o.get("name") or o["value"])) for o in option.get("options") or [] if isinstance(o, dict) and "value" in o]
    else:
        found = [(str(m["modelId"]), str(m.get("name") or m["modelId"])) for m in (session.get("models") or {}).get("availableModels") or [] if isinstance(m, dict) and m.get("modelId")]
    thought = thought_option(session.get("configOptions") or [])
    efforts, effort = (values_of(thought), str(thought.get("currentValue") or "")) if thought else ([], "")
    out = [model_entry(i, label, efforts if i == current else (), effort if i == current else "", default=i == current) for i, label in found]
    return sorted(out, key=lambda m: not m["default"])


def models(ctx: Ctx, spec: AcpSpec) -> list[dict]:
    """What the agent offers the account: a session of its own, in an empty folder, says its models. Not switched to any (an agent
    like OpenCode starts its next session on the last model chosen). RpcError if it cannot say (not installed, not signed in)."""
    with tempfile.TemporaryDirectory(prefix=f"dash-{spec.id}-") as d:
        probe = AcpAdapter(dataclasses.replace(ctx, cwd=Path(d), mcp={}, session=""), None, spec)  # type: ignore[arg-type]
        for trusted in (False, True):
            server = RpcProcess(spec.name, probe.argv(trusted), Path(d), probe.env())
            try:
                server.request("initialize", INITIALIZE, timeout=SETTLE)
                session = server.request("session/new", {"cwd": d, "mcpServers": []}, timeout=SETTLE) or {}
                return catalog_of(session) or [model_entry("", "Default", default=True)]
            except RpcError as e:
                if trusted or not spec.trust or not re.search(r"workspace trust", str(e), re.I):  # Cursor: told to trust the folder, then again
                    raise
            finally:
                server.stop(0.5)
    return []


class AcpAdapter(PerTurn):
    """An ACP agent for one chat: a server per turn, a session that goes on from turn to turn."""

    def __init__(self, ctx: Ctx, link: Link, spec: AcpSpec) -> None:
        super().__init__(ctx, link)
        self.spec, self.label, self.login = spec, spec.name, spec.login
        self.model, self.effort = ctx.model, ctx.effort
        self._session = ""
        self._retry_said = False
        self._heard: dict[str, dict] = {}  # all that has been said of each call going: some say one as their model is still writing it

    # ---- the program ----

    def argv(self, trusted: bool = False) -> list[str]:
        """The server's program and arguments (the command line saved in Settings applies)."""
        program = find(self.spec.programs)
        if not program:
            raise RpcError(f"{self.spec.name} is not installed here ({' or '.join(self.spec.programs)} is not on PATH).")
        return self.ctx.custom([program, *self.spec.args, *(self.spec.trust if trusted else ())])

    def env(self) -> dict[str, str]:
        """Its environment: the user's, less other agents' variables and any that would sign it in another way."""
        drop = (*OTHERS, *self.spec.drop)
        return {k: v for k, v in self.ctx.env.items() if not k.startswith(drop)}

    # ---- a turn ----

    def converse(self, text: str) -> None:
        try:
            self._converse(text, trusted=False)
        except RpcError as e:
            if self.spec.trust and re.search(r"workspace trust", str(e), re.I):  # Cursor: told to trust the folder, then again
                self._converse(text, trusted=True)
            else:
                raise

    def _converse(self, text: str, trusted: bool) -> None:
        """Start the server, open the session, send the prompt: its answer ends the turn."""
        ctx = self.ctx
        server = self.server = RpcProcess(self.spec.name, self.argv(trusted), ctx.cwd, self.env())
        server.on_notification, server.on_request = self._notified, self._requested
        self._heard.clear()
        self._retry_said = False
        self.started = False
        init = server.request("initialize", INITIALIZE, timeout=SETTLE) or {}
        caps = init.get("agentCapabilities") or {}
        settings = {"cwd": str(ctx.cwd), "mcpServers": mcp_params(ctx, bool((caps.get("mcpCapabilities") or {}).get("http")))}
        sid, session, fresh = self._open(server, caps, settings)
        self._session = sid
        options = self._pick_model(server, sid, session)
        model = self.model or current_model(session)
        self._pick_effort(server, sid, options, model, fresh)
        self.link.apply(lambda tr: tr.init(sid, model))
        preface = f"<system-instructions>\n{ctx.system}\n</system-instructions>\n\n" if fresh and ctx.system else ""
        self.started = True
        done = server.request("session/prompt", {"sessionId": sid, "prompt": [{"type": "text", "text": preface + text}]}) or {}
        self.started = False
        if done.get("stopReason") == "refusal":
            raise RpcError("it refused the request.")

    def _open(self, server: RpcProcess, caps: dict, settings: dict) -> tuple[str, dict, bool]:
        """The chat's session, resumed (without its history replayed) or loaded; else, or if the agent no longer has it, a new one."""
        sid = self.link.transcript.session_id or self.ctx.session
        if sid:
            # A capability is said by its presence: OpenCode's is `"resume": {}`, which is falsy here.
            ways = ["session/resume"] if (caps.get("sessionCapabilities") or {}).get("resume") not in (None, False) else []
            ways += ["session/load"] if caps.get("loadSession") else []
            for way in ways:
                try:
                    return sid, server.request(way, {"sessionId": sid, **settings}, timeout=60) or {}, False
                except RpcError:
                    if server.failure:
                        raise
        session = server.request("session/new", settings, timeout=60) or {}
        if not session.get("sessionId"):
            raise RpcError("it did not start a conversation.")
        return session["sessionId"], session, True

    def _pick_model(self, server: RpcProcess, sid: str, session: dict) -> list[dict]:
        """Put the session on the model the user picked, as the agent has it (a config option, else one of its models). Gives the
        session's config options as they are then."""
        options, want = session.get("configOptions") or [], self.model
        if not want or want == current_model(session):
            return options
        option = model_option(session)
        if option and want in values_of(option):
            set_to = server.request("session/set_config_option", {"sessionId": sid, "configId": option["id"], "value": want}, timeout=SETTLE) or {}
            return set_to.get("configOptions") or options
        if any(isinstance(m, dict) and m.get("modelId") == want for m in (session.get("models") or {}).get("availableModels") or []):
            server.request("session/set_model", {"sessionId": sid, "modelId": want}, timeout=SETTLE)
            return options
        if option or session.get("models"):
            raise RpcError(f"{self.spec.name} does not offer the model {want} now: pick another one.")
        return options

    def _pick_effort(self, server: RpcProcess, sid: str, options: list[dict], model: str, fresh: bool) -> None:
        """Tell the chat the efforts of the model the session is on, and put the session on the effort the user picked, if the agent has it."""
        option = thought_option(options)
        if not option:
            return
        efforts, now = values_of(option), str(option.get("currentValue") or "")
        self.link.learned(model, efforts, now if fresh and not self.model and not self.effort else "")
        if self.effort and self.effort != now and self.effort in efforts:
            server.request("session/set_config_option", {"sessionId": sid, "configId": option["id"], "value": self.effort}, timeout=SETTLE)

    def cancel(self) -> None:
        self.server.notify("session/cancel", {"sessionId": self._session})

    # ---- what it says ----

    def _notified(self, method: str, params: Any) -> None:
        if method != "session/update" or not isinstance(params, dict) or params.get("sessionId") != self._session or not self.link.live:
            return
        u = params.get("update") or {}
        kind = u.get("sessionUpdate")
        if kind == "usage_update":  # the tokens in its window and its size (stable ACP); it may come as the turn ends
            if isinstance(u.get("used"), (int, float)) and isinstance(u.get("size"), (int, float)):
                self.link.apply(lambda tr: tr.set_context(u["used"], u["size"]))
            return
        if not self.started:
            return
        if kind in ("agent_message_chunk", "agent_thought_chunk"):
            text = (u.get("content") or {}).get("text") or ""
            if text:
                self.link.apply(lambda tr: tr.speak("text" if kind == "agent_message_chunk" else "thinking", text))
        elif kind in ("tool_call", "tool_call_update"):
            self._called(u)
        elif kind == "session_info_update":  # OpenCode retries a provider that fails for minutes: say so once
            retry = (u.get("_meta") or {}).get("opencode/retry")
            if retry and not self._retry_said:
                self._retry_said = True
                why = ((retry.get("error") or {}).get("message") or "").split(".")[0]
                self.link.apply(lambda tr: tr.note(f"{self.spec.name} is retrying (attempt {retry.get('attempt', '?')}): {why or 'its provider does not answer'}. Stop ends it.", "warn"))

    def _called(self, update: dict) -> None:
        call = self._heard.get(update.get("toolCallId", ""), {}) | {k: v for k, v in update.items() if v is not None}
        tid = call.get("toolCallId")
        if not tid:
            return
        self._heard[tid] = call
        name, server, inp = describe(call, "dashboard" if "dashboard" in self.ctx.mcp else None)

        def start(tr) -> None:
            tr.end_speech("text")  # what it says after the call is another message
            tr.end_speech("thinking")
            tr.tool_start(tid, name, inp, server)
            if call.get("status") in ("completed", "failed"):
                tr.tool_end(tid, "The user did not allow it." if tid in self._declined else output_of(call), tid in self._declined or failed(call))

        self.link.apply(start)
        if call.get("status") in ("completed", "failed"):
            self._heard.pop(tid, None)

    def _requested(self, method: str, params: Any) -> Any:
        """The server's own requests: the permission it asks for waits for the user's answer."""
        if method != "session/request_permission":
            raise RpcError(f"The dashboard does not handle {method}.", -32601)
        params = params or {}
        tool = params.get("toolCall") or {}
        call = self._heard.get(tool.get("toolCallId", ""), {}) | {k: v for k, v in tool.items() if v is not None}
        name, server, inp = describe(call, "dashboard" if "dashboard" in self.ctx.mcp else None)
        options = params.get("options") or []
        by_kind = {o.get("kind"): o.get("optionId") for o in options}
        if server and server == "dashboard":  # the dashboard's own tools run without asking
            return {"outcome": {"outcome": "selected", "optionId": by_kind.get("allow_once") or by_kind.get("allow_always") or options[0]["optionId"]}}
        tid = call.get("toolCallId") or f"call-{self._n}"
        answer = self.ask(tid, ask_name(call, name, server), inp, ["allow_always"] if "allow_always" in by_kind else [], name, server)
        if answer is None:
            return {"outcome": {"outcome": "cancelled"}}
        allow, always = answer
        kinds = ("allow_always", "allow_once") if always else ("allow_once", "allow_always") if allow else ("reject_once", "reject_always")
        option = next((by_kind[k] for k in kinds if k in by_kind), None)
        return {"outcome": {"outcome": "selected", "optionId": option} if option else {"outcome": "cancelled"}}
