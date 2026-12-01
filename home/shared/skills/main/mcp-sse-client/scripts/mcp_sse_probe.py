#!/usr/bin/env python3
"""Probe any MCP server over HTTP+SSE with ZERO dependencies (stdlib only).

Usage:
  python3 mcp_sse_probe.py <sse_url>                     # handshake + tools/list
  python3 mcp_sse_probe.py <sse_url> <tool> '<json args>' # call one tool

Examples:
  python3 mcp_sse_probe.py http://127.0.0.1:4242/sse
  python3 mcp_sse_probe.py http://127.0.0.1:4242/sse wiki_search '{"query": "\u6f58\u6d69"}'

Designed to run on ANY machine (the user's laptop, a bare server) to arbitrate
whether a tunneled KB is legitimately empty. TLS note: use HTTPSConnection for
https:// endpoints.
"""

import http.client
import json
import queue
import sys
import threading
import urllib.parse

url = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:4242/sse"
parsed = urllib.parse.urlparse(url)
netloc, path = parsed.netloc, parsed.path or "/"
base = f"{parsed.scheme}://{netloc}"
msgs = queue.Queue()
CONN = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection


def reader():
    conn = CONN(netloc, timeout=30)
    conn.request("GET", path)
    resp = conn.getresponse()
    ev, data = None, []
    for raw in resp:
        line = raw.decode("utf-8", "replace").rstrip("\r\n")
        if line == "":
            if ev is not None:
                msgs.put((ev, "\n".join(data)))
            ev, data = None, []
            continue
        if line.startswith("event:"):
            ev = line[6:].strip()
        elif line.startswith("data:"):
            data.append(line[5:].strip())


threading.Thread(target=reader, daemon=True).start()

ev, ep = msgs.get(timeout=10)
print(f"handshake event={ev!r} endpoint={ep!r}", flush=True)
post_path = urllib.parse.urlparse(ep).path or "/messages/"


def post(body):
    conn = CONN(netloc, timeout=30)
    conn.request("POST", post_path, body=json.dumps(body),
                 headers={"Content-Type": "application/json"})
    conn.getresponse().read()  # 202 Accepted; real result arrives on the SSE stream


def rpc(i, method, params=None):
    body = {"jsonrpc": "2.0", "id": i, "method": method}
    if params is not None:
        body["params"] = params
    post(body)
    while True:
        ev2, data2 = msgs.get(timeout=30)
        if ev2 != "message":
            continue
        try:
            m = json.loads(data2)
        except Exception:
            continue
        if m.get("id") == i:
            return m


print("initialize...", flush=True)
out = rpc(1, "initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
                          "clientInfo": {"name": "probe", "version": "0.1"}})
print("intitle:", json.dumps(out, ensure_ascii=False)[:400], flush=True)
post({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})

if len(sys.argv) >= 4:
    tool, json_args = sys.argv[2], sys.argv[3]
    out = rpc(2, "tools/call", {"name": tool, "arguments": json.loads(json_args)})
    print(f"tools/call {tool}:", json.dumps(out, ensure_ascii=False)[:2000], flush=True)
else:
    out = rpc(2, "tools/list")
    print("tools/list:", json.dumps(out, ensure_ascii=False, indent=2), flush=True)
