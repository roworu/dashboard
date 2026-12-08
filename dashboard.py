#!/usr/bin/env python3
"""Local dashboard for a workspace: dashboard.py [workspace] [port] -> http://127.0.0.1:8765. See dash/core.py.
dashboard.py --hub serves the list of workspaces (dash/hub.py)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
if __name__ == "__main__" and sys.argv[1:2] == ["--hub"]:  # before core, which reads argv as a workspace
    from dash import hub

    hub.cli(sys.argv[1:])
    sys.exit()
from dash import core  # noqa: E402

core.load()
selfcheck = core.selfcheck

if __name__ == "__main__":
    core.main()
