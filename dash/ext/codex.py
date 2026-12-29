"""Codex: a coding agent for chat tabs (dash/agents/codex.py), on the user's own `codex login`."""

from dash.agents.codex import CodexAdapter, models
from dash.core import Agent

AGENT = Agent(
    name="codex",
    label="Codex",
    make=CodexAdapter,
    models=models,
    program=("codex",),
    icon="M16 18l6-6-6-6M8 6l-6 6 6 6",
    color="#10a37f",
    how="ChatGPT plan or API key",
    login="codex login",
    recommended=True,
)
