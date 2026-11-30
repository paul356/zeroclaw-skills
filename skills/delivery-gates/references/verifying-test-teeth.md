# Verifying that a delivered guard actually has teeth

An agent saying "I added a test that locks X" is a claim, not evidence. The thing to verify is not that the new test passes — it is that the test FAILS when X is broken, and that the failure names the object (card id / file / symbol) rather than a generic assert.

Do this parent-side, without editing the PR worktree.

## Mutation loop

1. Copy the input tree to `/tmp` (`cp -a backend/content /tmp/probe`) and point the loader at the copy via the project's content-root env var (`ATG_CONTENT_DIR=...`).
2. Make exactly ONE semantic break per run:
   - change a value the guard claims to cover
   - delete a required field
   - replace a whole text with a single punctuation char — this catches "asserts non-empty" guards
   - insert a forbidden term from the project's blacklist
3. Run only that test. Require red + the object named in the failure message.
4. Repeat with 4–6 different breaks, each aimed at a different claim. A guard that catches deletion but not substitution is a partial guard; say so, don't accept it.
5. If the test hardcodes the module-level constant and ignores the env override (e.g. `from app.config import CONTENT_DIR`), swap the real directory for a symlink inside a scratch worktree: `mv content/sub /tmp/bak && ln -s /tmp/bak content/sub`, run the test, restore, then confirm `git status --porcelain` is empty. Never leave the swap behind.
6. Also verify the guard's *shape*: an assertion that a path is not a symlink must cover every root it claims (`content`, `fact-cards`, `context-cards` …) — testing one and writing "路径与加载来源" in the docstring is the failure to catch.

## Auditing coverage claims in docs

- Every sentence of the form "X 由 Y 测试兜底" / "发布闸会拦住 Z" must map to a grep-able code point. Grep the keyword to the script and flag, then read the default: `--content-root` with `default=None` and no caller in pipeline/CI means the option exists and no live gate does.
- "The tool supports flag F" is not "the pipeline passes F". Check callers (`grep -n F scripts/pipeline.sh .github/workflows/*.yml`).
- When a guard's scope narrows (all cards → only the row being published), every doc sentence written under the old scope must be corrected in the same PR. Otherwise the PR ships a promise the code no longer keeps — and a later reviewer will find it.
- Same class of defect: a file header claiming "退出码与实际逐条对齐" that omits a real category (e.g. 配置错误). If the header enumerates a contract, enumerate it completely.

## Handling review verdicts

- APPROVE with 0 P0/P1/P2 is a floor. When the task's subject IS documentation/behavior alignment, a P3 that says "the header claims alignment but omits case X" is a defect of that task, not a nit: fix it and re-review at the new SHA (§5 requires reviewer SHA == HEAD anyway, so a fix round always costs another review).
- P3s about pre-existing wording or repo-wide conventions (a hardcoded count that must be bumped when content grows) stay out of scope — state that explicitly in the fix brief, otherwise the agent widens the PR silently.
- A doc-only fix round must be provably doc-only: brief it as "只改这两处注释，零可执行语句变化", then diff for it and re-run the affected tests before pushing.
- If two rounds keep hitting the same class ("test claims to lock, actually locks a subset"), fix the assertion layer, not another example.

## Teeth-proof hygiene

- Mutations live in `/tmp` copies; the repo worktree must end clean (`git status --porcelain` empty) and the branch must not gain a commit from the probe.
- Report the mutation that went red, verbatim (which card, which field, which term). "Tests pass" is not evidence; "changed `ding_03` first fact to 据记载，→ red with AssertionError: ding_03" is.
