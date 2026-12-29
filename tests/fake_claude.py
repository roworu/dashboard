#!/usr/bin/env python3
"""A stand-in for `claude -p --input-format stream-json --output-format stream-json`, for tests (no network, no account).

It prints the messages the real one prints (shapes captured from claude 2.1.352) for these user messages:
  tool    asks for a permission (Write), waits for the answer, then reports it
  sleep   runs a long command until the user interrupts it
  die     prints an error and exits 3
  other   answers `got: <text>` (a text starting with `slow` waits 1 s first)
It lists three models when asked to `initialize`, takes `set_model` and `apply_flag_settings` (their requests go to FAKE_LOG as
{"control": ...}) and reports the model it was started with (`--model`) or last given as the one of its next turns.
It answers `get_context_usage` as the real one does (its /context): 20000 tokens and 1000 more for each user message, of a 400000 window,
with two memory files (not logged: it is asked after every turn).
FAKE_LOG (a file) gets the program's arguments, one JSON line per start; `--resume <id>` is the session id it reports."""

import json
import os
import sys
import time

args = sys.argv[1:]
if args[:2] in (["mcp", "list"], ["auth", "status"]):  # what the dashboard asks of `claude` besides chats
    print("{}")
    sys.exit(0)
sid = args[args.index("--resume") + 1] if "--resume" in args else "fake-session-1"
if os.environ.get("FAKE_LOG"):
    with open(os.environ["FAKE_LOG"], "a") as f:
        f.write(json.dumps({"args": args, "cwd": os.getcwd(), "tab": os.environ.get("DASHBOARD_TAB"), "parent": os.environ.get("DASHBOARD_PARENT"),
                            "flags": {k: v for k, v in os.environ.items() if k.startswith("FAKE_FLAG")}}) + "\n")
n = 0
mode = args[args.index("--permission-mode") + 1] if "--permission-mode" in args else "default"
model = args[args.index("--model") + 1] if "--model" in args else "fake-model"
MODELS = [{"value": "default", "displayName": "Default (recommended)", "description": "Fake Sonnet", "supportsEffort": True, "supportedEffortLevels": ["low", "medium", "high"]},
          {"value": "opus", "displayName": "Fake Opus", "description": "For hard problems", "supportsEffort": True, "supportedEffortLevels": ["low", "medium", "high", "xhigh", "max"]},
          {"value": "haiku", "displayName": "Fake Haiku", "supportsEffort": False}]


turns = [0]  # user messages so far


def context() -> dict:
    messages = 1000 * turns[0]
    return {"categories": [{"id": "system_prompt", "name": "System prompt", "tokens": 3500, "color": "x", "kind": "used"}, {"id": "memory_files", "name": "Memory files", "tokens": 200, "kind": "used"},
                           {"id": "messages", "name": "Messages", "tokens": messages, "kind": "used"}, {"id": "tools_deferred", "name": "System tools (deferred)", "tokens": 18000, "kind": "deferred"},
                           {"id": "autocompact_buffer", "name": "Autocompact buffer", "tokens": 33000, "kind": "buffer"}, {"id": "free_space", "name": "Free space", "tokens": 340000, "kind": "free"}],
            "totalTokens": 20000 + messages, "maxTokens": 400000, "percentage": 5, "gridRows": [[]],
            "memoryFiles": [{"path": "/home/u/.claude/CLAUDE.md", "type": "User", "tokens": 184}, {"path": "/w/proj/CLAUDE.md", "type": "Project", "tokens": 19}]}


def log(**kw) -> None:
    if os.environ.get("FAKE_LOG"):
        with open(os.environ["FAKE_LOG"], "a") as f:
            f.write(json.dumps(kw) + "\n")


def out(m: dict) -> None:
    print(json.dumps({**m, "session_id": sid}), flush=True)


