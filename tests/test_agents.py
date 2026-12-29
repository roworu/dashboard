import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import HOME  # noqa: F401 (harness first)

from dash import agents


class Find(unittest.TestCase):
    """find looks on PATH and where installers put programs."""

    def make(self, d: Path, name: str) -> Path:
        f = d / name
        f.write_text("#!/bin/sh\n")
        f.chmod(f.stat().st_mode | stat.S_IEXEC)
        return f

    def test_on_path(self) -> None:
        d = Path(tempfile.mkdtemp())
        f = self.make(d, "my-agent-xyz")
        with mock.patch.dict(os.environ, {"PATH": str(d)}):
            self.assertEqual(agents.find(["nope-xyz", "my-agent-xyz"]), str(f))  # the first program that is there

    def test_where_installers_put_programs(self) -> None:
        d = HOME / ".local" / "bin"
        d.mkdir(parents=True, exist_ok=True)
        f = self.make(d, "agent-in-local-bin")
        self.addCleanup(f.unlink)
        with mock.patch.dict(os.environ, {"PATH": "/usr/bin"}):  # the server's own PATH is short
            self.assertEqual(agents.find(["agent-in-local-bin"]), str(f))

    def test_not_here(self) -> None:
        self.assertIsNone(agents.find(["no-such-agent-program-xyz"]))
        self.assertIsNone(agents.find([]))


if __name__ == "__main__":
    unittest.main()
