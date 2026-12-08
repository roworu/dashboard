"""opencode: a coding agent for terminal tabs (https://opencode.ai)."""

from dash.core import Agent, conf

CONF = conf(__name__)
# Screen: "esc interrupt" in the bottom bar only while it works (checked with v2.4). The ask pattern is a guess.
AGENT = Agent(
    name="opencode",
    label="opencode",
    cmd=lambda title, prompt: ["opencode", *CONF.get("args", [])] + (["--prompt", prompt] if prompt else []),
    commands=("opencode",),
    busy=CONF.get("busy", r"esc interrupt"),
    ask=CONF.get("ask", r"Permission required|Allow once"),
    icon="M4 4h16v16H4zM9 9h6v6H9z",
    color="#fbbf24",
    resume=("--continue",),
)
