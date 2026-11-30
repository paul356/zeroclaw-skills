#!/usr/bin/env python3
"""Run text mutations against a repo and require the named tests to go red.

Usage:
    python mutation_check.py mutations.json --repo /path/to/worktree

mutations.json:
{
  "run": "{py} -m pytest console/tests -q -p no:cacheprovider {tests}",
  "py": ".venv/bin/python",
  "mutations": [
    {"name": "drop-first-label-gate",
     "file": "console/app/segment.py",
     "edits": [{"old": "if not first.is_label:", "new": "if False:", "count": 1}],
     "tests": "-k first_photo_not_label"}
  ]
}

A mutation is KILLED when the run exits non-zero (the tests noticed it) and
SURVIVED when it exits 0. Surviving mutations are the finding. Every touched
file is restored with `git checkout --` in a finally block, and the run fails
if the worktree is left dirty.
"""
import argparse
import json
import pathlib
import subprocess
import sys


def sh(cmd, cwd):
    return subprocess.run(cmd, cwd=cwd, shell=True, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT)


def apply_edits(path, edits):
    src = path.read_text(encoding="utf-8")
    original = src
    for e in edits:
        old, new = e["old"], e["new"]
        want = e.get("count", 1)
        got = src.count(old)
        if got != want:
            raise SystemExit(f"{path}: expected {want} occurrence(s) of {old[:60]!r}, found {got}")
        src = src.replace(old, new)
    path.write_text(src, encoding="utf-8")
    return original


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("spec")
    ap.add_argument("--repo", default=".")
    args = ap.parse_args()
    repo = pathlib.Path(args.repo).resolve()
    spec = json.loads(pathlib.Path(args.spec).read_text(encoding="utf-8"))
    template = spec["run"]
    py = spec.get("py", sys.executable)

    results = []
    for m in spec["mutations"]:
        f = repo / m["file"]
        print(f"== {m['name']}: {m['file']}")
        try:
            apply_edits(f, m["edits"])
            cmd = template.format(py=py, tests=m.get("tests", ""))
            proc = sh(cmd, repo)
            killed = proc.returncode != 0
            tail = proc.stdout.strip().splitlines()[-3:]
            print("   rc=%s -> %s" % (proc.returncode, "KILLED" if killed else "SURVIVED"))
            for line in tail:
                print("   | " + line)
            results.append((m["name"], killed))
        finally:
            sh(f"git checkout -- {m['file']}", repo)

    dirty = sh("git status --porcelain", repo).stdout.strip()
    print("\n== summary")
    for name, killed in results:
        print(f"   {'KILLED  ' if killed else 'SURVIVED'} {name}")
    if dirty:
        print("\nworktree NOT clean after restore:\n" + dirty)
        return 2
    survived = [n for n, k in results if not k]
    if survived:
        print("\nsurvived mutations = real finding, send back:\n   " + "\n   ".join(survived))
        return 1
    print("\nall mutations killed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
