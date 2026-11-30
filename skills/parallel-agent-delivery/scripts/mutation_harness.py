#!/usr/bin/env python3
"""Mutation harness for parent-side acceptance: apply / test / restore, one mutation at a time.

Usage:
    python mutation_harness.py spec.json --repo /path/to/worktree \
        [--python backend/.venv/bin/python] [--test-arg console/tests]

spec.json:
    [{"name": "M1 drop-left-boundary",
      "file": "console/app/ci.py",
      "old": "(?<![A-Za-z0-9-])",
      "new": "",
      "tests": ["console/tests/test_drafts.py::TestCiBoundariesEndToEnd"]}]

Verdicts, per mutation:
    KILLED        >=1 test failed and the run executed tests
    SURVIVED      tests ran and all passed
    NO_MATCH      the 'old' snippet is absent (code moved) -> mutation never applied, not evidence
    INCONCLUSIVE  pytest exited 2/3/4 (usage/collection error) or printed no summary -> rerun

Always restores the original bytes and verifies them at the end; a non-restored tree is fatal.
Exit code: 0 only if every mutation is KILLED.
"""
import argparse, json, re, subprocess, sys
from pathlib import Path

SUMMARY = re.compile(r"(\d+) failed|(\d+) passed")


def run(cmd, cwd):
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("spec")
    ap.add_argument("--repo", required=True)
    ap.add_argument("--python", default=sys.executable)
    ap.add_argument("--test-arg", default="tests")
    a = ap.parse_args()

    repo = Path(a.repo).resolve()
    specs = json.loads(Path(a.spec).read_text())
    rows, fatal = [], False

    for m in specs:
        target = repo / m["file"]
        original = target.read_text()
        if m["old"] not in original:
            rows.append((m["name"], "NO_MATCH", "snippet absent"))
            continue
        mutated = original.replace(m["old"], m["new"], 1)
        if mutated == original:
            rows.append((m["name"], "NO_MATCH", "replacement is a no-op"))
            continue
        target.write_text(mutated)
        try:
            # -k / test ids must be single argv entries; never build a shell string.
            cmd = [a.python, "-m", "pytest", "-q", "-p", "no:cacheprovider", *m.get("tests", [a.test_arg])]
            rc, out = run(cmd, repo)
        finally:
            target.write_text(original)
        if target.read_text() != original:
            fatal = True
            rows.append((m["name"], "RESTORE_FAILED", ""))
            continue
        failed = int((SUMMARY.search(out).group(1) or 0)) if SUMMARY.search(out) else 0
        if rc in (2, 3, 4) or not SUMMARY.search(out):
            rows.append((m["name"], "INCONCLUSIVE", f"rc={rc} no usable summary"))
        elif failed > 0:
            first = next((l for l in out.splitlines() if l.startswith("FAILED")), "")
            rows.append((m["name"], "KILLED", first[:120]))
        else:
            rows.append((m["name"], "SURVIVED", "all green"))

    width = max(len(r[0]) for r in rows) if rows else 10
    for name, verdict, note in rows:
        print(f"{name:<{width}}  {verdict:<12} {note}")

    rc, status = run(["git", "status", "--porcelain"], repo)
    if status.strip():
        print("DIRTY TREE after restore:\n" + status.strip())
        fatal = True
    bad = [r for r in rows if r[1] != "KILLED"]
    print(f"\n{len(rows) - len(bad)}/{len(rows)} KILLED")
    sys.exit(1 if (fatal or bad) else 0)


if __name__ == "__main__":
    main()
