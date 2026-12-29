"""Claude Code: a coding agent for chat tabs (dash/agents/claude.py) and the list of its MCP servers. It runs without a
terminal, signed in with its own `claude auth login`."""

from dash.agents.claude import ClaudeAdapter, models
from dash.core import Agent, run

AGENT = Agent(
    name="claude",
    label="Claude",
    make=ClaudeAdapter,
    models=models,
    program=("claude",),
    icon="M12 2v20M2 12h20M4.9 4.9l14.2 14.2M19.1 4.9L4.9 19.1",
    color="#d97757",
    modes=ClaudeAdapter.modes,
    how="Claude plan",
    login="claude auth login",
    recommended=True,
)


def mcp_servers() -> list[dict] | str:
    """MCP servers from `claude mcp list` ("name: command args - ✓ Connected"), or its output if none parse.
    st: ok, auth (needs a login) or bad; where: its command or address, or "claude.ai" for a connector of the account."""
    code, raw = run(["claude", "mcp", "list"], timeout=90)
    out = []
    for l in raw.splitlines():
        head, sep, state = l.rpartition(" - ")
        name, colon, where = head.partition(": ")
        if sep and colon:
            st = "ok" if "Connected" in state else "auth" if "auth" in state.lower() else "bad"
            web = name.startswith("claude.ai ")
            out.append({"name": name.removeprefix("claude.ai "), "st": st, "detail": state.lstrip("✓✗!⚠ ").strip(),
                        "where": "claude.ai" if web else where.strip()})
    return out if out or (code == 0 and "No MCP servers" in raw) else raw


AGENT.mcp = mcp_servers
