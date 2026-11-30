# Regression tests that actually have teeth

Use when accepting a delivery whose value is a *guard* — a regression test, a snapshot lock, a legacy
assertion — rather than a feature. CI green proves nothing here: the failure mode is a test that
passes both before and after the fix.

## 1. Every new guard gets mutation-checked, by you

Revert the fix (or apply the escaping mutation) in a scratch checkout and confirm the guard goes red.
A guard that stays green under its own mutation is decoration, not protection. Ask the implementer for
the mutation transcript; if it is missing, run the mutation yourself before accepting.

Mutation shapes worth trying, cheapest first:

| Mutation | Should catch |
| --- | --- |
| delete one field/entry from the source data | snapshot/id-list assertions |
| set a field to `""` | non-empty assertions (filters may swallow it) |
| strip a trailing punctuation mark | format/terminator assertions |
| rename a field to a synonym | key-identity / field-sequence snapshots |
| point the loader at another directory | path/origin assertions |

## 2. "Iterated over it" is not "protected it"

The recurring escape: iterate over what *still exists* instead of the declared set.
`for item in selected[:-1]` protects nothing about `selected[0]`; `for item in card["facts"]` protects
nothing about a deleted `facts` entry. Assert against an independently declared list — card ids, field
names, expected count — so that removal is a failure, not a shorter loop.

## 3. Snapshots must be independent, never derived

Two snapshots derived one from the other prove nothing: editing the source updates both, and the paper
argument "a deletion now requires two edits" is false. Keep each snapshot literal and hand-checked.
After changing either, recompute the full expected set yourself and diff it — do not trust "tests pass".

## 4. Assert the whole surface, not just what the test consumes

Fields shadowed by higher-priority ones (a detail field overriding a base field, an alternate name
never printed in the composed output) are still *rendered somewhere* — a runtime prompt, a fallback,
an export. Deleting them loses user-visible content while every "selected fields" assertion stays green.
Assert the full card/record surface: key set, order, and `assert data[key]` non-empty.

## 5. Lock the object the test claims to lock

A byte digest of all 117 prompt texts was documented as "the default content path was not swapped".
It actually locked content, so every legitimate content edit forced a constant bump (three times in one
PR) and reviewers stopped reading the diff. Rules:

- State in the docstring what a lock guards and what it deliberately does **not** guard.
- Prefer path/origin assertions (`dir == CONTENT_DIR / "fact-cards"`, every loaded file's parent is
  that dir) over content digests when the threat is a swapped dependency.
- Add a counter-test proving the assertion is not vacuous: monkeypatch the dir to `tmp_path` and show
  the loader follows it. Without that, a hard-coded constant is indistinguishable from a tautology.
- **A lexical path assertion passes a symlink swap.** Replacing `content/fact-cards` with a symlink to a
  different tree keeps `dir == CONTENT_DIR / "fact-cards"` true (it compares path strings, never inodes),
  so the "default root" lock silently follows the attacker. Assert `not dir.is_symlink()` plus
  `dir.resolve()` equality, and mutation-test it by pointing the real path at a symlink.
- **Deleting the old lock invalidates every doc line that cites it as current coverage.** A runbook
  sentence like "`test_x` pins all 117 prompts byte-for-byte, so content-only edits are guarded" is a live
  claim, not a history note: after the test is gone the doc keeps promising a guard that no longer exists.
  `git grep -n '<test name>' -- docs README*` and re-point or delete each hit; splitting historical
  round-logs (fine to leave) from present-tense coverage claims (must be rewritten) is the point of the
  pass. Left alone this is P2, not P3 — it is a false statement about the repo's current guarantees.

## 6. Exit codes carry meaning; documentation and code drift apart

Before accepting a fix in this area, check the documented contract against the code path by path:

- `0` success / idempotent skip
- `1` gate rejected the data (content problem — a rerun will not help)
- `2` usage or runtime error (bad param, unreachable DB — fixing the call or the environment will help)

Parameter validation must run *before* any DB connection so the exit code is assertable offline in CI.
If every failure funnels through one exception type, the distinction is lost: split a usage error class
from the gate error class and test both branches.

**One case per raise site, counted.** `grep -n 'raise UsageError' <script>` gives N; the contract test
needs N cases. A parameterized test that covers "representative" branches reads as a lock and is not one:
mutating any uncovered `raise` back to the gate-error class leaves the suite green, so the claim "the
0/1/2 contract is pinned" is false while all tests pass. Cheap enforcement: list the raises by line,
map each to a case id in a comment, and mutation-revert them one at a time — each revert must red at
least one case. Same accounting for the runtime-error class (see the state-race bullet below), which is
the single easiest one to leave untested because it needs a fabricated race.

More from the field:

- **Do not delete `argparse` constraints to obtain a returnable code.** `choices=`/`required=True`
  already make the process exit 2 — that is the contract, and `--help` lists the legal values because of
  it. Refactoring validation into your own function just so `main(argv)` can `return 2` silently drops the
  values from `--help` and changes the error text users see. Keep the argparse constraint and assert the
  contract at the process level (`subprocess.run(...).returncode == 2`, plus stderr); assert `main()`'s
  return value only for the branches argparse cannot express (cross-argument rules like "`--record-review`
  requires `--reviewer`").
- **A state race is a runtime error, not a gate failure.** Concurrent-update / "changed underneath you,
  retry" paths belong in the `2` class with connection errors: the operator's correct response is to
  rerun, which is exactly the behaviour code `1` tells them not to do. Sort every `raise` into the three
  classes explicitly; anything left unclassified defaults to `1` and gets mistaken for bad data.
- **Prove "fails before connecting" by making the connection explode.** Monkeypatch the connector to
  raise, call each usage-error branch, and assert the exception never surfaces — a test that merely
  checks the return code passes even if the code opened a connection first.
- **A doc that already states the right codes is evidence the code is wrong, not a doc to fix.** Grep the
  ops docs for the exit-code table before touching either side; align code to the documented contract and
  change the doc only where it is provably stale.

## 7. Review rounds are part of the gate

Each fix round must re-mutate the previous round's escape route, not just the original case. A reviewer
approving a delta that only adds assertions has not proven the assertions bite. Do not merge an
"approved" guard whose mutation transcript is older than its final commit.
