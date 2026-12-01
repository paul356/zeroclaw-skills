---
name: openai-compatible-clients
description: "Audit OpenAI-compatible clients: payload params & defaults."
---

# OpenAI-compatible API client integration & audit

How to add/verify parameters on OpenAI-compatible chat & vision call chains (HTTP payloads with `{model, messages}`), across providers that share the wire format but NOT the defaults.

## Auditing a call chain (is feature X on/off?)
1. Trace the full path: worker → service → provider function → the `_post_json`/request builder that assembles the body. Read the actual payload-construction lines, not just function signatures.
2. Grep the WHOLE repo for the feature's parameter family (e.g. `enable_thinking|reasoning_effort|thinking`) before concluding the code never sends it — a wrapper/gateway layer may inject it.
3. Check the DEPLOYED config, not `.env.example`: `.env` (gitignored) can override the default model/provider/base_url in code. `ls -la .env` first; if it is absent, the code defaults apply — say so explicitly.

## PITFALL — an omitted optional param is NOT "off"
Request bodies with only `{model, messages}` defer every unset parameter to the **provider/model default**, which varies by vendor and model family. Static conclusion "payload lacks it ⇒ disabled" is wrong.
- DashScope-compatible endpoints: qwen3-family defaults `enable_thinking=true` (thinking runs by default); qwen2.5-vl and gpt-4o-mini have no thinking concept.
- OpenAI-native: unknown fields are silently ignored; gpt-4o family has no thinking toggle.
- Anthropic is NOT this format: thinking is a separate param system on the messages API (default disabled unless `thinking: {type: "extended"}` is sent).

## Fix pattern — explicit beats implicit
When the task needs a guarantee (e.g. VL extraction where thinking burns tokens/latency for no quality gain):
1. Add config flags defaulting to the desired state, e.g. `TEXT_LLM_DISABLE_THINKING` / `VISION_LLM_DISABLE_THINKING` (bool, default `true`).
2. Thread the flag through the PUBLIC entry (chat / chat_vision) down to the payload builder, not only the low-level `_openai_xxx` — otherwise callers bypass it.
3. Emit `"enable_thinking": false` explicitly when the flag is on. This is safe across providers: honored by DashScope-compat, ignored by OpenAI-native, harmless for ollama.
4. To restore provider-default behavior: set flags false in `.env` — config-driven, no code change.

## Verify, don't assume
- Syntax-check every edited file (`python -m py_compile`).
- Instantiate `Settings()` in a throwaway `uv venv` (system python often lacks pydantic; project `.venv` may not exist) and assert the new flags load with the intended defaults.
- Intercept/mock the request builder and confirm `enable_thinking: false` actually lands in the outbound body for the flagged call path (chat and vision separately).
- Provider defaults digest: `references/provider-thinking-defaults.md`.
