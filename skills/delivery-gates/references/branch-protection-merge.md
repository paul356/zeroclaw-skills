# Temporarily Relaxing and Restoring Branch Protection

Mechanics for the merge step in `references/ci-unavailable-merge-waiver.md`. Goal: clear
`required_status_checks` for the duration of one merge and put it back exactly as it was.

## Sequence

```bash
REPO=owner/name; BASE=main
# 1. snapshot (keep both the raw snapshot and the derived payloads)
gh api "repos/$REPO/branches/$BASE/protection" > /tmp/protection_snapshot.json

# 2. derive two payloads from the snapshot: relax (required_status_checks=null) and restore
python3 - <<'PY'
import json
p = json.load(open('/tmp/protection_snapshot.json'))
restore = {k: p[k] for k in (
    'required_status_checks', 'enforce_admins', 'required_pull_request_reviews',
    'restrictions', 'required_linear_history', 'allow_force_pushes', 'allow_deletions',
    'block_creations', 'required_conversation_resolution', 'lock_branch',
    'allow_fork_syncing') if k in p}
relax = dict(restore); relax['required_status_checks'] = None
json.dump(relax, open('/tmp/protection_relax.json', 'w'))
json.dump(restore, open('/tmp/protection_restore.json', 'w'))
PY

# 3. relax (check $? and print the body; never pipe to tail)
gh api -X PUT "repos/$REPO/branches/$BASE/protection" --input /tmp/protection_relax.json || echo RELAX_FAILED

# 4. merge from the merge base; do not pipe the merge command
gh pr merge <n> --squash --delete-branch || echo MERGE_FAILED

# 5. restore immediately, then read protection back
gh api -X PUT "repos/$REPO/branches/$BASE/protection" --input /tmp/protection_restore.json || echo RESTORE_FAILED
gh api "repos/$REPO/branches/$BASE/protection" --jq '{ctx: [.required_status_checks.contexts[]], strict: .required_status_checks.strict, admins: .enforce_admins.enabled, force: .allow_force_pushes.enabled, del: .allow_deletions.enabled}'
```

## Pitfalls

- **The PUT body must be a complete protection object.** Omit a top-level key and the API answers
  `422` listing the missing keys (`required_pull_request_reviews`, `restrictions`, …). Derive the
  payload from the GET snapshot instead of hand-writing it, and keep both derived files so the
  restore does not depend on retyping values.
- **`|| echo FAILED` on each mutating call.** A relax that silently failed leaves the merge blocked;
  a restore that silently failed leaves the branch open until someone notices. Print the failure and
  assert the read-back shows the expected contexts and `enforce_admins=true`.
- **Never pipe `gh api`/`gh pr merge` into `tail`/`head`** — `$?` then reports the pipe's tail, so a
  rejected request looks like success.
- **Only `required_status_checks` may change.** Reviews, linear history, force-push and deletion
  rules stay as they were; if a merge needs those relaxed too, stop and ask.
- **Confirm the snapshot is from *now*.** Re-GET protection right before deriving payloads; a stale
  snapshot restores an older rule set (e.g. an outdated required-context list).
