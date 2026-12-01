#!/usr/bin/env bash
# make-zip.sh —— 打一个"解压即用"的包。
#
#   ./make-zip.sh                 # 不含二进制（用户自带 zeroclaw）
#   ./make-zip.sh --with-binary   # 把当前这台机器上的 zeroclaw 一起塞进 bin/（~50MB）
#
# 产出的 zip 里：skills 只有一份（包根），配置由首次 ./start.sh 现场生成，
# 不含 pack.env / config.toml / data / logs，所以不会带上你的 key 和历史。
set -euo pipefail
PACK="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PACK"

NAME="zeroclaw-pack-$(date +%Y%m%d)"
OUT="$PACK/$NAME.zip"
PY="${PYTHON:-python3}"
WITH_BIN=0
[[ "${1:-}" == "--with-binary" ]] && WITH_BIN=1

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
DEST="$STAGE/$NAME"
mkdir -p "$DEST"

# 只要源码 + skills + bridge + 模板
tar -C "$PACK" -cf - \
  --exclude='./.git' --exclude='./logs' --exclude='./*.zip' \
  --exclude='./pack.env' --exclude='./home/config.toml' \
  --exclude='./home/data' --exclude='./home/state' \
  --exclude='./home/mcp/bridge/bridge.env' \
  --exclude='./home/agents/*/workspace/skills' \
  --exclude='__pycache__' --exclude='*.pyc' \
  . | tar -C "$DEST" -xf -

if [[ $WITH_BIN -eq 1 ]]; then
  ZC="$(command -v zeroclaw || true)"
  [[ -n "$ZC" ]] || ZC="$HOME/.cargo/bin/zeroclaw"
  [[ -x "$ZC" ]] || { echo "XX 找不到 zeroclaw，去掉 --with-binary 再试" >&2; exit 1; }
  mkdir -p "$DEST/bin" && cp "$ZC" "$DEST/bin/zeroclaw"
  echo "ok  已附二进制：$ZC"
fi

mkdir -p "$DEST/logs"
rm -f "$OUT"
( cd "$STAGE" && "$PY" -m zipfile -c "$OUT" "$NAME" )   # 不依赖 zip 命令
unzip -tq "$OUT" >/dev/null || { echo "XX 生成的 zip 自检失败" >&2; exit 1; }
echo "ok  $OUT  ($(du -h "$OUT" | cut -f1))"
echo
echo "对方怎么用："
echo "  unzip $(basename "$OUT") && cd $NAME"
echo "  ./install-existing.sh     # 已有 ~/.zeroclaw：装进现有实例（推荐）"
echo "  ./start.sh                # 没有 ZeroClaw：独立起一套"