# Mutation coverage when a field or key is removed

Reviewing a delivery that deletes a field, column, or join key is different from reviewing one that adds code: the risk is not a broken call site (grep finds those) but a silent loss of the invariant the field was carrying. Only a mutation you run yourself proves the tests still bite.

## Rules

1. **Mutation must hit the write path, not only the read path.** Deleting a dedupe/lookup column usually leaves a `local_code`-style replacement; the regression you must simulate is "the insert writes the wrong value", not "the lookup misses". Change the value the script *writes* (e.g. `p["local_code"]` -> `p["id"]`) and re-run the dedupe/idempotency tests. If they stay green, the fixture is degenerate.
2. **Degenerate fixtures are the standard trap.** Test fixtures built as `_entry(id="x1")` default every other key to the id, so `local_code == id`; writing either one produces identical rows and no test can distinguish them. Require at least one case where the manifest's `id` and `local_code` deliberately differ, plus an assertion that reads the row back from the DB and compares `local_code` to the manifest value — not just a skipped/added count.
3. **Assert on stored state, not on counters.** "2 skipped, 1 added" survives a wrong column value; `SELECT local_code FROM exhibit WHERE ...` does not. For any field whose removal moves meaning onto a neighbour, the guard test must read the neighbour's persisted value.
4. **Sweep the whole data tree for residue, not just the artifacts you were told about.** After removing a field from N records, run an inverted grep across every non-code directory that ships with the data (ledger/known-issues/notes/manifest/schema docs). One prose line in a known-issues file still breaks a "dataset is clean" acceptance criterion, and reviewers who only grepped the JSON miss it.
5. **Test the migration in both directions on a real DB.** For a destructive change, execute the up script, re-run it (idempotency), and execute the down script against a scratch database; "I wrote a down script" is not evidence. Historical migrations that re-add the dropped column must be guarded by an existence check (`DO $$ ... IF EXISTS`), otherwise a full replay from zero resurrects it.
6. **Mutate the model, not only the data.** Adding the attribute back to the ORM model must turn a schema-parity test red; if the only guard is a grep over fixtures, an accidental re-introduction in code passes silently.

7. **Removing the field is not the same as removing the information.** A column can be junk while a *value* written into prose (a candidate catalogue number, an old handle, a legacy code) is the only surviving pointer to a record. Deleting the mention together with the field destroys the evidence and looks like a clean sweep. Split the two: drop the key everywhere, but keep the value where it carries meaning (labelled as "candidate number", "former code"), and when a fix replaces the value with "see the URL", open that URL — provenance links often land on a derivative record (a rubbing, an album page, a different shelf number), and the surviving link silently points at the wrong object.
8. **A dropped UNIQUE constraint removes a dedupe guard that lived in the database.** After `DROP COLUMN ci_code` / `DROP CONSTRAINT uq_*`, duplicates that the constraint used to reject are now the application's job. Prove it structurally, not by naming the new key: on a scratch DB apply migrations to head, then attempt an insert that violates the new natural key (`(museum_id, local_code)` style) and require the rejection to still happen; re-run the whole migration chain afterwards to confirm a replay cannot resurrect the constraint-free window.

## Order of verification

Grep residue -> diff shape (every record changed by exactly the removed lines, nothing else touched) -> full test suite -> your own mutations -> only then open the PR. Report the mutation command and its red/green output; a mutation that stayed green is a finding to send back, not a note to keep.

## After merging

- Delete the worktree by the path `git worktree list` prints, not by the path you hand-built: when the workspace is reached through a symlinked home, `git worktree remove /home/<u>/code/<wt>` fails with `not a working tree` while the worktree is still registered under its real path — `git worktree prune` afterwards clears the stale entry.
- `git pull --ff-only` refusing to overwrite an untracked file that the merged commit now tracks is normal; `cp` it to `/tmp` first, delete, then pull. Never `-f`/`reset --hard` over a file you did not author.

