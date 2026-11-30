# Merging When the Required Checks Cannot Run

Use when a protected base branch requires status checks that GitHub will never produce — Actions
billing/spend-limit failure (runs exist but show 0 steps), Actions disabled on the repo, or a
workflow that never triggers for this branch pattern.

This is the only legitimate path around criterion "required checks green on the reviewed SHA". It
requires **explicit, standing user authorization** recorded once (e.g. "use local tests instead of
CI"). Absent that authorization, a permanently missing check means the PR does not merge — do not
invent a waiver.

## Procedure

1. **Prove the checks are absent, not red.** `gh pr view <n> --json statusCheckRollup` and 
   `gh run list --branch <head-branch>` — job steps = 0 with a failure conclusion means the runner
   never started. Never relabel a genuinely red check as "unavailable".
2. **Reproduce the required checks locally, at the reviewed SHA**, using the same commands the
   workflow uses. Run every job the protection rule names, in one recorded run, and capture the
   tail of each job's summary plus the per-job test counts.
3. **Post the evidence on the PR** as a comment before merging: commit SHA, each job command, the
   pass counts, and the sentence stating the checks were substituted with local runs under the
   user's authorization. Put the same waiver sentence in the PR body. A merge with no evidence trail
   looks like a bypass in the audit log.
4. **Relax only the check requirement, merge, restore — in one uninterrupted sequence** (see
   `references/branch-protection-merge.md` for the API mechanics and the payload pitfall).
5. **Verify the restore by reading protection back**, not by trusting the PUT exit code: required
   contexts list, `enforce_admins`, `allow_force_pushes`, `allow_deletions`, review requirements.
6. Record the outcome on the tracking board/ticket: merge SHA, mergedAt, evidence link, and that
   protection was restored.

## Pitfalls

- **A 422 on the protection PUT takes effect as "no change" and is easy to mistake for success** if
  the command's stderr is suppressed or its status is read through a pipe. Print the response body
  and check `$?` of the `gh api` call itself; then confirm nothing changed before retrying.
- **A trimmed protection payload is rejected**: the PUT body must be a complete protection object —
  fields you are not changing still have to be present (as `null` or their current value). Derive the
  payload from a fresh `GET`, mutate one field, write it back.
- **The window is a window**: relax and restore in the same shell sequence as the merge. If the merge
  fails, restore anyway. Never leave the branch unprotected between turns.
- **Do not use auto-merge or `--admin`** as the shortcut; neither produces the evidence trail and
  both defeat the point of the waiver.
- **Do not re-run "check" by pushing an empty commit** to trigger CI that cannot start — it burns a
  review SHA and changes nothing.
