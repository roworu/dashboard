#!/usr/bin/env python3
"""A stand-in for `codex app-server`, for tests: no network, no account. It speaks the JSON-RPC of Codex's app-server the way Void's
client reads it (apps/desktop/src/main/cli-agents/codex.ts) and answers these turns:
  tool    runs a command: asks for approval (item/commandExecution/requestApproval) and goes on by the answer
  edit    a file change that asks for approval (item/fileChange/requestApproval)
  mcp     a call of the dashboard's MCP tool
  sleep   a command that runs until the turn is interrupted (turn/interrupt)
  fail    a turn that fails
  die     prints an error and exits 3
  other   says `got: <text>`  (a text starting with `slow` waits 1 s first)
It lists two models (model/list, two pages) and takes a model and an effort with turn/start.
FAKE_LOG (a file) gets one JSON line per start and per message it receives."""

import json
import os
import sys
import time

LOG = os.environ.get("FAKE_LOG")


def log(**kw) -> None:
    if LOG:
        with open(LOG, "a") as f:
            f.write(json.dumps(kw) + "\n")


log(start=sys.argv[1:], cwd=os.getcwd(), others=sorted(k for k in os.environ if k.startswith(("CLAUDE", "ANTHROPIC_"))),
    flags={k: v for k, v in os.environ.items() if k.startswith("FAKE_FLAG")})
inbox: list[dict] = []
turns = [0]


def out(m: dict) -> None:
    print(json.dumps({"jsonrpc": "2.0", **m}), flush=True)


def note(method: str, **params) -> None:
    out({"method": method, "params": params})


def read() -> dict | None:
    if inbox:
        return inbox.pop(0)
    line = sys.stdin.readline()
    return json.loads(line) if line else None


def wait_for(match) -> dict | None:
    held = []
    while True:
        m = read()
        if m is None:
            return None
        if match(m):
            inbox[:0] = held
            return m
        held.append(m)


def message(thread: str, text: str, n: int) -> None:
    mid = f"m{n}"
    for i, w in enumerate(text.split(" ")):
        note("item/agentMessage/delta", threadId=thread, itemId=mid, delta=w if i == 0 else " " + w)
    note("item/completed", threadId=thread, item={"type": "agentMessage", "id": mid, "text": text})


def turn(thread: str, tid: str, text: str, n: int) -> str:
    """Run a turn; returns its status."""
    if text.startswith("slow"):
        time.sleep(1)
    if text == "die":
        print("fake codex: it broke", file=sys.stderr, flush=True)
        sys.exit(3)
    if text == "fail":
        note("error", threadId=thread, error={"message": "boom", "codexErrorInfo": None}, willRetry=False)
        return "failed"
    if text == "tool":
        message(thread, "running it", n)
        note("item/started", threadId=thread, item={"type": "commandExecution", "id": "c1", "command": "/bin/zsh -lc 'ls'", "status": "inProgress"})
        out({"id": 900, "method": "item/commandExecution/requestApproval", "params": {"itemId": "c1", "command": "/bin/zsh -lc 'ls'"}})
        a = wait_for(lambda m: m.get("id") == 900 and "method" not in m)
        accepted = ((a or {}).get("result") or {}).get("decision") == "accept"
        log(decision=((a or {}).get("result") or {}).get("decision"))
        if accepted:
            note("item/completed", threadId=thread, item={"type": "commandExecution", "id": "c1", "command": "/bin/zsh -lc 'ls'", "status": "completed", "aggregatedOutput": "a b", "exitCode": 0})
            message(thread, "done", n + 100)
        else:
            note("item/completed", threadId=thread, item={"type": "commandExecution", "id": "c1", "command": "/bin/zsh -lc 'ls'", "status": "declined"})
            message(thread, "not run", n + 100)
    elif text == "edit":
        note("item/fileChange/patchUpdated", threadId=thread, itemId="f1", changes=[{"path": "a.py", "kind": {"type": "add"}, "diff": "x"}])
        out({"id": 901, "method": "item/fileChange/requestApproval", "params": {"itemId": "f1", "reason": "write a.py"}})
        a = wait_for(lambda m: m.get("id") == 901 and "method" not in m)
        ok = ((a or {}).get("result") or {}).get("decision") == "accept"
        note("item/completed", threadId=thread, item={"type": "fileChange", "id": "f1", "status": "completed" if ok else "declined", "changes": [{"path": "a.py", "kind": {"type": "add"}, "diff": "x"}]})
    elif text == "mcp":
        note("item/started", threadId=thread, item={"type": "mcpToolCall", "id": "k1", "server": "dashboard", "tool": "task_list", "status": "inProgress", "arguments": {}})
        note("item/completed", threadId=thread, item={"type": "mcpToolCall", "id": "k1", "server": "dashboard", "tool": "task_list", "status": "completed", "arguments": {},
             "result": {"content": [{"type": "text", "text": "no tasks"}]}})
    elif text == "sleep":
        note("item/started", threadId=thread, item={"type": "commandExecution", "id": "c2", "command": "sleep 60", "status": "inProgress"})
        i = wait_for(lambda m: m.get("method") == "turn/interrupt")
        out({"id": i["id"], "result": {}})
        log(interrupted=True)
        return "interrupted"
    else:
        message(thread, f"got: {text}", n)
    return "completed"


