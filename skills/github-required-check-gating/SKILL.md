---
name: github-required-check-gating
description: Use when a PR is BLOCKED by required status checks.
---

# Required-check gating on a protected branch

Class of task: a PR sits at `mergeStateStatus=BLOCKED` because required status checks never go green (CI billing outage, broken runners, or a rule bound to an app that no longer reports). Goal: determine *mechanically* whether the gate can be satisfied, and if not, unblock it in a way you can revert in one call.

## Procedure

1. **Snapshot before touching anything.** Write the current protection to a file you can PUT back verbatim.
   ```bash
   R=owner/repo
   gh api "repos/$R/rulesets" --jq '.[]|{id,name,enforcement}'      # rulesets, if any
   gh api "repos/$R/branches/main/protection" > /tmp/protection_backup.json 2>/dev/null
   gh api "repos/$R/rules/branches/main"                     # effective rules incl. integration_id
   ```
   A repo can be protected by a ruleset *or* by legacy branch protection, and a third party (including the user in the UI) can switch modes mid-session — re-read before every write instead of trusting what you read ten minutes ago. If `branches/main/protection` returns `404 Branch not protected`, the gate lives in the ruleset; deleting the ruleset without first `PUT`ting legacy protection leaves `main` unprotected.

2. **Read both sides of the gate for the exact SHA**: what the rule demands, and what has already been reported.
   ```bash
   SHA=$(gh pr view N --json headRefOid --jq .headRefOid)
   gh api "repos/$R/commits/$SHA/check-runs" --jq '{total:.total_count, runs:[.check_runs[]|{name,status,conclusion}]}'
   gh api "repos/$R/commits/$SHA/status" --jq '{state,total:.total_count}'
   ```

3. **Decide with the precedence rule, not with hope.** A required context resolves to its *worst* signal on that SHA: a `failure` check run outranks a `success` commit status with the identical name. So:
   - required rule carries non-null `integration_id` / `checks[].app_id` → only that app's check runs count; user-posted statuses carry `"app": null` and are ignored;
   - rule looks unbound **but** the SHA carries a failed check run for that name (typical when the CI workflow still schedules and dies — e.g. billing makes jobs fail with `steps=0` within seconds of the push) → statuses cannot unblock it either;
   - only when the context has *no* failing check run and no app binding does a posted `success` status actually count.
   Posting statuses and watching `mergeStateStatus` stay `BLOCKED` is the observed proof for the first two cases — do not repeat that experiment, and do not tell the user "local CI passed" as if it cleared the gate.

4. **If no status can win, offer exactly two honest routes** (do not invent a third):
   - **A. Admin bypass** — full `PUT /repos/$R/branches/main/protection` with `enforce_admins: false`, everything else copied from the backup. The gate keeps existing for everyone else, the owner can merge while the state stays `BLOCKED`, revert is one field. **Only exists on legacy (classic) protection** — `enforce_admins` is not part of a ruleset; a ruleset repo's equivalent is `bypass_actors` on `PUT /repos/$R/rulesets/<id>`, which requires resending the full body (conditions, rules, bypass list). If the gate is a ruleset and you are not the owner, say so instead of hunting for a field that does not exist.
   - **B. Drop the required checks** — `DELETE /repos/$R/branches/main/protection/required_status_checks` (keep deletion/force-push protections). Unblocks all actors; the checks must be re-added by hand when CI is healthy.
   - **C. Owner removes the required-check list (ruleset OR classic)** — the most common real outcome: the user says "I removed the checks". Effective rules then show `required_status_checks` present but with an empty `checks`/list, and the PR flips from `BLOCKED` to `UNSTABLE`/`MERGEABLE` with the old red check runs still attached. Verify with `gh api repos/$R/rules/branches/main --jq '[.[]|select(.type=="required_status_checks")]'` plus `gh pr view N --json mergeable,mergeStateStatus`, then merge normally — no further protection surgery.
   Prefer A: it keeps "the checks must exist" meaningful and is trivially reversible. State the trade-off in one table and let the user pick; do not silently weaken protection.

5. **Verify the chosen route for real.** Gate mechanics must be tested on a **non-draft** throwaway PR: a draft PR reports `BLOCKED` by definition, so a draft test cannot distinguish "status not accepted" from "still a draft". Push an empty commit on a temp branch, open the PR ready-for-review, post the statuses, poll `mergeStateStatus` 10–20 times, then close and delete the branch. Never leave the probe merged.

6. **Report in the same terms the record will be read in.** Statuses you post are "local equivalent verification at this SHA (CI did not run)" — never phrase them as CI results, and keep `target_url` pointing at the comment holding the raw evidence table. If you merged via bypass, say the merge was a bypass and that `mergeStateStatus` was still `BLOCKED` at merge time.

## Pitfalls

- **`UNSTABLE` is mergeable — do not wait on it.** `UNSTABLE` means every *required* check is satisfied and only non-required checks are red/pending (the usual shape right after the gate is relaxed, because the outage's red check runs are still attached). Confirm the required contexts in `statusCheckRollup`, then merge; polling for `CLEAN` after the gate is off never terminates. `BLOCKED` is the only "gate still on" state.
- **Re-read the effective rules, never a snapshot, when the owner may have acted.** A UI edit lands as a ruleset with the same id but different `rules[]`; `gh api repos/$R/rules/branches/<base>` is the only source that reflects it. Merging against a stale assumption is how you either weaken a gate unnecessarily or stall on one that is already gone.
- **`contexts`-only PUT does not create an app-free legacy gate.** `PUT .../protection` with `required_status_checks.contexts` and no `checks` reads back as `checks[].app_id = 15368` whenever an installed app has reported that exact context name. Verify by reading `checks[]` after the write; "I sent contexts only" is not evidence the binding is gone.
- **The workflow keeps firing during an outage.** Blocking merges does not stop pushes from scheduling the workflow; each push leaves fresh `failure` runs, so coverage gets worse the longer the outage lasts. Check `check-runs` on the new SHA before blaming the rule.
- **`gh pr view` keeps returning the last `mergeStateStatus` for closed PRs** — it is stale metadata, not a live gate state. Re-read the open PR you actually care about.
- **`PUT .../required_status_checks` sub-endpoints can 404** on some repos; the whole-resource `PUT /branches/main/protection` is the path that works, and it requires you to re-send every other setting (`enforce_admins`, `allow_force_pushes`, `allow_deletions`, `required_linear_history`, `required_pull_request_reviews`) from the backup.
- **Long local-CI reruns fill `/tmp`** (test fixtures leaving per-run storage dirs). Check `df -h /tmp` before writing evidence files, and clean leftovers from previous runs — a full `/tmp` turns file writes into `No space left on device` and kills an otherwise fine probe.
