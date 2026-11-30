#!/usr/bin/env python3
"""按禁用词类扫描一棵 JSON 产物树，输出可直接贴进任务书/PR 的统计数字。

用法：
  python3 leak_sweep.py <dir> --pattern '馆方|官方|展签|详情页|页面' [--pattern ...]
  python3 leak_sweep.py backend/content/demo/fact-cards \
      --pattern '上海博物馆|上博' --pattern 'shanghaimuseum\.net' --pattern '[A-Z]{1,2}[0-9]{8}'

输出：
  - 每类词命中的文件数 / 总命中数
  - 命中片段频次 Top N
  - 按 JSON 字段 kind（facts[].kind）切片
退出码：有命中 = 1，无命中 = 0（可直接当 CI 守卫用）。
"""
import argparse
import collections
import glob
import json
import os
import re
import sys


def walk_rows(obj, kind=None):
    """把 JSON 递归展开成 (kind, text) 行；dict 里的 'kind' 会下传。"""
    if isinstance(obj, dict):
        k = obj.get('kind', kind)
        for v in obj.values():
            yield from walk_rows(v, k)
    elif isinstance(obj, list):
        for v in obj:
            yield from walk_rows(v, kind)
    elif isinstance(obj, str):
        yield kind, obj


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('root')
    ap.add_argument('--pattern', action='append', required=True)
    ap.add_argument('--top', type=int, default=10)
    ap.add_argument('--snippet', type=int, default=8)
    args = ap.parse_args()

    pats = [(p, re.compile(p)) for p in args.pattern]
    files = sorted(glob.glob(os.path.join(args.root, '**', '*.json'), recursive=True))
    if not files:
        print(f'no json under {args.root}', file=sys.stderr)
        return 2

    per_pat_files = collections.Counter()
    per_pat_hits = collections.Counter()
    snippets = collections.defaultdict(collections.Counter)
    by_kind = collections.defaultdict(collections.Counter)

    for path in files:
        try:
            data = json.load(open(path, encoding='utf-8'))
        except (OSError, json.JSONDecodeError) as exc:
            print(f'skip {path}: {exc}', file=sys.stderr)
            continue
        hit_here = set()
        for kind, text in walk_rows(data):
            for raw, rx in pats:
                m = rx.search(text)
                if not m:
                    continue
                hit_here.add(raw)
                per_pat_hits[raw] += 1
                by_kind[raw][kind or '<none>'] += 1
                start = max(0, m.start() - args.snippet)
                end = min(len(text), m.end() + args.snippet)
                snippets[raw][text[start:end].strip()] += 1
        for raw in hit_here:
            per_pat_files[raw] += 1

    total = 0
    print(f'files scanned: {len(files)}')
    for raw, _ in pats:
        f, h = per_pat_files[raw], per_pat_hits[raw]
        total += h
        print(f'\n[{raw}]  files={f}  hits={h}')
        if not h:
            continue
        print('  by kind:', dict(by_kind[raw].most_common()))
        for snip, c in snippets[raw].most_common(args.top):
            print(f'  {c:>4}x  {snip[:120]}')

    print(f'\nTOTAL HITS: {total}')
    return 1 if total else 0


if __name__ == '__main__':
    sys.exit(main())
