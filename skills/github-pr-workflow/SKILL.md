---
name: github-pr-workflow
description: "GitHub PR lifecycle: branch, commit, open, CI, merge."
version: 1.7.1
author: Hermes Agent
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [GitHub, Pull-Requests, CI/CD, Git, Automation, Merge]
    related_skills: [github-auth, github-code-review]
---

# GitHub Pull Request Workflow

Complete guide for the PR lifecycle. Each section shows the `gh` path first, then the `git` + `curl` fallback for machines without `gh`.

> **Implementation is always delegated to omp (user convention 2026-09-24).** Every implementation step in this workflow — writing code, fixing bugs, adding tests, writing helper scripts — runs through the `omp` CLI. Hermes only writes the task book (self-contained: requirement, acceptance criteria, test expectations, scope limits), conveys design intent in the task book or via steer, and reviews the result. Never write code or tests yourself; the only exception is omp being unavailable (timeout, environment failure), and the delivery note must state why. Each issue/task uses exactly one dedicated omp session: start it with `omp -p` and record the session id, then continue the same session for every later round (`omp -r <absolute jsonl path>`), never a new one. See the `omp` skill.

## Prerequisites

- Authenticated with GitHub (see `github-auth` skill)
- Inside a git repository with a GitHub remote

### Quick Auth Detection

```bash
# Determine which method to use throughout this workflow
if command -v gh &>/dev/null && gh auth status &>/dev/null; then
  echo "Using: gh"
else
  echo "Using: git + curl (token)"
  # Ensure we have a token for API calls
  if [ -z "$GITHUB_TOKEN" ]; then
    if _hermes_env="${HERMES_HOME:-$HOME/.hermes}/.env"; [ -f "$_hermes_env" ] && grep -q "^GITHUB_TOKEN=" "$_hermes_env"; then
      GITHUB_TOKEN=$(grep "^GITHUB_TOKEN=" "$_hermes_env" | head -1 | cut -d= -f2 | tr -d '\n\r')
    elif grep -q "github.com" ~/.git-credentials 2>/dev/null; then
      GITHUB_TOKEN=$(uv run python3 "${HERMES_HOME:-$HOME/.hermes}/skills/github/github-auth/scripts/git-credential-token.py")
    fi
  fi
fi
```

### Extracting Owner/Repo from the Git Remote

Many `curl` commands need `owner/repo`. Extract it from the git remote:

```bash
# Works for both HTTPS and SSH remote URLs
REMOTE_URL=$(git remote get-url origin)
OWNER_REPO=$(echo "$REMOTE_URL" | sed -E 's|.*github\.com[:/]||; s|\.git$||')
OWNER=$(echo "$OWNER_REPO" | cut -d/ -f1)
REPO=$(echo "$OWNER_REPO" | cut -d/ -f2)
echo "Owner: $OWNER, Repo: $REPO"
```

---

## Workflow Overview

Every change, from issue to release, follows the table below. **Each stage has a defined owner and exit condition; if the exit condition does not hold, stay in that stage** instead of jumping ahead.

| # | Stage | Owner | Output | Exit condition |
|---|---|---|---|---|
| 0 | Read branch policy | Parent | Confirmed base and allowed merge method | Verified with `gh api .../rules/branches/*` (§0) |
| 1 | Create branch | Parent | `fix/*` or `feat/*` off the latest `origin/develop`; one worktree per parallel issue | Branch starts from `develop`, not `main` (§1) |
| 2 | Implement | **omp implementation session** (one per issue) | Code, tests, self-check output (targeted tests + mutation / lint; the full suite runs in CI) | All pass and the diff stays inside the issue scope (§2) |
| 3 | Commit and push | omp or parent | Conventional Commits, one topic per commit, pushed to the PR branch | No unrelated changes; the branch on the remote already carries the round (§3) |
| 4 | Open PR | Parent | PR with `--base develop`, English body, `Fixes #N.` on its own line | Body has no local paths or non-English text; base is correct (§4) |
| 5 | **Independent review** | **omp reviewer session** (isolated from implementation; returns the report only) | English PR comment **posted by the parent**, carrying the reviewed HEAD SHA and a P0/P1/P2 list | Acceptable review verdict (§5 Ready-to-Merge Criteria) |
| 6 | CI | Parent watches | Required check results | All required checks green on that SHA; infrastructure failures are only re-run (§6) |
| 7 | **Fix round (the loop)** | Parent dispatches, implementation session edits, reviewer re-reviews, parent posts the comment | New commit **pushed** plus a **new PR comment naming the new SHA**, or a "ready to merge" report | **Check the exit condition first** (§7 Step 1): ready-to-merge criteria hold → report ready and stop; otherwise fix CI failures or review findings, push, re-review, post the round's comment, repeat |
| 8 | Merge | Parent, autonomously once §5 holds | Merge commit | All four §5 criteria hold on the **current** HEAD at merge time; →`develop`: `--squash --delete-branch`; `develop→main`: `--merge` without `--delete-branch` (§8) |
| 9 | Wrap up | Parent | Issue closed, worktree removed, local branch synced | With `base=develop`, close the issue **manually** (§8) |
| 10 | Release (when needed) | Parent | `develop→main` PR → tag → release | New version on PyPI; release asset sha256 matches `SHA256SUMS` |

