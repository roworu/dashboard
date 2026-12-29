"""ACP agents: every coding agent that speaks the Agent Client Protocol and is installed here (the table is dash/agents/acp.py,
Void's), each a chat agent like Claude Code. Settings → AI agent lists the ones it finds."""

from dash.agents.acp import SPECS, AcpAdapter, models
from dash.core import Agent

ICON = "M12 8V4H8M4 8h16v12H4zM2 14h2M20 14h2M9 13v2M15 13v2"  # a bot
AGENT_LIST = [Agent(name=s.id, label=s.name, make=lambda ctx, link, s=s: AcpAdapter(ctx, link, s), models=lambda ctx, s=s: models(ctx, s), program=tuple(s.programs), icon=ICON,
                    color="#6b7280", how=s.how, login=s.login) for s in SPECS]
