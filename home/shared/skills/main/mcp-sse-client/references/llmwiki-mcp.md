# llmwiki MCP instance (127.0.0.1:4242)

Observed 2026-10-13. Server: llmwiki v1.27.2, protocol 2025-03-26
(`serverInfo.name == "llmwiki"`, capabilities: tools only, no prompts/resources).

## Handshake endpoint

`http://127.0.0.1:4242/sse` → `event: endpoint`, `data: /messages/?session_id=<id>`.
POST JSON-RPC to `http://127.0.0.1:4242/messages/?session_id=<id>`.

## Tools (5)

| tool | args | notes |
|---|---|---|
| `wiki_search` | `query` (required), `top_k` (default 10), `format` (const "json") | ranked results: paths, titles, types, tags, scores, excerpts |
| `wiki_read` | `path` (required) | **path must be `wiki/<name>.md`**; bare names fail validation, `wiki/<name>.md` that doesn't exist says `Page not found` |
| `wiki_update` | `path`, `content` | **`content` is the FULL replacement markdown** (read-modify-write; reply `{"path":..., "action":"updated"}`); verify by `wiki_read` after |
| `wiki_ingest` | `source`, `dry_run` (default false) | local file or URL through existing ingest workflow |
| `wiki_lint` | `path` (optional) | Phase-4 placeholder |

## Resolved: earlier "0 hits everywhere"

Early probes showed 0 hits for every query and every `wiki_read` path missing — which
looked like an empty KB. Root cause was CLIENT-side: JSON-RPC responses come back
asynchronously on the GET SSE stream (`event: message`, matched by request `id`), and
the early probe scripts read only the POST response body. Server logs (202 Accepted +
`Processing request` + `wiki_search start`) showed every request executing fine.
Once the client kept the GET stream open and collected `event: message` by `id`, real
data appeared: `潘浩`/`panhao` → `wiki/entities/pan-hao.md`, `Hao Pan` →
`wiki/entities/hao-pan.md`, `系统架构师` → `wiki/sources/pan-hao-personal-intro.md`,
plus hits for 上海交通大学 / 华为 / LLM / RAG. The port IS a reverse tunnel from the
user's machine; responses flowing prove the tunnel carries real data.

## When asked for content FROM this KB

If the wiki is empty and the ask is a deliverable (e.g. a biography PPT): say the
source is empty, ask for the wiki data directory or the raw material, and offer a
labeled skeleton — never invent facts to fill slides. User pref for intro decks:
outline first, ~5 pages, simple, get outline approval before building.
