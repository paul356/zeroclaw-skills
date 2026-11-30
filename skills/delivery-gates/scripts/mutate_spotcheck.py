#!/usr/bin/env python3
"""Parent-side mutation spot-check for a delegated delivery.

Applies ONE textual mutation to a source file, runs a targeted test
command, restores the file from a byte-exact backup, and verifies the
worktree is clean afterwards. Used to prove that a review claim
("test X pins behaviour Y") is real instead of taking the implementer's
word for it.

Usage:
  mutate_spotcheck.py --repo /path/to/worktree \\
      --file console/app/drafts.py \\
      --old 'missing = [f for ...]' --new 'missing = []' \\
      --test 'console/tests -q -k incomplete_anchor' \\
      --python backend/.venv/bin/python

Exit codes: 0 = KILLED (mutation made tests fail), 1 = SURVIVED
(tests still pass -> the assertion is not actually pinned), 2 = setup
problem (dirty file, pattern not unique, restore failed).

Rules baked in:
  * Refuse to run on a dirty file: a half-applied mutation left behind by
    an interrupted run silently corrupts the branch you are about to push.
  * Require the pattern to occur EXACTLY once; a second occurrence means
    you are probably mutating a helper the test does not exercise.
  * Restore in a `finally`, then assert `git diff --quiet -- <file>`.
    Restoration by re-writing the original text is not proof; the diff is.
  * One mutation per invocation. Batching several edits makes a RED result
    ambiguous about which line the test actually pins.
"""
import argparse
import pathlib
import shutil
import subprocess
import sys
import tempfile


def run(cmd, cwd, env=None):
    return subprocess.run(cmd, cwd=cwd, env=env, shell=isinstance(cmd, str),
                          capture_output=True, text=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--repo", required=True)
    p.add_argument("--file", required=True)
    p.add_argument("--old", required=True)
    p.add_argument("--new", required=True)
    p.add_argument("--test", required=True,
                   help="pytest target string, e.g. 'console/tests -q -k foo'")
    p.add_argument("--python", default="python3")
    a = p.parse_args()

    repo = pathlib.Path(a.repo).resolve()
    target = repo / a.file
    if not target.is_file():
        print(f"setup: missing file {target}")
        return 2

    dirty = run(["git", "diff", "--quiet", "--", a.file], repo)
    if dirty.returncode != 0:
        print(f"setup: {a.file} already modified; refusing to mutate")
        return 2

    original = target.read_text()
    count = original.count(a.old)
    if count != 1:
        print(f"setup: pattern occurs {count} times in {a.file}; need exactly 1")
        return 2

    tmp = pathlib.Path(tempfile.mkstemp(prefix="mutbak-", suffix=".py")[1])
    shutil.copy2(target, tmp)
    try:
        target.write_text(original.replace(a.old, a.new, 1))
        proc = run(f"{a.python} -m pytest {a.test}", repo)
        killed = proc.returncode != 0
        tail = (proc.stdout or "").strip().splitlines()[-3:]
        print(("KILLED  " if killed else "SURVIVED ") + a.file)
        for line in tail:
            print("   " + line)
    finally:
        shutil.copy2(tmp, target)
        tmp.unlink(missing_ok=True)

    if run(["git", "diff", "--quiet", "--", a.file], repo).returncode != 0:
        print(f"FATAL: restore failed for {a.file}; inspect the worktree now")
        return 2

    return 0 if killed else 1


if __name__ == "__main__":
    sys.exit(main())