while (m := read()) is not None:
    method, rid, p = m.get("method"), m.get("id"), m.get("params") or {}
    if method:
        log(received=method, params=p)
    if method == "initialize":
        out({"id": rid, "result": {"userAgent": "fake-codex"}})
    elif method == "model/list":
        first = not p.get("cursor")
        out({"id": rid, "result": {"data": [{"id": "fake-5", "model": "fake-5", "displayName": "Fake 5", "description": "the usual one", "hidden": False, "isDefault": True,
                                             "defaultReasoningEffort": "medium", "supportedReasoningEfforts": [{"reasoningEffort": e, "description": e} for e in ("low", "medium", "high")]}]
                                  if first else [{"id": "fake-mini", "model": "fake-mini", "displayName": "Fake Mini", "description": "quick", "hidden": False, "isDefault": False,
                                                  "defaultReasoningEffort": "low", "supportedReasoningEfforts": [{"reasoningEffort": "low", "description": "low"}]}],
                         "nextCursor": "page2" if first else None}})
    elif method == "thread/start":
        out({"id": rid, "result": {"thread": {"id": "fake-thread-1"}}})
    elif method == "thread/resume":
        if p.get("threadId") == "fake-thread-1":
            out({"id": rid, "result": {"thread": {"id": "fake-thread-1"}}})
        else:
            out({"id": rid, "error": {"code": -32600, "message": "no rollout found for thread id " + str(p.get("threadId"))}})
    elif method == "turn/start":
        turns[0] += 1
        tid = f"turn-{turns[0]}"
        out({"id": rid, "result": {"turn": {"id": tid}}})
        text = p["input"][0]["text"]
        status = turn(p["threadId"], tid, text, turns[0])
        if status == "interrupted":
            note("turn/completed", threadId=p["threadId"], turn={"id": tid, "status": "interrupted"})
        elif status == "failed":
            note("turn/completed", threadId=p["threadId"], turn={"id": tid, "status": "failed", "error": {"message": "boom", "codexErrorInfo": None}})
        else:
            note("thread/tokenUsage/updated", threadId=p["threadId"], turnId=tid, tokenUsage={"last": {"totalTokens": 5000, "inputTokens": 4800, "outputTokens": 200},
                 "total": {"totalTokens": 9000}, "modelContextWindow": 128000})
            note("turn/completed", threadId=p["threadId"], turn={"id": tid, "status": "completed"})
    elif method == "turn/interrupt":
        out({"id": rid, "result": {}})
    elif rid is not None and method:
        out({"id": rid, "error": {"code": -32601, "message": f"unknown method {method}"}})
