# Mutation-proofing a guard test before merging it

A green suite proves nothing about a claim unless at least one test goes red when the
claim is broken. When a PR's headline deliverable is "added regression test for X",
the acceptance step is not `pytest` passing — it is you breaking X and watching the
test fail.

## Procedure (parent/acceptance role, ~2 minutes)

1. Read the new test and name the invariant it claims to protect, in one sentence.
2. Load the fixture in-process and mutate the *input*, not the test:
   `data = json.loads(card_path.read_text()); data['field'] = 'broken value'`.
3. Call the same function the test calls and assert the detector returns hits
   **in the same shape the test asserts on** (do not re-implement the check — you
   would be testing your script, not theirs).
4. Confirm all tiers/variants are covered by the mutation, not just the one case
   the author demonstrated.
5. Only then run the suite. `pytest` green AFTER a red mutation is the evidence;
   `pytest` green alone is the author's self-report.

Run the mutation as a heredoc script under the repo venv so the output is quotable
in the PR/board comment:

```bash
cd backend && env -u DATABASE_URL .venv/bin/python - <<'PY'
import json; from pathlib import Path
from scripts.module import build_row  # same entry point as the test
card = json.loads(Path('content/fact-cards/x_01.json').read_text())
card['dynasty_detail'] = 'broken'
print(detect(build_row(card, 'brief')))
PY
```

## Pitfalls

- **A validator that measures something else is not a gate.** "24/24 passed the
  publish gate" is worthless if the gate checks field counts / redline words and
  the defect lives in the composed prose. Before citing a gate as quality proof,
  open it and state the property it actually tests; if the property differs from
  the claim, the gate is not evidence.
- **Symptom-layer tests rot, root-cause tests do not.** Assert both: the observable
  defect ("the assembled text has no splice") and the underlying invariant ("every
  consumed non-final fragment ends with a terminator"). A test on rendered copy
  alone silently stops protecting anything when the connectors are reworded; a test
  on the data invariant alone does not notice an assembler that drops terminators.
- **Mutation must be in-memory, never on disk.** Do not edit the fixture, run, and
  `git checkout --` it — an interrupted run leaves dirty data in the worktree and
  the next diff review is polluted. Mutate a loaded dict.
- **Do not accept a detector that only returns a boolean.** Require the hit
  location (field name / offset) so the failure message names what broke; a bare
  `assert not hits` makes triage guesswork on the next incident.
- **Parametrised over the fixed set, not the whole corpus.** Sweeping every card
  pins pre-existing dirty data as expected-failure noise and turns the test into
  an allowlist nobody prunes. Pin the set the PR actually fixed, plus an exclusion
  assertion so the set cannot silently shrink.

## When the guard protects produced text (compose/serialise layers)

Structured fields that are concatenated into prose (`field` + connector + `field`)
need an explicit terminator contract at the fragment level when the assembler does
not insert one. Two ways out, in order of preference:

1. Terminate at the source (`"商中期。"`) and strip the trailing punctuation in the
   presenter that renders it as a heading/label. Smallest change, no assembler
   surgery, keeps both the heading and the prose correct.
2. Teach the assembler to join sentences (`' '.join` with terminator insertion).
   Larger blast radius; only when several callers need it.

Never do neither: that is exactly the splice defect — `商中期` + `从形制与尺寸看`
renders as one unreadable sentence.
