---
name: stacked-pr-maintenance
description: "Use when a stacked PR's base was squash-merged."
version: 1.0.0
author: Hermes Agent
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [GitHub, Pull-Requests, Git, Rebase, Stacked-PRs]
    related_skills: [github-pr-workflow, github-code-review, omp]
---

# Stacked PR Maintenance

Keeping chains like `main ← feat/A ← feat/B ← feat/C` alive when a parent lands. The lifecycle rules (review gate, CI polling, omp delegation) live in `github-pr-workflow`; this skill covers the part that breaks after a **squash** merge.

## When this applies

- A PR's `baseRefName` still points at a feature branch that is already merged.
- You are working on a branch whose parent PR was merged with `--squash` (the common case — squash rewrites the parent into one new commit).

Symptom of leaving it alone: merging the child lands its commits on the stale feature branch, so `main` never receives them; deleting that branch closes or orphans every child.

## Procedure

Run per PR, oldest first. Work in a clean tree (`git status --short` shows only untracked files you did not create) and never commit unrelated untracked task files.

```bash
git fetch origin

# 1) Prove the squash was content-preserving
git diff --stat <old-base-tip> origin/main      # empty => replay is conflict-free

# 2) Safety net before rewriting history
git branch backup/<branch>-pre-rebase origin/<branch>

# 3) Replay only this PR's own commits onto main
git checkout <branch>
git rebase --onto origin/main <old-base-tip> <branch>

# 4) Prove zero content drift — per COMMIT, never per tree
git diff --stat <old-base-tip>...backup/<branch>-pre-rebase   # PR delta BEFORE (repo, +adds/−dels)
git diff --stat origin/main...HEAD                            # PR delta AFTER — must match BEFORE exactly
for c in <this PR's commits, old and new>; do git show $c | git patch-id --stable; done
# patch-id of old commit 1..N must equal the new commit 1..N

# 5) Push, pinned to the SHA you intend to replace
git push --force-with-lease=<branch>:<old-head-sha>

# 6) Point the PR at main
gh pr edit <N> --base main
```

Why `--onto` and not `git rebase main`: the squash commit is not in the child's history, so a plain rebase also tries to replay the parent's commits and the diff balloons to the size of both PRs.

### Retarget before the parent ref disappears

Step 6 is not step 6 for ordering reasons — run it **as soon as the parent PR shows `MERGED`**, while the parent branch still resolves. A PR's identity is bound to its `baseRefName`: once that ref is deleted, GitHub rejects the base change *and* rejects `gh pr close` + `gh pr reopen` with the requested base, so the child is stranded on a base that no longer exists (its checks stop being generated, `mergeable_state` stays `UNKNOWN`).

If the parent ref is already gone:

```bash
git push origin <same-head>            # or push the rebased head to a fresh branch name
gh pr create --base main --head <same-head> --title "... (#<old>)" --body-file <brief>
gh pr comment <old> --body "Superseded by #<new>: base branch deleted by the squash merge, reopen/base-edit not permitted."
gh pr close <old>
```

Publish the **same head SHA** so the review already posted on it still applies, and say that in the new PR body. Do not try to recreate the deleted branch pointer to make reopen work — GitHub still refuses, and you have now created a ref that shadows nothing.

If step 1 is **not** empty, the squash changed content: stop, replay per commit (`git cherry-pick <old-base-tip>..origin/<branch>`), and resolve conflicts so both sides' semantics survive. Never resolve by "last writer wins" or by dropping one side; if intent is unclear, stop and ask.

## Verification gates (all four, before reporting ready)

1. Per-commit `patch-id` equality old→new, plus `git diff --stat <old-base-tip>...backup` == `git diff --stat origin/main...HEAD` (same file count, same `+adds/−dels`). **Do not use `git diff backup/<branch> HEAD` as the drift gate** — it is non-empty by design whenever `main` gained other merges after the branch was cut, because `HEAD` now contains those merges and `backup` does not. A non-empty tree diff there is not evidence the rebase changed your code; read it by file list and confirm every hunk belongs to another PR.
2. `git diff --stat origin/main...HEAD` equals the pre-rebase `diff --stat` of that PR (same file count, same `+adds/−dels`).
3. `git diff --name-only origin/main...HEAD` contains none of the parent PR's signature files — proof the squash content is not duplicated.
4. Tests re-run on the rebased head, not carried over from the old head: backend suite, frontend suite + typecheck. Quote the real summary lines.

## Pitfalls