def say(text: str, mid: str) -> None:
    out({"type": "stream_event", "event": {"type": "message_start", "message": {"id": mid}}})
    out({"type": "stream_event", "event": {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}}})
    for w in text.split(" "):
        out({"type": "stream_event", "event": {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": w + " "}}})
    out({"type": "assistant", "message": {"id": mid, "content": [{"type": "text", "text": text}]}})
    out({"type": "stream_event", "event": {"type": "content_block_stop", "index": 0}})


def tool(tid: str, name: str, inp: dict, mid: str) -> None:
    out({"type": "assistant", "message": {"id": mid, "content": [{"type": "tool_use", "id": tid, "name": name, "input": inp}]}})


def result(**kw) -> None:
    out({"type": "result", "subtype": "success", "is_error": False, **kw})


def read():
    for line in sys.stdin:
        try:
            yield json.loads(line)
        except ValueError:
            pass


def answer(m: dict) -> bool:
    """True if m was a control request that needs no more than an answer."""
    global mode, model
    r = m.get("request") or {}
    sub = r.get("subtype")
    if sub == "set_permission_mode":
        mode = r["mode"]
    if sub == "set_model":
        log(control=sub, model=r.get("model"))
        model = r.get("model") or "fake-model"
        if model == "nope":
            out({"type": "control_response", "response": {"subtype": "error", "request_id": m["request_id"], "error": "Model 'nope' not found"}})
            return True
    if sub == "apply_flag_settings":
        log(control=sub, settings=r.get("settings"))
    if sub == "get_context_usage":
        out({"type": "control_response", "response": {"subtype": "success", "request_id": m["request_id"], "response": context()}})
        return True
    if sub == "initialize":
        out({"type": "control_response", "response": {"subtype": "success", "request_id": m["request_id"], "response": {"commands": [], "models": MODELS, "pid": os.getpid()}}})
        return True
    if sub in ("set_permission_mode", "interrupt", "set_model", "apply_flag_settings"):
        out({"type": "control_response", "response": {"subtype": "success", "request_id": m["request_id"], "response": {"mode": r.get("mode")} if r.get("mode") else {}}})
        return True
    return False


stdin = read()
for m in stdin:
    if m.get("type") == "control_request":
        answer(m)
        continue
    if m.get("type") != "user":
        continue
    text = m["message"]["content"]
    n += 1
    turns[0] += 1
    out({"type": "system", "subtype": "init", "model": model, "permissionMode": mode, "tools": []})
    if text == "die":
        print("fake claude: it broke", file=sys.stderr, flush=True)
        sys.exit(3)
    elif text == "tool":
        tool("T1", "Write", {"file_path": "/tmp/a.txt", "content": "hi"}, f"m{n}")
        out({"type": "control_request", "request_id": f"R{n}", "request": {"subtype": "can_use_tool", "tool_name": "Write", "display_name": "Write",
             "input": {"file_path": "/tmp/a.txt", "content": "hi"}, "tool_use_id": "T1", "permission_suggestions": [{"type": "setMode", "mode": "acceptEdits", "destination": "session"}]}})
        for r in stdin:
            if r.get("type") == "control_response":
                resp = r["response"]["response"]
                if os.environ.get("FAKE_LOG"):
                    with open(os.environ["FAKE_LOG"], "a") as f:
                        f.write(json.dumps({"response": resp}) + "\n")
                ok = resp.get("behavior") == "allow"
                out({"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "T1", "is_error": not ok,
                     "content": "File created" if ok else "The user doesn't want to proceed with this tool use."}]}})
                say("written" if ok else "not written", f"m{n}b")
                result()
                break
            answer(r)
    elif text == "sleep":
        tool("T2", "Bash", {"command": "sleep 60"}, f"m{n}")
        for r in stdin:
            if r.get("type") == "control_request" and r["request"]["subtype"] == "interrupt":
                answer(r)
                out({"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "T2", "is_error": True,
                     "content": "The user doesn't want to proceed with this tool use."}]}})
                result(subtype="error_during_execution", is_error=True)
                break
    else:
        if text.startswith("slow"):
            time.sleep(1)
        say(f"got: {text}", f"m{n}")
        result()
