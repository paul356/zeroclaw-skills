#!/usr/bin/env python3
"""把 skills 目录注册成"全局 open-skills"——所有 agent 共享，新增 agent 零改动。

做的事（幂等）：
  1) [skills] open_skills_enabled = true
     [skills] open_skills_dir     = <config>/shared/open-skills   （必须是绝对路径，实测相对路径不生效）
     [skills] allow_scripts       = true                          （缺这个键才写）
  2) --prune：把各 agent workspace/skills 里与全局副本逐字节相同的目录
     移到 <config>/shared/skills/_deleted/prune-<时间戳>/（可恢复，不是 rm）
     只动完全相同的；用户自己改过的一律保留。

零依赖（只用标准库），Python 3.8+。
"""
import argparse
import hashlib
import os
import shutil
import sys
import time
import tomllib

BEGIN = "# >>> zeroclaw-pack: global skills (managed, do not edit by hand) >>>"
END = "# <<< zeroclaw-pack: global skills <<<"


def die(msg):
    print(f"XX {msg}", file=sys.stderr)
    sys.exit(1)


def tree_hash(d):
    h = hashlib.sha256()
    for root, dirs, files in os.walk(d):
        dirs.sort()
        for f in sorted(files):
            p = os.path.join(root, f)
            rel = os.path.relpath(p, d).replace(os.sep, "/")
            h.update(rel.encode() + b"\0")
            try:
                with open(p, "rb") as fh:
                    for chunk in iter(lambda: fh.read(65536), b""):
                        h.update(chunk)
            except OSError:
                h.update(b"<unreadable>")
    return h.hexdigest()


def read_cfg(path):
    with open(path, "rb") as fh:
        return tomllib.load(fh)


def write_cfg(path, text):
    stamp = time.strftime("%Y%m%d-%H%M%S")
    bak = f"{path}.bak-{stamp}"
    shutil.copy2(path, bak)
    tmp = f"{path}.tmp-{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    try:
        read_cfg(tmp)
    except Exception as exc:
        os.unlink(tmp)
        die(f"生成的 config.toml 解析不过，已放弃写入（原文件没动）：{exc}")
    os.replace(tmp, path)
    return bak


def strip_block(text):
    out, skip = [], False
    for line in text.splitlines(True):
        if line.strip() == BEGIN:
            skip = True
            continue
        if line.strip() == END:
            skip = False
            continue
        if not skip:
            out.append(line)
    return "".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True, help="配置目录，如 ~/.zeroclaw")
    ap.add_argument("--prune", action="store_true", help="把 workspace 里与全局完全相同的 skill 目录移走")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    cfgdir = os.path.abspath(os.path.expanduser(a.config))
    cfg = os.path.join(cfgdir, "config.toml")
    if not os.path.isfile(cfg):
        die(f"没有 {cfg}")
    global_dir = os.path.join(cfgdir, "shared", "open-skills")
    skills_dir = os.path.join(global_dir, "skills")
    if not a.dry_run and not os.path.isdir(skills_dir):
        die(f"先把 skills 放进来：{skills_dir}")

    data = read_cfg(cfg)
    cur = data.get("skills", {}) or {}
    want = {
        "open_skills_enabled": True,
        "open_skills_dir": global_dir,
    }
    changes = {k: v for k, v in want.items() if cur.get(k) != v}
    if "allow_scripts" not in cur:
        changes["allow_scripts"] = True

    print(f"== 全局 skills ==")
    print(f"   配置目录: {cfgdir}")
    print(f"   全局目录: {global_dir}")
    if changes:
        print("   要改的键: " + ", ".join(f"{k}={v!r}" for k, v in changes.items()))
    else:
        print("   config.toml 已经是这个状态，不用改")

    if changes and not a.dry_run:
        text = strip_block(open(cfg, encoding="utf-8").read())
        block = [BEGIN, "[skills]"]
        merged = dict(cur)
        merged.update(changes)
        for k, v in merged.items():
            if isinstance(v, bool):
                block.append(f"{k} = {'true' if v else 'false'}")
            elif isinstance(v, str):
                block.append(f'{k} = "{v}"')
        block.append("")
        block.append(END)
        text = text.rstrip("\n") + "\n\n" + "\n".join(block) + "\n"
        bak = write_cfg(cfg, text)
        print(f"   ok 已写入（备份 {os.path.basename(bak)}），TOML 校验通过")
    elif changes:
        print("   dry 会写入 config.toml")

    if not a.prune:
        return

    pruned = kept = 0
    moved_root = os.path.join(cfgdir, "shared", "skills", "_deleted", "prune-" + time.strftime("%Y%m%d-%H%M%S"))
    for agent in sorted(os.listdir(os.path.join(cfgdir, "agents"))) if os.path.isdir(os.path.join(cfgdir, "agents")) else []:
        ws = os.path.join(cfgdir, "agents", agent, "workspace", "skills")
        if not os.path.isdir(ws) or os.path.islink(ws):
            continue
        for name in sorted(os.listdir(ws)):
            src = os.path.join(ws, name)
            g = os.path.join(skills_dir, name)
            if not (os.path.isdir(src) and os.path.isdir(g)):
                continue
            if tree_hash(src) == tree_hash(g):
                pruned += 1
                if a.dry_run:
                    print(f"   dry 移走 {agent}/workspace/skills/{name}（与全局完全相同）")
                else:
                    dst = os.path.join(moved_root, agent, name)
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    shutil.move(src, dst)
            else:
                kept += 1
                print(f"   keep {agent}/workspace/skills/{name}（跟全局不一致，保留你的版本）")
    if pruned:
        tail = f"移到 {moved_root}（可恢复）" if not a.dry_run else "dry，未移动"
        print(f"   ok 与全局重复的 {pruned} 个已{'准备' if a.dry_run else ''}移走，{tail}")
    if kept:
        print(f"   {kept} 个本地版本保留了（内容不同，不覆盖）")


if __name__ == "__main__":
    main()
