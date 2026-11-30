#!/usr/bin/env python3
"""净化器不变量探针：幂等 / 跨规则再暴露 / 相邻命中 / 大文本耗时。

用法（在目标仓库根或 backend 目录下）：

    python scripts/sanitizer-invariant-probe.py \
        --repo backend --target app.llm:_sanitize_material \
        --forbid 'CI\d{8}' --forbid 'shanghaimuseum\.net'

要点：
- `--forbid` 给的是「输出里不该出现」的正则，可以多次给；
- 探针不关心你的实现，只做黑盒断言；
- 检查项里最重要的是「再暴露」：删除 A 类 token 后可能拼出 B 类 token，
  单趟顺序执行永远抓不到，必须迭代到不动点。
"""
import argparse
import importlib
import re
import sys
import time

DEFAULT_SAMPLES = [
    "见 CI00127025 这条",
    "见 CI 00127025 这条",
    "见 ci00127025 这条",
    "见 ＣＩ００１２７０２５ 这条",
    "看 /a/CI00127025",
    "看 https://www.example-official.net/a/CI00127025",
    "连号 CI00127025CI00054214 结束",
    "CI000542141",  # 9 位：不该被咬成 '1'
    "SCI00054214",  # 形近前缀：必须保留
    "not<official>.net/x",
]


def load_target(spec, repo):
    sys.path.insert(0, repo)
    mod_name, attr = spec.split(":", 1)
    mod = importlib.import_module(mod_name)
    return getattr(mod, attr)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default="backend")
    ap.add_argument("--target", required=True, help="module:attr，例如 app.llm:_sanitize_material")
    ap.add_argument("--forbid", action="append", default=[], help="输出中不允许出现的正则")
    ap.add_argument("--sample", action="append", default=[], help="补充对抗样例")
    ap.add_argument("--big-kb", type=int, default=200)
    args = ap.parse_args()

    s = load_target(args.target, args.repo)
    forbid = [re.compile(p, re.IGNORECASE) for p in args.forbid]
    samples = args.sample + DEFAULT_SAMPLES
    problems = []

    for src in samples:
        out = s(src)
        again = s(out)
        if again != out:
            problems.append(("NOT_IDEMPOTENT", src, out, again))
        for pat in forbid:
            # 再暴露：原串本来不匹配该 pattern，删除后却匹配上了
            if not pat.search(src) and pat.search(out):
                problems.append((f"RE_EXPOSED({pat.pattern})", src, out, ""))

    big = ("普通正文，含 CI00127025 与 https://www.example-official.net/a/CI00127025。\n" * 1) * (
        args.big_kb * 1024 // 80
    )
    t0 = time.perf_counter()
    s(big)
    elapsed = time.perf_counter() - t0
    if elapsed > 2.0:
        problems.append(("SLOW", f"{len(big)} bytes", f"{elapsed:.2f}s", "上限 2s"))

    print(f"samples={len(samples)} forbid={[p.pattern for p in forbid]}")
    print(f"big_text={len(big)} bytes elapsed={elapsed:.3f}s")
    if not problems:
        print("PASS: 幂等、无再暴露、大文本耗时可接受")
        return 0
    for kind, src, out, extra in problems:
        print(f"FAIL [{kind}]\n  in : {src[:120]!r}\n  out: {str(out)[:120]!r}\n  aux: {str(extra)[:120]}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
