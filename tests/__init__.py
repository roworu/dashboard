"""Test harness: a throwaway project and home, set up before any dash module is imported.

dash.core reads sys.argv (folder, port), the config files and HOME when it is imported, so this runs first. The
project is served in single mode (core.single): paths are plain paths in it, as an agent's MCP server sees them.
Run all tests: python3 -m unittest discover -s tests -t ."""

import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

CODE = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp(prefix="dashboard-tests-")).resolve()  # macOS: /var is a link to /private/var, and the code resolves paths
atexit.register(shutil.rmtree, TMP, ignore_errors=True)
HOME = TMP / "home"
WS = TMP / "ws"  # the project the dashboard serves in tests
for d in (HOME, WS):
    d.mkdir(parents=True)
os.environ.update(
    HOME=str(HOME),
    XDG_CONFIG_HOME=str(HOME / ".config"),
    XDG_STATE_HOME=str(HOME / ".local" / "state"),
    GIT_CONFIG_NOSYSTEM="1",
)
os.environ.pop("DASHBOARD_TOKEN", None)
sys.argv = ["dashboard.py", str(WS), "0"]
sys.path.insert(0, str(CODE))

from dash import core  # noqa: E402

core.single(WS)
core.load()  # every extension in defaults.toml, like a real start (without start() side effects)
core.AGENTS["second"] = core.Agent("second", "Second", program=("second-agent",), recommended=True, how="a stand-in second agent, for tests that need two")