**Stages 5 and 6 run in parallel, not one after the other.** As soon as the PR exists, the review session and CI start together and never wait for each other; the numbering is listing order only. Stage 7 is the single loop that consumes both outputs: it re-checks the exit condition at the top of every iteration, exits when the ready-to-merge criteria hold, and stage 8 then merges without asking (§8).

Three rules every round obeys — they bind the overview, not just §5/§7:

1. **Push before review.** A review always targets a pushed commit (`origin/<branch>`'s HEAD SHA); never review an uncommitted working tree. If the implementation is still dirty, commit and push it first — otherwise there is no SHA to review and no SHA to name in the comment. Stage 3 is therefore *commit and push*, not commit alone.
2. **Every round pushes its fixes.** A round ends only when the fixes are committed and pushed to the PR branch, so CI runs on them and the next review has something to read. Locally passing tests are not a finished round.
3. **Every round's verdict is posted to the PR.** The parent posts the reviewer's report with `gh pr comment <N> --body-file <file>` — first review and every re-review, each naming the SHA it reviewed. A verdict that exists only in the chat or in a session log is an unfinished round.

Three structural constraints:

1. **Nobody merges their own work.** Implementation runs in the omp implementation session, review in a different omp session, and the merge only happens when §5 holds (re-checked at merge time, never from a stale report). One session writing and reviewing its own code makes the review meaningless.
2. **Stage 7 is a loop, and its exit is the §5 verdict.** CI failures and review findings are the same loop (§7); each iteration starts by checking whether the PR is already ready, and the moment all four §5 criteria hold the parent merges it (`--squash --delete-branch`) and reports the merge — no further approval round (user convention 2026-11-13).
3. **§9 has a copy-pasteable command sequence.** The table only tells you which stage you are in and what its exit condition is.

## 0. Branch Policy (check it, don't guess)

**Branch protection and merge methods differ per repository — never copy conclusions from another repo.** Check two things first:

```bash
# Which branch is the default (usually main, but not always)
gh repo view --json defaultBranchRef --jq .defaultBranchRef.name

# Ruleset of the target base: allowed merge methods, required checks, up-to-date policy, deletion policy
gh api repos/$OWNER/$REPO/rules/branches/<base> --jq '[.[]|{type:.type,params:.parameters}]'
```

How to read the result:

- The names in `required_status_checks` are the required checks; all of them must be green on the same SHA before merging.
- Check `integration_id` on each required check. A non-null value binds the check to one GitHub App (`15368` = GitHub Actions), and then only that app's check runs can satisfy it — a commit status posted by a user token will not count (§6 *billing-blocked substitution*). `null` means context matching only, so any source counts.
- `allowed_merge_methods` / `required_linear_history` decide whether squash is allowed or only merge commits are.
- `strict_required_status_checks_policy: true` means the branch must already contain the latest base tip before merging.
- `deletion` / `non_fast_forward` forbid branch deletion and force-push; **these rules protect the default branch only**, so a non-default development branch such as `develop` can still be deleted by `--delete-branch`.

Measured example (KiCad-AI-Assistant, Nov 2026; reference only — re-check for any other repository):

| Target branch | Allowed merge methods | Required checks | Other constraints |
|---|---|---|---|
| `develop` (base for feature PRs) | squash (or merge) | Lint and Format, Test Python 3.13, Security Scan, Test Windows (integration), Build Package | `strict_required_status_checks_policy: true`; deletion and force-push blocked |
| `main` (only receives develop sync PRs) | **merge commits only** | the five checks above plus `check-source` | only accepts PRs originating from this repo's `develop` branch (`enforce-develop-pr.yml`) |

General conclusions drawn from that example:

- **Feature PRs target the development branch (`develop` here), not the default branch.** The default is usually `main`, so omitting `--base` lands there and then gets rejected by the source check (`check-source`). When that check fails, re-check the base first instead of digging into the workflow config.
- **Development branch → default branch usually allows merge commits only.** Such a PR merged with `--squash` is rejected by the ruleset, and **never** pass `--delete-branch` — it would delete the development branch.

## 1. Branch Creation

This part is pure `git` — identical either way:

```bash
# Branch off develop (features and fixes both start from develop, never from main)
git fetch origin
git checkout develop && git pull --ff-only origin develop

# Create and switch to a new branch
git checkout -b feat/add-user-authentication
```

Branch naming conventions:
- `feat/description` — new features
- `fix/description` — bug fixes
- `refactor/description` — code restructuring
- `docs/description` — documentation
- `ci/description` — CI/CD changes

### One worktree per parallel issue

When several issues are in flight, give each one its own worktree so two omp sessions never fight over the same working directory:

```bash
git worktree add ../<repo>-<issue> -b fix/<issue-slug> origin/develop
```

Clean up after the merge (`rm -rf` alone leaves worktree metadata behind):

```bash
git worktree remove ../<repo>-<issue> --force
git worktree prune
```

## 2. Implementation (delegated to omp)

Implementation never happens in this conversation — it is delegated (see the delegation note at the top).

Write the task book before starting omp. It must carry, in full:

- the requirement and the problem it solves (link the issue)
- acceptance criteria stated so they can be checked
- the tests to add or update, plus the command that proves them
- explicit scope limits ("change only these files", "do not touch X")
- for fix rounds: every finding with `file:line` evidence

One session per issue: start with `omp -p @taskbook.md --cwd .` and record the jsonl path; every later round continues that session with `omp -r <absolute jsonl path> @taskbook.md`. Never start a second session for the same issue.

Acceptance is yours, not omp's self-report: re-run the targeted tests and lint, and mutate a key assertion (break it, confirm the test now fails); the full suite runs in CI on the pushed SHA (§5 *Reviewer test scope*), so do not block a round on it. Read the diff and confirm it stayed inside scope. Only then go to §3.

## 3. Commits

Code changes are produced by omp (see the delegation rule at the top: one omp session per issue). The commit itself can be made by omp after the changes are done, or by Hermes once the change has been accepted (§2). Confirm the diff matches the task book before committing; do not carry unrelated edits.

```bash
# Stage specific files
git add src/auth.py src/models/user.py tests/test_auth.py

# Commit with a conventional commit message
git commit -m "feat: add JWT-based user authentication

- Add login/register endpoints
- Add User model with password hashing
- Add auth middleware for protected routes
- Add unit tests for auth flow"
```

Commit message format (Conventional Commits):
```
type(scope): short description

Longer explanation if needed. Wrap at 72 characters.
```

Types: `feat`, `fix`, `refactor`, `docs`, `test`, `ci`, `chore`, `perf`

## 4. Pushing and Creating a PR

> **PRs are written in English (user convention 2026-10-07).** Title and body — summary, changes, test plan — are all English; Chinese is only used when talking to the user. Check the body for leftover non-English text before creating the PR.
>
> **Always pass `--base develop`** (§0). Omitting it targets the default branch `main`.
>
> **The title becomes the final commit subject.** After the squash, the commit message is taken from the PR title, so the title must be in Conventional Commits form; keep the issue number in the body, not the title.
>
> **No local machine details in the body (user convention 2026-11-09).** Never include absolute paths, home directories, `/tmp`, hostnames, extraction directories, local install paths, or omp session ids. Write commands in a generic form (e.g. `kicad-cli`); versions are fine, paths are not. Self-check before creating the PR:
>
> ```bash
> grep -nE '/home/|/tmp/|squashfs|\.jsonl' body.md   # must print nothing
> ```
>
> **Link the issue with `Fixes #N.` on its own line** (user convention): put it at the end of the body, never glued to another sentence.

### Push the Branch (same either way)

```bash
git push -u origin HEAD
```

### Create the PR

**With gh:**

```bash
gh pr create \
  --base develop \
  --title "feat: add JWT-based user authentication" \
  --body "## Summary
- Adds login and register API endpoints
- JWT token generation and validation

**Test Plan**
- [ ] Unit tests pass

Fixes #42."
```

Options: `--draft`, `--reviewer user1,user2`, `--label "enhancement"`.

**With git + curl:**

```bash
BRANCH=$(git branch --show-current)

curl -s -X POST \
  -H "Authorization: token ***" \
  -H "Accept: application/vnd.github.v3+json" \
  https://api.github.com/repos/$OWNER/$REPO/pulls \
  -d "{
    \"title\": \"feat: add JWT-based user authentication\",
    \"body\": \"## Summary\nAdds login and register API endpoints.\n\nFixes #42.\",
    \"head\": \"$BRANCH\",
    \"base\": \"develop\"
  }"
```

The response JSON includes the PR `number` — save it for later commands.

To create as a draft, add `"draft": true` to the JSON body.

## 5. Review: Setup, Verdict, and Triage of Findings

**Position**: `create branch → implement (omp) → push → open PR → independent review (this section, in parallel with CI) → fix rounds, whose exit check certifies readiness (§7) → merge (§8)`. The review must be finished before telling the user the PR is ready to merge. **Green CI is not a passed review, and an APPROVE is not green CI** — both are readiness conditions.

User convention 2026-09-28: once a PR exists, run the code review in a **separate omp session**, strictly isolated from the implementation session.

**This applies to every PR type — revert PRs, docs-only PRs, and small fixes included.** Schedule the independent review immediately after creation and complete it before reporting "PR is ready"; the user will ask "did the independent review pass?" as an acceptance check, and answering only when asked means the step was skipped (it has actually been skipped once for a revert PR and once for a small fix). Revert PRs have an extra acceptance check: `git diff <reverted squash commit>^ <head>` must be empty (byte-identical tree to the pre-feature state), and a repo-wide grep for the removed symbols must show zero references (definitions, imports, call sites, and test classes all gone).

1. **Start a separate review session**: `omp -p @review_taskbook.md ...`, never reuse the implementation session. Findings are later fixed in the implementation session.
2. **The review task book must state**: strictly read-only (no file writes, no code edits, no commits, no pushes, **no PR comments**), review scope (commit range, e.g. `git log --oneline base..HEAD`), review dimensions, **test scope (targeted tests of the changed files plus mutation — full suite forbidden, see *Reviewer test scope* below)**, output format (structured report, every finding with `file:line` evidence, P0/P1/P2 priority list), and the report language. The reviewer **returns** the report; it never posts, comments, commits, or pushes — posting is the parent's job (§5.4). **Review only pushed commits**: never point a review at an uncommitted working tree. If the implementation is not committed and pushed yet, commit and push first, then review `origin/<branch>`.
3. **The parent spot-checks the key findings** (do not trust self-reports): pick the two or three heaviest claims (dead code existence, registry/tool names, interface-versus-docs consistency), verify them yourself with grep, then report to the user.
4. **Review findings must be posted as a PR comment (user convention 2026-10-29, mandatory).** The **parent** posts the reviewer's verdict with `gh pr comment <N> --body-file <file>` as soon as the reviewer returns, for **every** round: the first review and every re-review. A round that ends with only a chat summary is an incomplete round. The comment contains the reviewed HEAD SHA, the overall verdict (APPROVE / REQUEST CHANGES), the P0/P1/P2 list with `file:line` evidence for each item, and the verification commands run with their results. Use `gh pr comment`, not `gh pr review --approve` — the agent created the PR and GitHub forbids approving your own PR (`Can not approve your own pull request`). Write the comment in English (public repository), with no absolute paths, home directories, `/tmp`, hostnames, or omp session ids. **Ordering is hard: post the PR comment before telling the user the PR is ready.** Without a review comment on the PR it is never reported as ready.
5. **Report to the user first**: the P0/P1/P2 list (triage rules in the table below). Start fix rounds for review findings only after the user says to proceed, and continue them in the implementation session, not the review session — do not start fixing review findings unprompted. CI failures are the exception: those are diagnosed and fixed as soon as they appear (§7).
6. **Every fix must be re-reviewed (user convention 2026-10-29, mandatory loop).** After each fix push, go back to the reviewer session (`omp -r <review-session-id>` — the same independent reviewer, never a new one and never the implementation session) and review the latest HEAD. Loop until the verdict is acceptable (*Ready-to-Merge Criteria* below), one pass of §7 Step 4 per round. **Every round gets its own PR comment**: verdict, the HEAD SHA it applies to, the status of the previous round's P0/P1, and any new findings. A verbal "it's fixed" in chat does not count.
7. **Exit check**: §7 Step 1 decides when the loop ends. **Merging is autonomous once §5 holds** (⛔ §8): re-verify the four criteria on the current HEAD, merge with `--squash --delete-branch`, and report the result. Never enable auto-merge; never merge a PR that misses any criterion.

### Reviewer test scope (canonical)

The reviewer verifies with **targeted tests plus mutation** — never the full suite:

- **Targeted only.** Take `git diff --name-only <base>..<HEAD>`, map each changed source file to the test file(s) that cover it, and run just those. If a changed file has no covering test, state that in the report instead of widening the net to "run everything and see".
- **Mutation is mandatory.** For each behavioural claim in the diff, break it (delete the guard, revert the assertion, re-add the dead entry), confirm the targeted test goes red, then restore and prove the tree is byte-identical (`git status --porcelain` empty).
- **The full suite belongs to CI.** It runs on the pushed SHA; the parent reads the result with `gh pr checks` (§6). A reviewer running it spends 10+ minutes per round and still cannot certify the SHA it never pushed. Never hand a reviewer a task book that says "run the whole suite"; if a CI failure is suspected, read the failing job's log instead.
- Typecheck / lint / build stay in scope when the change touches types or build config — they are cheap and catch what unit tests do not.

### Handling review findings

| Severity | Handling |
|---|---|
| P0 (wrong behavior, broken data or contract, security) | Must fix. The parent writes the fix task book and dispatches it to the **same implementation session** (`omp -r <implementation session>`), never a new session |
| P1 (correctness gap, missing critical test, misleading output) | Fix by default, same path as P0 |
| P2 (robustness, maintainability, edge cases) | **Fix it if it is fixable.** If the fix is expensive and the impact small (touches a public interface, drags in cross-module refactoring, no automated way to verify it), it may be dropped — but the review comment or closing note must state the reason for dropping it and the impact. No vague hand-waving |
| Pure cosmetic (constant names, comment wording) | Not worth a round: record it in the closing note or a new issue; **do not smuggle it** into the current PR |
| "While you're here, add a feature" | Open a new issue; adding it here violates "no unrelated changes" |

**Every fix round runs the loop in §7 Step 4** — dispatch to the same implementation session, verify locally, push, re-review in the same reviewer session, post a new comment, then re-check readiness. The steps are written once, there.

**Do not rebase during review.** A rebase changes the HEAD SHA and instantly invalidates the previous comment (the readiness check requires SHA equality), which wastes a whole review round. Syncing with `develop` via `git merge origin/develop` has the same effect — it creates a new commit — so sync early if the branch is known to be behind, and treat any post-review sync as making the review stale.

### Ready-to-Merge Criteria (canonical)

This block is the single definition of "the review is done" and "the PR is ready to merge". The overview table, §7, §8, and §9 point here instead of restating it — change a criterion here and nowhere else.

**Acceptable review verdict** — the fix loop stops only when the latest review comment is APPROVE, or APPROVE WITH COMMENTS with zero open P0/P1.

**Ready to merge** — all four must hold:

| # | Condition | Verified by |
|---|---|---|
| 1 | The HEAD SHA in the latest review comment equals the current PR HEAD | `gh pr view <N> --json headRefOid` against the SHA line in the comment; if HEAD moved, the PR counts as unreviewed |
| 2 | All required checks are green on that SHA — either as Actions check runs, or (only under the §6 billing-blocked substitution, and only when the rule is not app-bound) as commit statuses posted from a real local run of the same jobs | required-check list in §0; `gh pr view <N> --json statusCheckRollup` |
| 3 | `mergeStateStatus` is `CLEAN` | command in §8; for `BLOCKED` / `DIRTY`, check the §6 pitfalls first |
| 4 | Zero open P0/P1 in that comment, and any remaining P2 is handled per the P2 row of the triage table, with its reason and impact written into the comment or the closing note | read the comment's findings list |

Any single open P0/P1, fixable-but-unfixed P2, red check, or stale comment SHA means the PR is not ready. Check this at the top of every fix round (§7 Step 1) and again right before merging (§8).

**Authorization is standing** (user convention 2026-11-13): the four criteria are the entire gate. When they hold on the current HEAD the parent merges without asking for a separate "you may merge"; when any of them fails it does not merge, no matter who asked.

See the "Code Review" section of the `omp` skill for the review-session mechanics.

## 6. Monitoring CI Status

### Check CI Status

**With gh:**

```bash
# One-shot check
gh pr checks

# Watch until all checks finish (polls every 10s)
gh pr checks --watch
```

**Pitfall — "no checks reported" / zero runs is NOT a green CI** (verified 2026-09): a fresh PR can sit with `gh pr checks` returning `no checks reported`, `gh run list --branch <b>` empty, and `mergeStateStatus: BLOCKED` while every check a moment later would pass. The workflow config may be correct (`branches: [main, develop]`, base matches) and the push simply never scheduled a run. Do NOT try `gh pr merge` — the base branch policy refuses with "the base branch policy prohibits the merge" and does not tell you CI never ran. Fix: **close + reopen the PR** (`gh pr close <n>` then `gh pr reopen <n>`) — that re-emits the `pull_request` event and schedules the workflow; then poll `gh pr checks`. Diagnose before acting: confirm `gh pr view <n> --json headRefOid` matches `git rev-parse origin/<head-branch>` (a mismatched head means the PR points at a stale commit, reopen will not help), and confirm `gh run list --branch <head>` really is empty (not just filtered).

**Pitfall — all checks green but the merge is still refused: `develop`'s strict policy** (verified 2026-11): `develop` enables `strict_required_status_checks_policy`, so a PR that does not contain the latest `develop` stays `mergeStateStatus: BLOCKED` even with all five checks green. The fix is to merge `develop` into the branch and push (**do not rebase**, see §5):

```bash
git fetch origin && git merge origin/develop
```

**Pitfall — infrastructure failures are not code failures** (verified 2026-11): `Install uv` returning `Unexpected HTTP response: 504`, a cache step with `Failed to restore: Cache service responded with 400`, or a runner that never starts have nothing to do with the repository code. The remedy is a re-run, not a code change:

```bash
gh run rerun <RUN_ID> --failed
```

**Pitfall — account billing blocks every job (`steps=0`): substitute with commit statuses, but only when the rule allows it** (verified 2026-11-24). Symptom: every job ends in 2–3 s with `steps=0` and no log, and the job annotation reads `The job was not started because recent account payments have failed or your spending limit needs to be increased.` Retry **once** (`gh run rerun <ID> --failed`, then check `attempt`); a second and third 0-step failure is account-level — stop retrying, never edit workflow permissions or delete checks to get past it.

Before promising this route, read the rule's binding:

```bash
gh api repos/$OWNER/$REPO/rules/branches/<base> \
  --jq '.[]|select(.type=="required_status_checks").parameters.required_status_checks[]|{context,integration_id}'
```

- **Any non-null `integration_id`** (e.g. `15368`, GitHub Actions): commit statuses cannot satisfy it — a user-posted status carries `"app": null` (§0). Do not post them and claim green; say plainly that green checks are unobtainable until billing is fixed, and either wait or get explicit user authorisation for a temporary suspension of the check rule (record basis, authoriser, time in the PR).
- **All `integration_id` null** (legacy protection, or a ruleset written without app binding): the substitution is legitimate, because the required-check rule is a *name* rule. Run the same jobs the workflow runs, locally, on the exact HEAD (clean tree, same runtime pins, same commands), then:

```bash
SHA=$(git rev-parse HEAD)
URL=<PR comment URL that carries the raw test output>
for ctx in "backend (pytest)" "frontend (typecheck + vitest)" "miniprogram (typecheck + vitest + build)"; do
  gh api -X POST "repos/$OWNER/$REPO/statuses/$SHA" \
    -f state=success -f context="$ctx" \
    -f description="local replication; Actions billing-blocked (steps=0); N passed" \
    -f target_url="$URL"
 done
```

Rules for using it:

- Post the evidence comment (`gh pr comment`, raw pass counts, runtime versions, timestamps, log path) **before** the statuses, and point `target_url` at it. A status with no evidence behind it is a fabricated check.
- Only for the SHA actually tested; if HEAD moves, the local run is stale and the statuses must be re-posted for the new SHA after re-running.
- Only for infrastructure/account blocks where no job ever started. A red check that actually ran is a code failure — fix the code (§7), never overwrite it with a status.
- Report the substitution in the merge note: which contexts were satisfied by commit statuses, why, and where the log lives. The failing check runs stay visible on the PR next to the passing statuses — explain that both are the same jobs.
- `mergeStateStatus` may remain `UNSTABLE` after the statuses land (a non-required red check is still attached to the SHA). That is fine only when every *required* context resolves to success; `BLOCKED` means the required check is still unsatisfied — check `integration_id` again before touching the rule.

**On the Hermes side**: `gh pr checks --watch` typically runs 5–10 minutes. Start it as a background job (`background=true, notify=true`) and poll it; never block in the foreground, and never pipe it through `| tail` — the pipe swallows the exit code and makes failures look like successes.

**With git + curl:**

```bash
# Get the latest commit SHA on the current branch
SHA=$(git rev-parse HEAD)

# Query the combined status
curl -s \
  -H "Authorization: token ***" \
  https://api.github.com/repos/$OWNER/$REPO/commits/$SHA/status \
  | python3 -c "
import sys, json
data = json.load(sys.stdin)
print(f\"Overall: {data['state']}\")
for s in data.get('statuses', []):
    print(f\"  {s['context']}: {s['state']} - {s.get('description', '')}\")"

# Also check GitHub Actions check runs (separate endpoint)
curl -s \
  -H "Authorization: token ***" \
  https://api.github.com/repos/$OWNER/$REPO/commits/$SHA/check-runs \
  | python3 -c "
import sys, json
data = json.load(sys.stdin)
for cr in data.get('check_runs', []):
    print(f\"  {cr['name']}: {cr['status']} / {cr['conclusion'] or 'pending'}\")"
```

### Poll Until Complete (git + curl)

> The polling loop below is only for environments without `gh`. On the Hermes side, run `gh pr checks <N> --watch` as a background job instead of sleeping on a fixed interval.

```bash
# Simple polling loop — check every 30 seconds, up to 10 minutes
SHA=$(git rev-parse HEAD)
for i in $(seq 1 20); do
  STATUS=$(curl -s \
    -H "Authorization: token ***" \
    https://api.github.com/repos/$OWNER/$REPO/commits/$SHA/status \
    | python3 -c "import sys,json; print(json.load(sys.stdin)['state'])")
  echo "Check $i: $STATUS"
  if [ "$STATUS" = "success" ] || [ "$STATUS" = "failure" ] || [ "$STATUS" = "error" ]; then
    break
  fi
  sleep 30
done
```

## 7. Fix Rounds — one loop for CI failures and review findings

There is no separate "fix CI" procedure. CI failures and review findings are handled by the same loop, the mandatory loop from §5, and this section is where it runs. Run it every time stage 5 or 6 produces a result and after every push: Step 1 decides whether there is anything left to do.

**Every round has four steps, in this order**: fix → commit → push → re-review the pushed HEAD → post that round's comment on the PR (§5.4). Skipping the push or the comment leaves the round half-done, even when the code is correct.

### Step 1: Check the exit condition first

Before touching anything, evaluate the ready-to-merge criteria (§5, canonical). If all four hold, **merge the PR** (§8) and report the merge — reviewed HEAD SHA, check results, verdict, merge commit. Do not ask for permission first.

```bash
gh pr view <N> --json headRefOid,mergeStateStatus,statusCheckRollup \
  --jq '{head:.headRefOid, state:.mergeStateStatus, checks:[.statusCheckRollup[]|{name,conclusion}]}'
```

If they do not hold, name the blockers — red check, stale review SHA, `BLOCKED` merge state, open P0/P1 — and fix only those.

### Step 2: Classify each blocker

| Blocker | Action |
|---|---|
| Infrastructure failure (`Install uv` 504, cache restore 400, runner never started) | Re-run only: `gh run rerun <RUN_ID> --failed` (§6) |
| Code failure (tests, lint, or build actually ran and failed) | Diagnose (Step 3), then dispatch (Step 4) |
| `mergeStateStatus: BLOCKED` with every check green | Branch is behind the base: `git fetch origin && git merge origin/develop` — never rebase (§5); the new commit makes the review stale, so re-review |
| Review finding P0 or P1 | Task book → dispatch (Step 4); re-review is mandatory |
| Review finding P2 | Per the P2 row of the triage table (§5) |
| Review comment points at an older SHA | Nothing to fix — re-review the current HEAD (§5) |

### Step 3: Diagnose a CI failure

**With gh:**

```bash
# List recent workflow runs on this branch
gh run list --branch $(git branch --show-current) --limit 5

# View failed logs
gh run view <RUN_ID> --log-failed
```

**With git + curl:**

```bash
BRANCH=$(git branch --show-current)

# List workflow runs on this branch
curl -s \
  -H "Authorization: token ***" \
  "https://api.github.com/repos/$OWNER/$REPO/actions/runs?branch=$BRANCH&per_page=5" \
  | python3 -c "
import sys, json
runs = json.load(sys.stdin)['workflow_runs']
for r in runs:
    print(f\"Run {r['id']}: {r['name']} - {r['conclusion'] or r['status']}\")"

# Get failed job logs (download as zip, extract, read)
RUN_ID=<run_id>
curl -s -L \
  -H "Authorization: token ***" \
  https://api.github.com/repos/$OWNER/$REPO/actions/runs/$RUN_ID/logs \
  -o /tmp/ci-logs.zip
cd /tmp && unzip -o ci-logs.zip -d ci-logs && cat ci-logs/*.txt
```

### Step 4: Dispatch, verify, push, re-review

Once the cause is known, **do not fix it yourself**. Put the key log lines or findings (each with `file:line`), the reproduction and verification commands, and the acceptance criteria into a task book, then run this sequence. It is identical for both blocker types — only the task book differs.

1. Dispatch to this issue's implementation session (`omp -r <absolute jsonl path> @taskbook.md`); never a new session.
2. Wait for omp's commit. Do not trust its self-report.
3. Re-verify locally: targeted tests, lint, and mutate the key assertion (revert it and the test must fail). The full suite is CI's job on the pushed SHA (§5 *Reviewer test scope*) — do not run it here.
4. Read the diff and confirm it stayed inside the task book's scope.
5. Push, then re-review the new HEAD in the same reviewer session (`omp -r <review session>`).
6. Post the new PR comment: new HEAD SHA, status of the previous round's P0/P1, new findings.
7. Return to Step 1.

If the same blocker survives three consecutive rounds without progress, stop and ask the user.

## 8. Merging

> ⛔ **Merging is autonomous once §5 holds** (user convention 2026-11-13, supersedes the earlier "merge only on explicit instruction" rule): re-verify all four criteria on the current HEAD, then merge — no separate approval step. If any criterion fails (stale review SHA, red check, `BLOCKED`/`DIRTY`, open P0/P1, unfixed fixable P2), do **not** merge; go back to §7 and say what blocked it. Never enable auto-merge.

Re-check readiness against the current HEAD before merging — criteria in §5 (*Ready-to-Merge Criteria*), not restated here. If HEAD moved or a check went red since the ready report, the report is stale: go back to §7. State to pull:

```bash
gh pr view <N> --json headRefOid,mergeStateStatus,statusCheckRollup \
  --jq '{head:.headRefOid, state:.mergeStateStatus, checks:[.statusCheckRollup[]|{name,conclusion}]}'
```

**Pick the merge method by base:**

```bash
# Feature PR → develop: squash and delete the source branch
gh pr merge <N> --squash --delete-branch

# develop → main (release sync): merge commit only, never --delete-branch
gh pr merge <N> --merge
```

The curl fallback follows the same rule: `merge_method` is `squash` (→ develop) or `merge` (→ main). `squash` against `main` is rejected; **never** run `git push origin --delete` for a `develop` source branch.

**Do not use `--auto`**: it errors out when auto-merge is not enabled on the repository, and it bypasses readiness condition 1 (comment SHA == HEAD).

### After the merge

With `base=develop`, GitHub does **not** close the issue automatically (auto-close only fires when merging into the default branch):

```bash
gh issue comment <issue> --body-file close_note.md   # what changed, how it was verified, known leftovers
gh issue close <issue> --reason completed
```

`gh issue close --comment-file` does not work; split it into `comment` and `close` as above (verified 2026-11).

Then clean up locally:

```bash
git checkout develop && git pull --ff-only origin develop
git worktree remove ../<repo>-<issue> --force && git worktree prune
git branch -d <branch>   # the remote branch was already removed by --delete-branch
```

## 9. Complete Workflow Example

```bash
# 1. Start from develop (one worktree per parallel issue, see §1)
git fetch origin && git checkout develop && git pull --ff-only origin develop
git checkout -b fix/login-redirect-bug

# 2. Implementation goes to omp (one session per issue); do not write code yourself
omp -p @taskbook.md --cwd .

# 3. Inspect the diff, then commit
git add src/auth/login.py tests/test_login.py
git commit -m "fix: correct redirect URL after login

Preserves the ?next= parameter instead of always redirecting to /dashboard."

# 4. Push and open the PR (base=develop, English body, Fixes #N. on its own line)
git push -u origin HEAD
gh pr create --base develop --title "fix: ..." --body-file body.md

# 5. Independent review session (§5); post the verdict as a PR comment
# 6. CI: watch it in the background, do not block the foreground (§6)
# 7. Fix round, starting with the exit check (§7): if the ready-to-merge criteria hold, report ready and stop;
#    otherwise task book → same implementation session → re-verify → push → same reviewer re-reviews → new comment
# 8. After the user explicitly says to merge (a ready report is not authorization): re-check HEAD unchanged,
#    then feature PR uses --squash --delete-branch; develop→main uses --merge
# 9. Close the issue manually and remove the worktree (§8)
```

## Useful PR Commands Reference

| Action | gh | git + curl |
|--------|-----|-----------|
| Branch rules | `gh api repos/$OWNER/$REPO/rules/branches/<branch>` | same call via `/rules/branches/<branch>` |
| Merge state | `gh pr view N --json mergeStateStatus,headRefOid` | `curl .../pulls/N` |
| List my PRs | `gh pr list --author @me` | `curl -s -H "Authorization: token ***" "https://api.github.com/repos/$OWNER/$REPO/pulls?state=open"` |
| View PR diff | `gh pr diff` | `git diff main...HEAD` (local) or `curl -H "Accept: application/vnd.github.diff" ...` |
| Add comment | `gh pr comment N --body "..."` | `curl -X POST .../issues/N/comments -d '{"body":"..."}'` |
| Request review | `gh pr edit N --add-reviewer user` | `curl -X POST .../pulls/N/requested_reviewers -d '{"reviewers":["user"]}'` |
| Close PR | `gh pr close N` | `curl -X PATCH .../pulls/N -d '{"state":"closed"}'` |
| Check out someone's PR | `gh pr checkout N` | `git fetch origin pull/N/head:pr-N && git checkout pr-N` |