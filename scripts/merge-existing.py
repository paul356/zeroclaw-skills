#!/usr/bin/env python3
"""merge-existing.py —— 把 bridge MCP 增量并进一份**已存在**的 config.toml。

和 render.py 的区别：render.py 是"生成整份配置"（给独立模式的空 home 用），
这里只做加法，用户那份配置里的模型 / 通道 / risk_profile 一个字节都不动。

三件事，全部幂等，重复跑不会重复写：
  1) [[mcp.servers]] name="bridge"      —— 没有就追加
  2) [mcp_bundles.bridge] servers=[..]  —— 没有就追加
  3) [agents.<agent>] 的 mcp_bundles 加上 "bridge" —— 不在就加

写前备份 config.toml.bak-<ts>，写后用 tomllib 重新解析校验结构，
解析或结构不对就回滚并退出非 0。
"""
from __future__ import annotations

import os
import re
import shutil
import stat
import sys
import time
from pathlib import Path

BRIDGE = "bridge"


def servers_names(text: str) -> list[str]:
    """[[mcp.servers]] 每个块里的 name = "..."。"""
    names: list[str] = []
    for block in re.split(r"^\[\[mcp\.servers\]\]\s*$", text, flags=re.M)[1:]:
        block = re.split(r"^\[\[?", block, flags=re.M)[0]
        m = re.search(r'^name\s*=\s*"([^"]+)"', block, flags=re.M)
        if m:
            names.append(m.group(1))
    return names


def has_table(text: str, table: str) -> bool:
    return re.search(rf"^\[{re.escape(table)}\]\s*$", text, flags=re.M) is not None


def agent_span(lines: list[str], agent: str) -> tuple[int, int] | None:
    """[agents.<agent>] 这一节的行区间（含表头，到下一个表头之前）。"""
    header = f"[agents.{agent}]"
    for i, ln in enumerate(lines):
        if ln.strip() == header:
            end = len(lines)
            for j in range(i + 1, len(lines)):
                if lines[j].lstrip().startswith("["):
                    end = j
                    break
            return i, end
    return None


def ensure_agent_bundle(lines: list[str], agent: str) -> bool:
    span = agent_span(lines, agent)
    if span is None:
        return False
    start, end = span
    for i in range(start + 1, end):
        m = re.match(r"^(\s*)mcp_bundles\s*=\s*\[(.*)\]\s*$", lines[i])
        if not m:
            continue
        items = re.findall(r'"([^"]*)"', m.group(2))
        if BRIDGE in items:
            return False
        items.append(BRIDGE)
        rendered = ", ".join('"' + x + '"' for x in items)
        lines[i] = f"mcp_bundles = [{rendered}]"
        return True
    lines.insert(start + 1, f'mcp_bundles = ["{BRIDGE}"]')
    return True


def main() -> int:
    args = sys.argv[1:]
    cfg_path = Path(args[args.index("--config") + 1]) if "--config" in args else None
    agent = args[args.index("--agent") + 1] if "--agent" in args else ""
    command = args[args.index("--command") + 1] if "--command" in args else ""
    server = args[args.index("--server") + 1] if "--server" in args else ""
    dry = "--dry-run" in args
    if not cfg_path or not cfg_path.is_file():
        print(f"XX 找不到配置文件：{cfg_path}", file=sys.stderr)
        return 2

    text = cfg_path.read_text(encoding="utf-8")
    changes: list[str] = []

    if BRIDGE not in servers_names(text):
        block = (
            "\n[[mcp.servers]]\n"
            f'name = "{BRIDGE}"\n'
            'transport = "stdio"\n'
            f'command = "{command}"\n'
            f'args = ["{server}"]\n'
            "tool_timeout_secs = 180\n"
        )
        text = text.rstrip("\n") + "\n" + block
        changes.append("追加 [[mcp.servers]] name=bridge")

    if not has_table(text, f"mcp_bundles.{BRIDGE}"):
        text = (
            text.rstrip("\n")
            + f"\n\n[mcp_bundles.{BRIDGE}]\nservers = [\"{BRIDGE}\"]\n"
        )
        changes.append(f"追加 [mcp_bundles.{BRIDGE}]")

    lines = text.splitlines()
    if agent and ensure_agent_bundle(lines, agent):
        text = "\n".join(lines) + "\n"
        changes.append(f'[agents.{agent}] mcp_bundles 加上 "{BRIDGE}"')

    if not changes:
        print("skip  config.toml 里 bridge 已就位（未改动）")
        return 0

    # 校验：解析 + 结构
    try:
        import tomllib  # py>=3.11

        data = tomllib.loads(text)
        names = [s.get("name") for s in data.get("mcp", {}).get("servers", [])]
        assert BRIDGE in names, "mcp.servers 里没有 bridge"
        assert BRIDGE in (data.get("mcp_bundles") or {}), "mcp_bundles.bridge 缺失"
        if agent:
            got = ((data.get("agents") or {}).get(agent) or {}).get("mcp_bundles") or []
            assert BRIDGE in got, f"agents.{agent}.mcp_bundles 里没有 bridge"
    except ModuleNotFoundError:
        pass  # 老 Python 无 tomllib，跳过结构校验（文本操作是保守的加法）
    except Exception as exc:  # noqa: BLE001
        print(f"XX 合并后配置校验失败，未写入：{exc}", file=sys.stderr)
        return 3

    if dry:
        print("dry  会做：" + "；".join(changes))
        return 0

    backup = cfg_path.with_name(f"config.toml.bak-{time.strftime('%Y%m%d-%H%M%S')}")
    shutil.copy2(cfg_path, backup)
    tmp = cfg_path.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.chmod(tmp, stat.S_IRUSR | stat.S_IWUSR)
    tmp.replace(cfg_path)
    print("ok   配置已合并：" + "；".join(changes))
    print(f"     备份：{backup}")
    return 0


if __name__ == "__main__":
    sys.exit(main())