- **A backup-vs-HEAD tree diff is not drift.** The pre-rebase backup sits on the stale base, so every commit `main` gained since (other PRs' squashes, docs, hotfixes) shows up as a difference. Prove neutrality with per-commit patch-ids; the tree diff only tells you which files `main` moved.
- **Every squash merge moves `main`, so rebase children one at a time and re-read `gh pr view <N> --json mergeable,mergeStateStatus` after each retarget** — rebasing several children in parallel against a moving `main` buys a second conflict round for no gain.

- **Expect `CONFLICTING/DIRTY` between the base edit and the push.** That is the pre-rebase state, not a failure; it clears once the rebased head is pushed.
- **A force-push can leave the PR with zero CI runs.** `gh pr checks` reporting "no checks reported" is not green. Close and reopen the PR to emit a fresh `pull_request` event; the head SHA is unchanged, so the previous review stays valid.
- **Reviews do not follow a force-push.** A posted APPROVE naming an older SHA covers only that SHA. State the coverage gap explicitly instead of reporting "approved" — the merge gate is "latest review comment SHA == current head SHA".
- **Quote SHAs from `git rev-parse HEAD` / `gh pr view <N> --json headRefOid`, never retyped from a summary or abbreviated by hand.** A truncated or mistyped SHA in a review taskbook makes the reviewer resolve the wrong object or burn a round proving it is wrong; put the full 40 chars in the brief and let the reviewer re-derive it.
- **A guard test that still passes with the guard reverted pins nothing.** Prove discriminating power in a scratch copy outside the repo: copy the module to a writable path with real disk space (e.g. `$HOME/.cache/mut`), replace the sanitizer/validator with an identity function, run the new test, confirm it turns red, delete the copy. Keeping the mutation outside the repo leaves `git status` clean and lets the same test file be exercised both ways.
- **Do not delete the parent branch** until every stacked child has been retargeted and pushed. Deleting it is irreversible for the children: it freezes their base at a ref that no longer exists, and neither `gh pr edit --base` nor close/reopen can rescue them afterwards (only a new PR from the same head can).
- **Never write "tests not applicable" / "directory does not exist" into a PR body from a root-level `ls`.** Confirm with `git ls-files | grep -i <dir>` first — a monorepo may nest the frontend under something like `backend/web`, so the claim under-reports tests and contradicts the CI that actually ran. If it already shipped, correct the body with `gh pr edit <N> --body-file <file>`.
- **A stacked child's delta may itself include the parent's tree**, so verify with file lists, not by eyeballing the diff size.
- **Delegate the mechanics to omp** when that is the standing rule, but verify its claims yourself: re-run the empty-diff check and the test suites in the parent process. Self-reported "rebased, no drift" is not evidence.
- **The reviewer's verdict lives in its session log, not in your terminal buffer.** `omp` stdout is tail-truncated, so pull the final assistant message from `~/.omp/agent/sessions/<repo-slug>/*.jsonl` (grep the files for the report heading, then take that record's text) and post that text as the PR comment. Paraphrasing from the tail loses the assertions the verdict rests on.

## Starting a child task on a parent that has not landed

When queued work needs a table, migration, or endpoint that exists only on an open PR branch, base the new branch on that PR, not on `origin/main`:

```bash
git worktree add -b feat/<child> ~/code/<wt> feat/<parent-branch>
```

Basing on main makes a delegated coding agent conclude the capability is missing and build a second implementation (duplicate schema, two sources of truth) that only surfaces at review. State the base in the first paragraph of the task brief and record the merge order; when the parent lands, rebase the child as above.

**Stack for shared registry files too, not only missing APIs.** Two concurrent tasks that both append to the same registry — a mini-program `app.json` page list, a router table, a migration sequence, an i18n key file — conflict on the same lines every time, and the conflict is mechanical but strands both PRs. Base the child on the parent branch and announce the merge order even when the child needs nothing from the parent.

Parallelism follows the dependency graph, not the calendar: content/data → review fixes → the frontend that calls the new endpoint is one chain (serial); docs or an independent backend pipeline is another chain (parallel). Dispatching a downstream task early does not make the agent wait — it guesses.

Reuse an existing worktree's virtualenv (`ln -sfn <old>/backend/.venv <new>/backend/.venv`, fall back to a fresh venv if the interpreter complains) rather than reinstalling torch-class dependencies, which takes longer than the task itself.

## Closing the review gap the rebase exposes

A content-neutral rebase does **not** make the PR mergeable by itself. The base edit can leave the head with no APPROVE that covers it, and dashboards/watchdogs that report "already approved" are reporting the last verdict, not the current one. Before saying a retargeted PR is ready:

1. Read the SHA named in the most recent approval and compare it with `gh pr view <N> --json headRefOid`. Different SHA = the head is unreviewed, whatever the summary claims.
2. Fix only the blocking item (P0/P1), in the session that already owns that PR's implementation — one-line fix plus one regression test is the expected size; do not fold in P2 cleanups while you are there.
3. Test the changed layer, then the full suite of that layer; state plainly which suites you skipped because nothing touched them (CI still gates them).
4. Push as a normal commit — a new head does not need `--force-with-lease`.
5. Re-review the **new** head in a clean, read-only session: resume that PR's reviewer session if one exists, otherwise start a fresh one and say why in the report.
6. Post the verdict as a PR comment naming the full 40-char HEAD SHA. A verdict without a SHA cannot be matched to a revision later. **Docs-only PRs need the same gate**: "too small to review" is how unreviewed counts and vendor-facing claims (pricing, boundary statements, capability promises) reach `main`. A docs review re-derives every number from the artifacts and checks each external rule citation against the source, never against the document's own earlier phrasing. **Re-derivation covers denials too**: a doc claiming "no runtime model calls / no live Q&A / manual playback only" gets `git grep`-ed against the code paths that would contradict it, and every "the product is Y" sentence gets `git ls-tree -r <head>` to confirm Y exists on that commit — a boundary document that under-reports a capability is the one defect that survives into a store submission, and quoting the same doc's other section is not evidence. **Round count is not review count**: several author self-report rounds (R2/R3/R4 with green CI) leave a PR with zero independent verdicts; if no read-only review ever named a head SHA, dispatch one before merging rather than treating the author's changelogs as approval.
7. Confirm CI actually ran for that SHA (`gh run list --branch <b> --json headSha`), then re-read `gh pr view <N> --json mergeable,mergeStateStatus` before reporting ready.

