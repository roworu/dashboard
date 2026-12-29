#!/usr/bin/env python3
"""A stand-in for an ACP agent (`opencode acp`, `gemini --acp`, ...), for tests: no network, no account. It speaks the Agent Client
Protocol over stdio the way the real ones do (shapes captured from OpenCode 2.5.1 and the ACP spec), and answers these prompts:
  tool    runs a command: asks permission (session/request_permission) and goes on by the answer
  think   a thought, then words
  sleep   a command that runs until the user cancels (session/cancel)
  die     prints an error and exits 3
  other   says `got: <text>`  (a text starting with `slow` waits 1 s first)
It offers two models (`fake/model`, `fake/big`) and an effort for each (a thought_level config option; FAKE_OLD_MODELS: the older `models`
and `session/set_model`, without efforts), set with session/set_config_option; a server starts on the first model at `medium`.
FAKE_LOG (a file) gets one JSON line per start (its arguments) and per message it receives, so tests see what was sent."""

import json
import os
import sys
import time

LOG = os.environ.get("FAKE_LOG")


def log(**kw) -> None:
    if LOG:
        with open(LOG, "a") as f:
            f.write(json.dumps(kw) + "\n")


log(start=sys.argv[1:], cwd=os.getcwd(), others=sorted(k for k in os.environ if k.startswith(("CLAUDE", "ANTHROPIC_", "CODEX_", "FAKE_KEY"))))
inbox: list[dict] = []
sessions = {"fake-acp-1": True}
OLD = bool(os.environ.get("FAKE_OLD_MODELS"))
EFFORTS = {"fake/model": ["low", "medium", "high"], "fake/big": ["low", "high"]}
state = {"model": "fake/model", "effort": "medium"}


def config() -> dict:
    """What a session says of its model and effort."""
    if OLD:
        return {"models": {"currentModelId": state["model"], "availableModels": [{"modelId": "fake/model", "name": "fake model"}, {"modelId": "fake/big", "name": "big model"}]}}
    return {"configOptions": [
        {"id": "model", "category": "model", "type": "select", "currentValue": state["model"], "options": [{"value": "fake/model", "name": "fake model"}, {"value": "fake/big", "name": "big model"}]},
        {"id": "effort", "category": "thought_level", "type": "select", "currentValue": state["effort"], "options": [{"value": e, "name": e} for e in EFFORTS[state["model"]]]}]}


def out(m: dict) -> None:
    print(json.dumps({"jsonrpc": "2.0", **m}), flush=True)


def update(sid: str, **u) -> None:
    out({"method": "session/update", "params": {"sessionId": sid, "update": u}})


def read() -> dict | None:
    if inbox:
        return inbox.pop(0)
    line = sys.stdin.readline()
    return json.loads(line) if line else None


def wait_for(match) -> dict | None:
    """The next message that match() likes; the others wait their turn."""
    held = []
    while True:
        m = read()
        if m is None:
            return None
        if match(m):
            inbox[:0] = held
            return m
        held.append(m)


def say(sid: str, text: str) -> None:
    for i, w in enumerate(text.split(" ")):
        update(sid, sessionUpdate="agent_message_chunk", content={"type": "text", "text": w if i == 0 else " " + w})


def prompt(rid: int, sid: str, text: str) -> None:
    n = [0]
    if text.startswith("slow"):
        time.sleep(1)
    if text == "die":
        print("fake acp: it broke", file=sys.stderr, flush=True)
        sys.exit(3)
    if text == "think":
        update(sid, sessionUpdate="agent_thought_chunk", content={"type": "text", "text": "hmm "})
        say(sid, "thought it over")
    elif text == "tool":
        say(sid, "running it")
        update(sid, sessionUpdate="tool_call", toolCallId="t1", title="ls", kind="execute", status="pending", rawInput={"command": "ls"})
        out({"id": 900, "method": "session/request_permission", "params": {"sessionId": sid, "toolCall": {"toolCallId": "t1", "title": "ls", "kind": "execute", "rawInput": {"command": "ls"}},
             "options": [{"optionId": "once", "name": "Allow", "kind": "allow_once"}, {"optionId": "always", "name": "Always", "kind": "allow_always"},
                         {"optionId": "no", "name": "Reject", "kind": "reject_once"}]}})
        a = wait_for(lambda m: m.get("id") == 900 and "method" not in m)
        log(permission=a and a.get("result"))
        chosen = ((a or {}).get("result") or {}).get("outcome", {}).get("optionId")
        if chosen in ("once", "always"):
            update(sid, sessionUpdate="tool_call_update", toolCallId="t1", status="completed", rawOutput={"stdout": "a b", "exit_code": 0}, content=[{"type": "content", "content": {"type": "text", "text": "a b"}}])
            say(sid, "done")
        else:
            update(sid, sessionUpdate="tool_call_update", toolCallId="t1", status="failed")
            say(sid, "not run")
    elif text == "sleep":
        update(sid, sessionUpdate="tool_call", toolCallId="t2", title="sleep 60", kind="execute", status="in_progress", rawInput={"command": "sleep 60"})
        wait_for(lambda m: m.get("method") == "session/cancel")
        log(cancelled=True)
        update(sid, sessionUpdate="tool_call_update", toolCallId="t2", status="failed")
        out({"id": rid, "result": {"stopReason": "cancelled"}})
        return
    else:
        say(sid, f"got: {text}")
    update(sid, sessionUpdate="usage_update", used=1200, size=200000)  # as the turn ends (stable ACP)
    out({"id": rid, "result": {"stopReason": "end_turn"}})


while (m := read()) is not None:
    method, rid, p = m.get("method"), m.get("id"), m.get("params") or {}
    if method:
        log(received=method, params=p)
    if method == "initialize":
        out({"id": rid, "result": {"protocolVersion": 1, "agentCapabilities": {"loadSession": True, "mcpCapabilities": {"http": False},
             "promptCapabilities": {"image": False}, "sessionCapabilities": {"resume": {}}}, "authMethods": []}})
    elif method == "session/new" and os.environ.get("FAKE_NEED_TRUST") and "--trust" not in sys.argv:  # Cursor, in a folder it was not told to trust
        out({"id": rid, "error": {"code": -32000, "message": "Workspace Trust required: run with --trust"}})
    elif method == "session/new":
        out({"id": rid, "result": {"sessionId": "fake-acp-1", **config()}})
    elif method in ("session/resume", "session/load"):
        if p.get("sessionId") in sessions:
            if method == "session/load":  # history is replayed as updates: not this turn's
                update(p["sessionId"], sessionUpdate="agent_message_chunk", content={"type": "text", "text": "OLD HISTORY"})
            out({"id": rid, "result": config()})
        else:
            out({"id": rid, "error": {"code": -32602, "message": "session not found"}})
    elif method == "session/set_config_option":
        if p.get("configId") == "model":
            state["model"] = p["value"]
            state["effort"] = "medium" if "medium" in EFFORTS[p["value"]] else EFFORTS[p["value"]][0]
        else:
            state["effort"] = p["value"]
        out({"id": rid, "result": config()})
    elif method == "session/set_model":
        state["model"] = p["modelId"]
        out({"id": rid, "result": {}})
    elif method == "session/prompt":
        content = p["prompt"][0]["text"] if p.get("prompt") else ""
        prompt(rid, p["sessionId"], content.split("</system-instructions>")[-1].strip() or content)
    elif rid is not None:
        out({"id": rid, "error": {"code": -32601, "message": f"unknown method {method}"}})
