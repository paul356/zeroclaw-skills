#!/usr/bin/env bash
# 打发行包：skills + tools + bridge + 三个脚本。用法: ./make-zip.sh [--with-binary]
set -uo pipefail
PACK="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
NAME="zeroclaw-pack-$(date +%Y%m%d)"
OUT="$PACK/$NAME.zip"
PY="${PYTHON:-python3}"
WITH_BIN=0
[[ "${1:-}" == "--with-binary" ]] && WITH_BIN=1

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
DEST="$STAGE/$NAME"
mkdir -p "$DEST"

tar -C "$PACK" -cf - \
  --exclude='./.git' --exclude='./logs' --exclude='./*.zip' \
  --exclude='./pack.env' --exclude='./mcp/bridge/bridge.env' \
  --exclude='./mcp/bridge/.selftest.json' \
  --exclude='__pycache__' --exclude='*.pyc' --exclude='*.pyo' \
  . | tar -C "$DEST" -xf -

if [[ $WITH_BIN -eq 1 ]]; then
  ZC="$(command -v zeroclaw || true)"
  [[ -n "$ZC" ]] || ZC="$HOME/.cargo/bin/zeroclaw"
  [[ -x "$ZC" ]] || { echo "XX 找不到 zeroclaw，去掉 --with-binary 再试" >&2; exit 1; }
  mkdir -p "$DEST/bin" && cp "$ZC" "$DEST/bin/zeroclaw"
  echo "ok  已附二进制：$ZC"
fi

rm -f "$OUT"
( cd "$STAGE" && "$PY" -m zipfile -c "$OUT" "$NAME" )   # 不依赖 zip 命令
unzip -tq "$OUT" >/dev/null || { echo "XX 生成的 zip 自检失败" >&2; exit 1; }
echo "ok  $OUT  ($(du -h "$OUT" | cut -f1))"
echo
echo "对方怎么用："
echo "  unzip $(basename "$OUT") && cd $NAME"
echo "  ./install.sh --restart"