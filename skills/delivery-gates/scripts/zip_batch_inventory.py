#!/usr/bin/env python3
"""只读清点一批采集照片的 zip，不落盘。

用法:
    python zip_batch_inventory.py <zip> [--max-photos 200] [--max-mb 350]

输出: 文件数、是否平铺、扩展名分布、解压体积、文件名排序是否单调（时间戳命名时）。
退出码: 0 = 在限内; 2 = 超出 --max-photos 或 --max-mb。
"""
import argparse
import os
import re
import sys
import zipfile

TIME_RE = re.compile(r"(\d{8})[_-]?(\d{6})")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("zip_path")
    ap.add_argument("--max-photos", type=int, default=0)
    ap.add_argument("--max-mb", type=float, default=0.0)
    a = ap.parse_args()

    with zipfile.ZipFile(a.zip_path) as z:
        infos = z.infolist()

    files = [i for i in infos if not i.is_dir()]
    names = sorted(i.filename for i in files)
    nested = [n for n in names if "/" in n or "\\" in n]
    raw = sum(i.file_size for i in files)
    comp = sum(i.compress_size for i in files)
    exts = {}
    for n in names:
        e = os.path.splitext(n)[1].lower()
        exts[e] = exts.get(e, 0) + 1

    stamps = []
    for n in names:
        m = TIME_RE.search(os.path.basename(n))
        if m:
            stamps.append(m.group(1) + m.group(2))
    monotonic = stamps == sorted(stamps) if len(stamps) == len(names) else None

    print(f"zip            : {a.zip_path} ({os.path.getsize(a.zip_path)/1e6:.1f} MB on disk)")
    print(f"photos         : {len(files)}")
    print(f"nested paths   : {len(nested)}  ({'flat OK' if not nested else 'NOT flat: ' + str(nested[:3])})")
    print(f"uncompressed   : {raw/1e6:.1f} MB (ratio {raw/max(comp,1):.2f}x)")
    print(f"extensions     : {dict(sorted(exts.items(), key=lambda kv: -kv[1]))}")
    print(f"first / last   : {names[0] if names else '-'} ... {names[-1] if names else '-'}")
    print(f"time monotonic : {monotonic} (None = not every name carries a timestamp)")

    bad = []
    if a.max_photos and len(files) > a.max_photos:
        bad.append(f"photos {len(files)} > {a.max_photos}")
    if a.max_mb and raw / 1e6 > a.max_mb:
        bad.append(f"uncompressed {raw/1e6:.0f} MB > {a.max_mb:.0f} MB")
    if nested:
        bad.append("nested directories present (pipeline expects flat)")
    if bad:
        print("OVER LIMITS  : " + " | ".join(bad))
        return 2
    print("verdict        : within limits")
    return 0


if __name__ == "__main__":
    sys.exit(main())
