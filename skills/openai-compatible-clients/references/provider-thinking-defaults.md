# Thinking/reasoning defaults by provider (OpenAI-compatible family)

| Endpoint | Model family | Default thinking | Disable param | Notes |
|---|---|---|---|---|
| DashScope compatible-mode | qwen3 (incl. qwen3-vl) | **ON** | `enable_thinking: false` | Documented default; omitted param = thinking runs. Exact reason to send the param explicitly. |
| DashScope compatible-mode | qwen2.5-vl, qwen2.5 | off | — (n/a) | No thinking concept. |
| OpenAI native | gpt-4o / gpt-4o-mini | off | — (n/a) | No thinking toggle; unknown extra fields silently ignored, so sending `enable_thinking: false` is harmless but inert. |
| OpenAI-compatible aggregators (vLLM, ollama, LM Studio) | chat models | off | — (n/a) | Extra fields typically ignored. |
| Anthropic messages API | claude-3-5/3-7 | off | `thinking: {type: "disabled"}` | SEPARATE param system — `enable_thinking` does nothing here; different body shape (`thinking` block only valid under certain budget rules). |

## Audit cheat sheet
- `grep -rniE "enable_thinking|reasoning_effort|thinking" src/` — zero hits only proves the code never SENDs it, not its server-side state.
- `ls -la .env` — absence means code defaults govern; presence means env wins (check `grep -i "llm" .env`).
- Provider switchers (openai/anthropic branches) need per-branch handling: one `disable_thinking` bool cannot magically control Anthropic's separate system.
