# Attributing red CI before touching code

Every red check has one of three owners: the diff, the workflow file, or
the account/runner infrastructure. Editing code for a failure owned by the
third one burns commits and moves the branch further from green.
Attribute first — the signature below settles it in one call.

## Signature: jobs die in seconds with zero steps

All jobs across all workflows finish in ~3-5 s, `gh pr checks` reports a
plain `fail`, and `gh api repos/$OWNER/$REPO/actions/jobs/<job-id>` shows
an empty `steps` list with no `runner_name`. No step ever ran, so nothing
in the diff was executed — this is infrastructure or account level, never
a test failure.

The reason lives in the job annotation, which `gh pr checks` does not show:

```bash
gh pr checks "$PR"                    # pass/fail only
gh run watch "$RUN_ID"                # prints an ANNOTATIONS block
gh run view "$RUN_ID" --log-failed    # usually empty when no step ran
gh api repos/$OWNER/$REPO/actions/jobs/<job-id>/annotations \
  -q '.[] | "\(.annotation_level): \(.message)"'
```

Read the annotation, then classify:

| Annotation text (substring) | Owner | Action |
|---|---|---|
| "recent account payments have failed" / "spending limit" | account billing | user fixes it in GitHub billing settings; no code change |
| "Invalid workflow file" / "workflow file issue" | the YAML | fix the workflow on the branch |
| "No runner matching the specified labels" | self-hosted labels | fix `runs-on` or register the runner |
| "concurrency group" | scheduling | free the group or narrow the key |

## Rules

- **Rerun once, not three times.** One rerun separates a transient
  scheduling hiccup from a persistent condition. Identical failure on the
  rerun means stop and report — further reruns only burn trust.
- **Do not "fix" unattributed red.** Commits added while chasing an
  unattributed check change the SHA, invalidate any review already posted
  against it, and still fail.
- **Local evidence is real evidence but it is not the gate.** Green local
  suites plus killed mutations justify reporting the code as verified; they
  do not satisfy a gate that requires named checks green at HEAD. Say
  plainly that the PR cannot merge until CI runs, and name the owner.
- **Quote the raw annotation, not a paraphrase.** The exact sentence is
  what the user needs in order to act; "CI is red" makes them re-diagnose
  what you already found.
- **Check the last known-good run before blaming the branch.** If the
  previous PR on the same workflows went green hours earlier, the variable
  is the account, not this diff.
- **CI is a hosted service owned by someone else.** When a bundled GitHub
  skill is not writable by the curator, this file is the reference to
  extend rather than trying to patch protected assets.