### Triaging a leftover P2 list

Clearing P2s is a judgement call, not a queue. **Silent data loss or wrong output** → fix now; it is a bug wearing a P2 label. **A hard-failure or rollback path with no test** → fix now; that is the path production actually hits, and the test is cheap. **Assertion strength, README wording, dry-run cosmetics** → batch into a later docs pass. **A product-semantics question** ("does this ordering matter?") → leave it open as its own card with the reason stated, do not silently answer it in code. Keep the round to one commit, re-run the touched module plus the full suite. If the P2 fix narrows or widens a predicate, it still needs the mutation check and a delta review of the new head — "it was only a P2" is not a reason to skip the gate.

### A content-neutral head move → delta review, not a second full review

A rebase that replays the same tree gives a new SHA with no new code. Re-reviewing it from scratch burns a round; not reviewing it breaks the gate. Prove equivalence and post the proof as the verdict, naming both SHAs:

```bash
git diff --stat <old-head> <new-head>                    # empty => identical tree
git show <old-head> | git patch-id --stable              # same patch-id as below
git show <new-head> | git patch-id --stable
git range-diff <old-head>...<new-head>                   # 1=1 => same single commit, no interleaving
git merge-base --is-ancestor origin/main <new-head>      # rebased head already contains main
```

Then answer the question a diff cannot: merge `origin/main` into a scratch worktree of the new head and run the touched test modules. Tree-equivalence with the old base says nothing about this PR's first meeting with a main that has moved since.

```bash
git worktree add "$HOME/.cache/wt<pr>" origin/<branch>   # $HOME, not /tmp — a tmpfs /tmp can be too small and fail
cp backend/.env "$HOME/.cache/wt<pr>/backend/.env"       # gitignored env files do not follow the worktree
cd "$HOME/.cache/wt<pr>" && git merge origin/main        # a conflict here is semantic, not textual
git -C "$HOME/.cache/wt<pr>/backend" ... pytest <touched modules> -q
git worktree remove --force "$HOME/.cache/wt<pr>" && git worktree prune
```

The comment you post must state which SHA the full review covered, which SHA the delta covers, and what the equivalence evidence was (empty diff / same patch-id / range-diff 1=1 / merge with main clean). An APPROVE that omits the SHA comparison reads as coverage of whatever head exists later.

## Landing the child once CI is green

Do the wait and the merge as **one background command**, never a polling loop with `sleep`:

```bash
set -o pipefail   # 没有它，`| tail` 让整条管道返回 tail 的 0，红的 watch 也会被当成成功
cd <repo> && gh pr checks <N> --watch --interval 30 2>&1 | tail -4 \
  && gh pr merge <N> --squash 2>&1 | tail -2 \
  && git fetch origin main -q && git log --oneline -1 origin/main
```

`gh pr checks --watch` is a **display**, not the gate: it replays the check state the PR already carries, so a rerun that has not reported yet still shows the old verdict — after `gh run rerun <id> --failed` it can exit `0` while the newest run is `fail`/`pending`, and the chain below then merges a red PR. The one-shot chain is only safe when no rerun is in flight and the watcher started after the current head; otherwise wait for the rerun (`gh run watch <id> --exit-status`) and then read every check line separately before merging:

```bash
gh pr checks <N>                    # every line pass/skipping, run id belonging to the current head
git fetch origin main -q && git log --oneline -1 origin/main   # after the merge: proof the squash landed
```

When you do chain it, `set -o pipefail` is what carries the watcher's status past `tail`; without it the `&&` chain sees tail's 0 and merges red. If you cannot set `pipefail`, drop the pipes instead: `gh pr checks <N> --watch >/tmp/checks.log 2>&1; rc=$?; [ $rc -eq 0 ] || exit $rc`. The trailing `git log` prints the new `origin/main` tip, which is the evidence the squash actually landed (the merge command's own output is not). Launch it with `background=true, notify=true` and report to the user in the meantime.

## Report shape

One table row per PR: base · new head SHA (and old) · `diff --stat` vs main · CI job states · local test counts. Then, separately and plainly, any review-coverage caveat (head moved since the last APPROVE) and the statement that no merge was performed.
