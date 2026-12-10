#!/usr/bin/env python3
"""Local dashboard for your projects: dashboard.py [folder] [port] -> http://127.0.0.1:8765. See dash/core.py.
dashboard.py --mcp <project folder> is the MCP server agent tabs use for tasks and pages (dash/mcp.py)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
if __name__ == "__main__" and sys.argv[1:2] == ["--mcp"]:  # tasks and pages for agent tabs (dash/mcp.py)
    if len(sys.argv) != 3:
        sys.exit("usage: dashboard.py --mcp <project folder>")
    folder = sys.argv[2]
    sys.argv[1:] = []  # core reads a folder and port from argv
    from dash import core, mcp

    core.single(folder)
    mcp.serve()
    sys.exit()
from dash import core  # noqa: E402

core.load()
selfcheck = core.selfcheck

if __name__ == "__main__":
    core.main()
