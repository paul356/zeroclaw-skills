---
name: mcp-sse-client
description: "Use when probing MCP servers over SSE with raw JSON-RPC."
version: 1.0.0
author: Hermes Agent
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [mcp, sse, json-rpc, tools, integration]
    category: software-development
    related_skills: [llm-wiki, openai-compatible-clients]
---

# MCP SSE Client (raw, no SDK)

Interact with any **Model Context Protocol** server exposed over HTTP+SSE transport
(`http://host:port/sse`). The handshake and JSON-RPC flow are uniform across all MCP
servers; only the tool list and arg schemas differ per server. No MCP SDK required —
plain `httpx` + a streaming thread.

## When This Skill Activates

- User points at an `http(s)://.../sse` URL and says it is an MCP server
- Need to discover what tools an MCP server exposes, or call one
- Need to check whether a knowledge base served over MCP actually has content

## Circuit check

```bash
curl -sS -m 5 -i http://HOST:PORT/sse | head
```

A live MCP SSE server answers `200 OK`, `content-type: text/event-stream`, then an
`event: endpoint` / `data: /messages/?session_id=<id>` handshake.

**PITFALL — curl timing out here is EXPECTED, not a failure.** The stream stays open
forever; headers + the endpoint event are the whole signal. Read them, move on.

**PITFALL — plain HTTP paths are 404.** `/`, `/health`, `/api/pages`, `/list`, `/docs`,
`/openapi.json` all 404 on a pure MCP SSE server. The server exposes ONLY the SSE
transport; do not go hunting for a REST browse API.

## Client protocol

```python
# 1. Streaming GET on /sse in one thread (collects server->client messages)
# 2. POST JSON-RPC to /messages/?session_id=<id> (from the endpoint event)
# 3. Handshake order: initialize -> notifications/initialized -> tools/list -> tools/call
import httpx, queue, threading, json

msgs = queue.Queue()
base = "http://HOST:PORT"

def reader():
    with httpx.stream("GET", f"{base}/sse", timeout=None) as r:
        ev, data = None, []
        for line in r.iter_lines():
            if line == "":
                if ev is not None:
                    msgs.put((ev, "\n".join(data))); ev, data = None, []
                continue
            if line.startswith("event:"): ev = line[7:].strip()
            elif line.startswith("data:"): data.append(line[6:].strip())

threading.Thread(target=reader, daemon=True).start()
ev, ep = msgs.get(timeout=10)   # ('endpoint', '/messages/?session_id=...')
post = base + ep

def rpc(i, method, params=None):
    httpx.post(post, json={"jsonrpc": "2.0", "id": i, "method": method,
                           **({"params": params} if params else {})}, timeout=10)
    # then WAIT on msgs for a 'message' whose json 'id' == i

rpc(1, "initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
                      "clientInfo": {"name": "probe", "version": "0.1"}})
# after init reply:
httpx.post(post, json={"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})
rpc(2, "tools/list")
rpc(3, "tools/call", {"name": TOOL, "arguments": {...}})
```

**Zero-dependency variant:** `scripts/mcp_sse_probe.py` is a stdlib-only (no httpx,
no venv) port of this client — use it when the machine you need to probe lacks the
project's dependencies, e.g. a probe the user should run on their own computer.

## Pitfalls (the ones that cost real time)

- **Responses NEVER come from the POST.** The POST returns HTTP 202 `Accepted`;
the JSON-RPC result arrives asynchronously back on the SSE stream as `event: message`,
matched by the same `id` you sent. Block on the stream queue, not the POST return.
- **Validation errors are SUCCESS calls.** A missing required arg comes back as a normal
`result` whose `content[0].text` starts `Error executing tool ...: 1 validation error...`
with `isError: true`. Check `isError` before trusting content; don't treat it as a transport failure.
- **`-32602 Invalid request parameters` = skipped handshake.** Tool calls sent before
`initialize` + `notifications/initialized` complete are rejected server-side with
`-32602`; the script sees a JSON-RPC `error`, not a tool result. Always run the
handshake first and confirm `serverInfo` came back before calling any tool.
- **All-empty results usually mean the client never collected stream responses — not an
empty KB.** If the POST returns 202 Accepted and server logs show `Processing request`
/ `<tool> start: query=...`, the request executed: empty `content` on your side is a
client bug (the async `event: message` on the GET stream was read and discarded).
Prove the pipeline before diagnosing data: `initialize` must return `serverInfo`, and
a call that logs server-side `Processing request` while your script sees nothing is a
client problem until shown otherwise.
- **Defensive JSON:** guard for empty `content` lists before indexing `[0]` — one bad
call crashes the whole probe script otherwise.
- **Iterate aggressively on whole-session probes:** queue responses with `(event, payload)`
tuples, match by JSON-RPC `id`, run many calls in one script instead of one script per call.

## Empty-KB diagnosis

First prove the client pipeline: a `tools/call` that returns no `content` while the
server logs `Processing request` for that same call is a client bug (missed async
stream response), not an empty store. Confirm `initialize` returns `serverInfo`, and
that one search response actually arrives on the stream; only then inspect data.

Search returning 0 hits for EVERYTHING (even obvious terms) does NOT prove an empty
database — a broken/never-built search index looks identical. Confirm with a read call
on candidate paths (`index.md`, `README.md`, `<entity>.md`): if those all say
`Page not found`, the store genuinely has no pages.

**Reverse-tunnel caveat — check BEFORE concluding empty:** if the endpoint is a
`127.0.0.1` port on a server where `ss`/`ps`/`lsof`/docker inspection finds no owning
process or data directory, ask whether the port is an SSH reverse tunnel from the
user's own machine. If it is, all server-side 0-hit / Page-not-found results speak for
the tunnel target, not the local data — the user's local instance can be full and
search fine. Stop hunting the process; hand the user the stdlib-only probe
(`scripts/mcp_sse_probe.py`) to run on the machine that owns the data, and let ITS
output arbitrate whether the KB is empty.

**Then do not fabricate.** If asked to write a biography/career deck (or any content)
from an empty KB, say the source is empty and ask for the data directory or the raw
material — never invent a person's history to fill slides. Offer a generic skeleton
(cover / work history / tech stack / key projects / summary) labeled as a skeleton,
and propose the user's preferred workflow for intro decks: **outline first, ~5 pages,
simple** — present the outline for approval before building the deck.

## Server-specific notes

Protocol is uniform; the tools differ. Record specifics per server in
`references/llmwiki-mcp.md` (llmwiki instance at 127.0.0.1:4242) — extend that file,
don't fork a reference per session.
