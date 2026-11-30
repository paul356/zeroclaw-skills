---
name: ai-content-disclosure-labeling
description: Use when labeling AI-generated content for compliance.
---

# AI content disclosure labeling

For any surface that shows machine-generated content (miniprogram pages, public demo sites, decks, reports) under AIGC 标识 rules and an internal review-signoff policy. The failure mode to avoid is a **false** claim of human review inside an otherwise-correct AI label.

## 1. Server is the only source of truth for review status

- The API must expose a **dedicated required boolean** (e.g. `ai_disclosure.reviewed: bool`) with **no default**. Frontend renders a review claim only on `reviewed === true`.
- Never infer review from proxies: `script !== undefined`, `status == 'published'`, non-empty `source_refs`, or the presence of a notice string. Draft content has a script and is still unreviewed.
- Construct the flag explicitly at every server construction point: `True` only where `reviewer` **and** `reviewed_at` are both set; `False` for demo/category fallbacks and drafts. A DB `CHECK (status <> 'published' OR (reviewer IS NOT NULL AND reviewed_at IS NOT NULL))` is the backstop.
- Making the field required means a new frontend hitting an old backend gets `undefined` → unreviewed. That is the intended fail-closed direction; do not “fix” it with a default.

## 2. Three render states, decided in one function

| Server `notice` | `reviewed` | Rendered |
|---|---|---|
| non-empty | `true` | server `notice` verbatim |
| non-empty | not `true` | server `notice` **with any 人工审校 wording stripped**, else fallback label |
| empty | `true` | AI-assisted · 人工审校 |
| empty | not `true` | fallback label + disclaimer |

Implement as one pure function (`resolveAiNotice(serverNotice, reviewed)`) returning label + disclaimer lines, so pages never assemble copy inline.

## 3. Copy that passes

- Label line: `本内容由 AI 辅助生成`
- Disclaimer line: `仅供参考，请以展签与现场公示为准`
- Keep both as named constants (`AI_NOTICE_FALLBACK`, `DISCLAIMER`); one grep-able place, no duplicated literals in `.wxml`/JSX.

Rejected phrasings — do not reintroduce:

- `个人观点，仅供参考` — not an AI-generation notice, and factual content is not an opinion.
- Any `人工审校` text not backed by `reviewed === true`.
- Reassurance that omits “AI” entirely (e.g. only “内容仅供参考”).

## 4. Publish gate, not just a label

The label is honest only if the pipeline enforces review: the publish path requires `reviewer` + `reviewed_at` as explicit CLI arguments, blacklists automated reviewer names (`ai|system|auto|bot|test`), and takes `reviewed_at` from the real clock — no self-signed records.

## 5. Verification that actually proves it

1. Layered unit tests per state, including two adversarial ones: missing `reviewed` key → fallback label; `reviewed=false` **with** a server notice containing `人工审校` → that wording must be absent from rendered output.
2. Mutation check (run by the reviewer, not trusted from the implementer): flip `const reviewed = d?.reviewed === true` to `const reviewed = true`, rerun the page/guide tests, confirm the unreviewed-state tests go **red**, revert, re-run to green. Record pass/fail counts both ways.
3. Copy-redline scan: a script over `src/**` + tenant/config JSON grepping museum/brand names, `官方`, and banned review claims; run it after the revert so a clean run means zero hits on the real tree.

## Pitfalls

- Compliance docs that quote label text drift from code within days. Centralize the strings and have docs cite the constant names.
- `notice` from an older backend can embed “人工审校”; treat server text as untrusted for review claims, always strip when unverified.
- Never write an aggregate claim like “全部已审校” without checking the data: 117 cards all draft with `source_refs` coverage 0/117 makes that a false statement in copy, decks and BP alike.
