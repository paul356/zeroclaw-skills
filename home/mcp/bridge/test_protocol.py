#!/usr/bin/env python3
"""test_protocol.py — 校验 bridge 的 MCP 帧是否符合 ZeroClaw 客户端的期待。

只测协议层（不联网）：initialize / notifications/initialized / tools/list /
tools/call（成功 + 未知工具）/ ping。退出码 0 = 全过。
"""

import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.join(HERE, "server.py")

REQUESTS = [
    {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2024-11-05",
        "capabilities": {},
        "clientInfo": {"name": "zeroclaw", "version": "test"},
    }},
    {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
    {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
    {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {
        "name": "execute_code", "arguments": {"code": "print('ok')"}}},
    {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {
        "name": "does_not_exist", "arguments": {}}},
    {"jsonrpc": "2.0", "id": 5, "method": "ping", "params": {}},
]


def main() -> int:
    payload = "".join(json.dumps(r) + "\n" for r in REQUESTS)
    done = subprocess.run(
        [sys.executable, SERVER], input=payload, capture_output=True, text=True, timeout=120
    )
    replies = {}
    for line in done.stdout.splitlines():
        if line.strip():
            msg = json.loads(line)
            replies[msg.get("id")] = msg

    failures = []

    def check(name, condition, detail=""):
        if condition:
            print(f"ok    {name}")
        else:
            print(f"FAIL  {name} {detail}")
            failures.append(name)

    init = replies.get(1, {}).get("result", {})
    check("initialize.protocolVersion",
          init.get("protocolVersion") == "2024-11-05", init.get("protocolVersion"))
    check("initialize.serverInfo", init.get("serverInfo", {}).get("name") == "bridge")
    check("initialize.capabilities.tools", "tools" in init.get("capabilities", {}))

    tools = replies.get(2, {}).get("result", {}).get("tools", [])
    names = {t["name"] for t in tools}
    check("tools/list", names == {"web_search", "web_extract", "execute_code", "process"}, names)
    check("tools/list schemas", all("inputSchema" in t and t.get("description") for t in tools))

    call = replies.get(3, {}).get("result", {})
    text = (call.get("content") or [{}])[0].get("text", "")
    check("tools/call execute_code", '"exit_code": 0' in text and "ok" in text)
    check("tools/call not isError", not call.get("isError"))

    bad = replies.get(4, {}).get("result", {})
    check("unknown tool -> isError", bad.get("isError") is True)

    check("ping", "result" in replies.get(5, {}))

    check("no stray stdout", done.stdout.count("\n") == len(REQUESTS) - 1,
          f"got {done.stdout.count(chr(10))} lines")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())