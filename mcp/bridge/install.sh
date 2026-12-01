#!/usr/bin/env bash
# install.sh — 一条命令把 bridge MCP server 装好并自测。
#
#   ./install.sh            # 检查 python、生成 bridge.env、跑自测
#   ./install.sh --no-test  # 只做检查与初始化
#
# 不装依赖、不建 venv、不写系统目录。要求 Python >= 3.9（仅标准库）。
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY="${PYTHON:-python3}"
RUN_TEST=1
[[ "${1:-}" == "--no-test" ]] && RUN_TEST=0

echo "== bridge MCP server 安装检查 =="
echo "目录: $DIR"

command -v "$PY" >/dev/null || { echo "XX 找不到 $PY，先装 python3"; exit 1; }
"$PY" - "$PY" <<'EOF'
import sys
if sys.version_info < (3, 9):
    sys.exit(f"XX 需要 Python >= 3.9，当前 {sys.version.split()[0]}")
print(f"ok  python {sys.version.split()[0]}  ({sys.executable})")
EOF

chmod +x "$DIR/server.py"
echo "ok  server.py 可执行"

if [[ ! -f "$DIR/bridge.env" ]]; then
  cp "$DIR/bridge.env.example" "$DIR/bridge.env"
  echo "ok  已从 bridge.env.example 生成 bridge.env —— 记得检查 BRIDGE_PROXY"
else
  echo "ok  bridge.env 已存在（保留原样）"
fi

if [[ $RUN_TEST -eq 1 ]]; then
  echo
  echo "== 自测（联网：extract/search）=="
  "$PY" "$DIR/server.py" --selftest >"$DIR/.selftest.json" || true
  "$PY" - "$DIR/.selftest.json" <<'EOF'
import json, sys
r = json.load(open(sys.argv[1]))
for c in r["checks"]:
    print(("ok   " if c["ok"] else "FAIL ") + f'{c["check"]:<14} {c["ms"]:>5}ms  {str(c["detail"])[:70]}')
if not all(c["ok"] for c in r["checks"]):
    print("XX 自测有失败项 —— 多半是 bridge.env 里的 BRIDGE_PROXY / BRIDGE_FIRECRAWL_URL")
    sys.exit(1)
EOF
  rm -f "$DIR/.selftest.json"

  echo
  echo "== 协议帧自测（不联网）=="
  "$PY" "$DIR/test_protocol.py"
fi

cat <<EOF

== 接入 ZeroClaw ==
在 ~/.zeroclaw/config.toml 里加：

[[mcp.servers]]
name = "bridge"
transport = "stdio"
command = "$PY"
args = ["$DIR/server.py"]
tool_timeout_secs = 180

然后建一个 bundle 并授给 agent：

[mcp_bundles.bridge]
servers = ["bridge"]

并在 [agents.<你的agent>] 的 mcp_bundles 里加 "bridge"。
改完重启 daemon： zeroclaw daemon restart（或你的 reload 脚本）。
EOF