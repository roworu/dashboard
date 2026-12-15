"""pi: a coding agent for terminal tabs (pi-coding-agent). It runs as `node`, so tmux sees that command."""

import json
import re

from dash.core import TOOLS, Agent, conf, run

CONF = conf(__name__)
# Busy: a braille spinner in the editor's top border, "── ⠋ Working ───", while it thinks, streams and runs tools.
# Not "escape interrupt": pi shows that in its help line all the time. No ask: pi has no permission prompts.
AGENT = Agent(
    name="pi",
    label="pi",
    cmd=lambda title, prompt: ["pi", *CONF.get("args", []), "-n", title] + ([prompt] if prompt else []),
    commands=("node", "pi"),
    busy=CONF.get("busy", r"^─+ [\u2800-\u28ff] \S"),
    ask=CONF.get("ask", ""),
    icon="M5 7h14M9 7v11M15 7v8a3 3 0 0 0 3 3",
    color="#22d3ee",
    resume=("--continue",),
    rules=("--append-system-prompt", "{}"),
    tools=lambda s: ["-e", str(TOOLS / "templates" / "pi-mcp.ts"), "--dashboard-mcp", json.dumps(s)],  # registerMcpServer, this session only
    # tool names have "_" for every other character, "-" too
    hide=lambda names: ["--exclude-tools", ",".join(f"mcp__{re.sub(r'[^A-Za-z0-9_]', '_', n)}__*" for n in names)],
)


def mcp_servers() -> list[dict] | str:
    """MCP servers from `pi mcp list --json` (it exits 1 when one is down, so the code says nothing)."""
    _, raw = run(["pi", "mcp", "list", "--json"], timeout=90)
    try:
        servers = json.loads(raw[raw.find("{"):])["servers"] if "{" in raw else None
    except (ValueError, KeyError, TypeError):
        servers = None
    if servers is None:
        return raw if "No MCP servers" not in raw else []
    return [{"name": s["name"], "st": "ok" if s.get("state") == "connected" else "bad", "detail": s.get("error") or str(s.get("state")),
             "where": f"{len(s.get('tools', []))} tools · {s.get('scope')}"} for s in servers]


AGENT.mcp = mcp_servers
