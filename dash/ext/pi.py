"""pi: a coding agent for terminal tabs (pi-coding-agent). It runs as `node`, so tmux sees that command."""

from dash.core import Agent, conf

CONF = conf(__name__)
# Busy/ask screens not checked yet (no model was set up): set `busy` and `ask` regexes in [pi] once seen.
# Not "escape interrupt": pi shows that in its help line all the time.
AGENT = Agent(
    name="pi",
    label="pi",
    cmd=lambda title, prompt: ["pi", *CONF.get("args", []), "-n", title] + ([prompt] if prompt else []),
    commands=("node", "pi"),
    busy=CONF.get("busy", ""),
    ask=CONF.get("ask", ""),
    icon="M5 7h14M9 7v11M15 7v8a3 3 0 0 0 3 3",
    color="#22d3ee",
    resume=("--continue",),
    rules=("--append-system-prompt", "{}"),
)
