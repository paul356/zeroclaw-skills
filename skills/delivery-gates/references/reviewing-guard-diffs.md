# Reviewing a guard/diff whose value is a test, not a feature

Reviewer prompt skeleton for guard deliveries (regression tests, snapshot locks, doc-accuracy
rounds). Use the same fixed reviewer session per PR; reviewers are read-only.

## Ask for these, in this order

1. **What can I delete or empty without going red?** The reviewer's job is to find an escape, not to
   confirm the diff reads well. Enumerate: delete a field, empty a field, rename a key, swap a path.
2. **Is the assertion loop bounded by the data or by a declared list?** Data-bounded loops shrink with
   the data — that is the escape.
3. **Are snapshots independent?** Two derived snapshots collapse into one.
4. **Does the docstring tell the truth?** Claims like "does not touch the database" must be checked
   against the fixture/import path, not the intent. A false docstring is a P2, not a nit.
5. **Do docs match the code line by line?** Path prefixes, line ranges, required flags, exit codes and
   "only true for one record" generalizations are the usual four offenders.
6. **Is the tail case handled?** Guards that only look at non-final items leave the last item
   unterminated/unasserted.

## Round discipline

- After a REQUEST_CHANGES, the next reviewer pass verifies (a) the reported escape is now red and
  (b) no new escape was introduced by the new assertions.
- Doc-only rounds: explicitly check that test logic did not change, then check each wording claim
  against source JSON / source code.
- Approve with 0 open P0/P1/P2; P3 typos do not block. When merging, re-verify at the current HEAD:
  reviewer saw that exact SHA, required checks are green *on that SHA*, state is clean.
