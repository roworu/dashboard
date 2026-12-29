"""An agent's server (an ACP agent, Codex's app-server): its own process, spoken to in JSON-RPC on its stdin and stdout, a
message a line. Void's rpc.ts does the same. One per turn, stopped once the turn is done, with everything it started."""

import json
import os
import signal
import subprocess
import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Any

NOT_HANDLED = -32601


class RpcError(Exception):
    """An error answer of the server (or one for its request that we give)."""

    def __init__(self, message: str, code: int = -32000) -> None:
        super().__init__(message)
        self.code = code


def not_handled(method: str) -> RpcError:
    """The error for a request we do not answer."""
    return RpcError(f"The dashboard does not handle {method}.", NOT_HANDLED)


def _refuse(method: str, params: Any) -> Any:
    raise not_handled(method)


class RpcProcess:
    """A server process and its JSON-RPC: requests wait for their answers, notifications and the server's own requests go to
    handlers. If the process ends, every request waiting fails with how it ended."""

    def __init__(self, name: str, argv: list[str], cwd: Path, env: dict[str, str]) -> None:
        self.name, self.argv = name, argv
        self.on_notification: Callable[[str, Any], None] = lambda method, params: None
        self.on_request: Callable[[str, Any], Any] = _refuse
        self.failure: Exception | None = None
        self.err: deque[str] = deque(maxlen=40)  # what it printed on stderr
        self._next = 0
        self._pending: dict[int, dict] = {}
        self._lock = threading.Lock()
        self._write = threading.Lock()
        self._exited = threading.Event()
        try:
            self.proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                         encoding="utf-8", errors="replace", bufsize=1, start_new_session=True)
        except OSError as e:
            raise RpcError(f"Could not start {name} ({argv[0]}): {e}") from e
        errs = threading.Thread(target=self._errors, daemon=True)
        errs.start()
        threading.Thread(target=self._read, args=(errs,), daemon=True).start()

    # ---- what it says ----

    def _errors(self) -> None:
        for line in self.proc.stderr:
            self.err.append(line.rstrip())

    def _read(self, errs: threading.Thread) -> None:
        for line in self.proc.stdout:
            try:
                m = json.loads(line)
            except ValueError:
                continue
            if not isinstance(m, dict):
                continue
            try:
                self._receive(m)
            except Exception as e:  # noqa: BLE001 (one bad message must not stop the server's reader)
                print(f"{self.name}: a message was not handled: {e!r}", flush=True)
        code = self.proc.wait()
        errs.join(1)
        for f in (self.proc.stdin, self.proc.stdout, self.proc.stderr):  # the pipes are done with
            try:
                f.close()
            except (OSError, ValueError):
                pass
        said = " ".join(list(self.err)[-3:])
        self._fail(RpcError(f"{self.name} stopped unexpectedly (exit code {code})" + (f": {said}" if said else ".")))
        self._exited.set()

    def _receive(self, m: dict) -> None:
        method, rid = m.get("method"), m.get("id")
        if method is None:  # an answer
            with self._lock:
                waiting = self._pending.pop(rid, None) if isinstance(rid, int) else None
            if waiting:
                waiting["answer"] = m
                waiting["event"].set()
        elif rid is None:
            self.on_notification(method, m.get("params"))
        else:  # its own request: answered on a thread of its own, as it may wait for the user
            threading.Thread(target=self._serve, args=(rid, method, m.get("params")), daemon=True).start()

    def _serve(self, rid: Any, method: str, params: Any) -> None:
        try:
            self._send({"id": rid, "result": self.on_request(method, params)})
        except RpcError as e:
            self._send({"id": rid, "error": {"code": e.code, "message": str(e)}})
        except Exception as e:  # noqa: BLE001
            self._send({"id": rid, "error": {"code": NOT_HANDLED, "message": str(e)}})

    def _fail(self, error: Exception) -> None:
        self.failure = self.failure or error
        with self._lock:
            waiting, self._pending = list(self._pending.values()), {}
        for w in waiting:
            w["event"].set()

    # ---- what we say ----

    def _send(self, message: dict) -> None:
        with self._write:
            try:
                self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", **message}, ensure_ascii=False) + "\n")
                self.proc.stdin.flush()
            except (OSError, ValueError):
                pass

    def request(self, method: str, params: Any = None, timeout: float | None = None) -> Any:
        """Ask the server and wait for its answer (its result); RpcError for its error, a timeout or its end."""
        if self.failure:
            raise self.failure
        with self._lock:
            self._next += 1
            rid = self._next
            waiting = self._pending[rid] = {"event": threading.Event(), "answer": None}
        self._send({"id": rid, "method": method, "params": params if params is not None else {}})
        if not waiting["event"].wait(timeout):
            with self._lock:
                self._pending.pop(rid, None)
            raise RpcError(f"{self.name} did not answer {method} in time.")
        m = waiting["answer"]
        if m is None:
            raise self.failure or RpcError(f"{self.name} stopped.")
        if "error" in m:
            e = m["error"] or {}
            raise RpcError(str(e.get("message", "error")), int(e.get("code", -32000)))
        return m.get("result")

    def notify(self, method: str, params: Any = None) -> None:
        """Tell the server something; no answer."""
        self._send({"method": method, "params": params if params is not None else {}})

    # ---- its end ----

    @property
    def alive(self) -> bool:
        """True while the process runs."""
        return self.proc.poll() is None

    def stop(self, grace: float = 2.0) -> None:
        """End it and everything it started (its own session): SIGTERM, then SIGKILL to what is left."""
        try:
            self.proc.stdin.close()
        except (OSError, ValueError):
            pass
        pgid = self.proc.pid
        for sig, wait in ((signal.SIGTERM, grace), (signal.SIGKILL, 1.0)):
            try:
                os.killpg(pgid, sig)
            except (ProcessLookupError, PermissionError):
                break
            end = time.time() + wait
            while time.time() < end and not self._exited.is_set():
                time.sleep(0.02)
            if self._exited.is_set():
                break
        self._exited.wait(0.5)
