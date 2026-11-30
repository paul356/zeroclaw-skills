# Handoff checks: verifying a delegated delivery yourself

Applies when an implementer agent (omp/codex/claude-code) reports "done,
tests pass, PR opened" and the parent must decide whether that report is
true. The child's summary is a self-report; only re-execution counts.

## 1. Establish the branch state before you act on it

The implementer usually has ALREADY committed, pushed, and opened the PR
before its final message lands. Do not assume "I created the branch"
means the tree is at the base commit.

```bash
cd "$WORKTREE"
git log --oneline -3
git status --short
git fetch origin --quiet
git rev-parse HEAD; git rev-parse "origin/$BRANCH" 2>/dev/null
git log --oneline origin/main..HEAD
gh pr list --head "$BRANCH" --json number,url,headRefOid \
  -q '.[] | "\(.number) \(.headRefOid) \(.url)"'
```

Consequences of skipping this: `git push` prints "Everything up-to-date"
and looks like a no-op, and `gh pr create` fails on a duplicate head. Both
are symptoms of an already-delivered branch, not of a broken remote.

## 2. Re-run the suites on the delivered SHA, not on the description

Use the repo's own documented command and the dedicated test database.
Record the pass count and wall time; compare against the pre-existing
baseline count so a silently-skipped module is visible (`119 passed` vs a
baseline of `83` is plausible; `83 passed` after adding a feature is not).

Run the suites a second time from the parent session rather than reusing
the child's log. If a DSN comes out of a file, first check the file's
shape with `head -c 20 file`: a bare value (`postgresql+psycopg://...`) is
NOT a `KEY=VALUE` env file, so `set -a; . file; set +a` exports nothing
and the suite dies inside settings validation looking like a code error.
Export it by name and assert it landed before launching:

```bash
export CONSOLE_DATABASE_URL="$(cat /tmp/console_test_url)"
test -n "$CONSOLE_DATABASE_URL" || { echo "DSN empty"; exit 1; }
```

Then confirm it points at the test cluster (print the database name only,
never the DSN) and that the SQLAlchemy driver suffix is present — a driver
mismatch fails at `create_engine`, which reads like a code defect and
wastes a round trip.

## 3. Kill at least three of the claimed mutations yourself

A "mutation table" in the child's report is the weakest form of proof: it
is unverifiable narrative until someone else re-runs it. Pick the three
mutations guarding the highest-consequence rules (boundary conditions,
state transitions, security flags), then use `scripts/mutate_spotcheck.py`:

```bash
python3 scripts/mutate_spotcheck.py --repo "$WORKTREE" \
  --file path/to/module.py --old '<original line>' --new '<mutated line>' \
  --test 'tests/ -q -k name_of_gate' --python .venv/bin/python
```

Expect exit 0 (KILLED) for each. A SURVIVED result means the test passes
for a reason other than the rule you think it pins — usually an earlier
guard short-circuits before the mutated line. That is a coverage gap to
send back, not a flake. After the last mutation, confirm `git status` is
clean before pushing anything.

## 4. Re-check runtime claims against the live system

A delivery that ships a drill or runbook (deployment record, load test,
restore drill) is self-report too. The numbers in that doc are a claim;
re-run a sample against the machine before you merge, and check the
artifact the doc points at, not just its wording.

```bash
systemctl --user is-active <unit>                 # active, or the doc is wrong
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:<port>/healthz
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:<port>/<ui-path>
ls -l <backup-dir>                                # size + mode the doc quotes
grep -E 'WorkingDirectory|ExecStart|EnvironmentFile' <installed unit>
```

Two failure modes to look for specifically:

- **Installed unit paths vs the doc's paths.** An installer that resolves
  `$(pwd)` bakes whichever checkout invoked it, so a drill run from a
  throwaway worktree leaves a unit pointing there. The manual's copy-paste
  steps then describe a different install than the one that exists — send
  it back as a script/doc defect, not a doc typo.
- **Leftover state that the doc says was cleaned.** Enumerate instead of
  trusting "deleted": list the databases, temp dirs, or containers the
  drill created and confirm only the intended ones remain.

Report only what you executed, with the commands; the drill doc stays a
claim until you name the probes you re-ran.

## 5. Check scope, then the four merge gates

`git diff --stat origin/main...HEAD` and a name filter against the
permitted surface catch most scope creep in one line:

```bash
git diff --name-only origin/main...HEAD | grep -vE '^(allowed/path|other/path)'
```

An empty result is the only acceptable output. Then apply the merge gates
(exact review SHA, required checks green at that SHA, merge state clean,
no open P0/P1). A single red gate is not a judgement call.

## 6. Report in evidence form

State what YOU executed: command, count, duration, and which mutations you
killed. Name the implementation trade-offs you spotted but did not fix,
and say explicitly when an unresolved item is being handed to review
rather than silently accepted. Never present the child's transcript as if
it were your verification.

## 7. Write the reviewer brief from the diff, not from recall

The brief is an interface: names it gets wrong cost a whole review round.

- **Every test path in the brief must exist at that SHA.** Derive the list
  instead of remembering it:

```bash
git diff --name-only origin/main...HEAD
grep -rln '<new endpoint or symbol>' <tests dir>
```

The changed source file and the test file that covers it are often not
named alike, and a guessed name (an invented `test_<router>.py` next to a
router that is actually covered in `test_<other>.py`) sends the reviewer
to a dead path — it either silently narrows coverage or spends the round
reporting the mismatch.

- **Pin the object under test with `git rev-parse HEAD`** when writing the
  brief and re-check after `git fetch`; if the branch moved, kill and
  re-dispatch rather than letting the reviewer reconcile which SHA to
  judge.
- **Scope the brief to the diff**: changed files, the tests that cover
  them, the mutations to re-run, and the one or two cross-cutting probes
  (auth bypass, 401/404 matrix) worth redoing. "Run the suite" alone
  leaves coverage to the reviewer's guess; when a long-running reviewer is
  genuinely running the full suite, that is legitimate — check for live
  child processes before calling it stuck.
