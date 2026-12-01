#!/usr/bin/env bash
# install.sh —— 解压后一条命令，装进**已有的** ZeroClaw。只有 skills + tools，别的一概不动。
#
#   ./install.sh                     # 装进 ~/.zeroclaw
#   ./install.sh --config-dir DIR    # 装进别的配置目录
#   ./install.sh --dry-run           # 只看会改什么
#   ./install.sh --restart           # 装完重启 daemon（skills 才会重新加载）
#   ./install.sh --prune-workspace   # 升级：清掉各 agent workspace 里与全局相同的旧副本
#   ./install.sh --no-link           # 不做软链，把共享工具复制进每个 skill（文件系统不支持软链时用）
#   ./install.sh --no-bridge         # 不碰 bridge MCP（连 config.toml 都不改）
#
# 装完的布局（全部共享，所有 agent 都能用，新建 agent 也不用再配）：
#   <config>/shared/open-skills/skills/<name>/SKILL.md   91 个 skill
#   <config>/shared/open-skills/tools/<tool>/            共享工具，被多个 skill 引用
#   config.toml: [skills] open_skills_enabled/open_skills_dir
#
# 幂等：重复跑只更新，不删你本地独有的 skill。
set -uo pipefail

PACK="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY="${PYTHON:-python3}"

CONFIG="${ZEROCLAW_CONFIG_DIR:-$HOME/.zeroclaw}"
DRY=0
RESTART=0
PRUNE=0
LINK=1
BRIDGE=1

log() { printf '%s\n' "$*"; }
die() { printf 'XX %s\n' "$*" >&2; exit 1; }

while [[ $# -gt 0 ]]; do
  case "$1" in
    --config-dir)      CONFIG="$2"; shift 2 ;;
    --dry-run|-n)      DRY=1; shift ;;
    --restart)         RESTART=1; shift ;;
    --prune-workspace) PRUNE=1; shift ;;
    --no-link)         LINK=0; shift ;;
    --no-bridge)       BRIDGE=0; shift ;;
    -h|--help)         sed -n '2,22p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *)                 die "未知参数：$1（--help 看用法）" ;;
  esac
done

CONFIG="${CONFIG/#\~/$HOME}"
CONFIG="$(cd "$CONFIG" 2>/dev/null && pwd)" || die "没有这个配置目录：$CONFIG
   这个包装进**已有**的 ZeroClaw；先装 ZeroClaw，或用 --config-dir 指到它的配置目录"
CFG="$CONFIG/config.toml"
[[ -f "$CFG" ]] || die "$CFG 不存在——不是 ZeroClaw 配置目录"

GLOBAL="$CONFIG/shared/open-skills"
SKILLS_DST="$GLOBAL/skills"
TOOLS_DST="$GLOBAL/tools"
SKILLS_SRC="$PACK/skills"
TOOLS_SRC="$PACK/tools"
[[ -d "$SKILLS_SRC" ]] || die "包里缺 skills/：$SKILLS_SRC"

STAMP="$(date +%Y%m%d-%H%M%S)"
BACKUP="$GLOBAL/.backup-$STAMP"

count_skills() { find "$1" -mindepth 2 -maxdepth 2 -name 'SKILL.md' 2>/dev/null | wc -l; }
SRC_N="$(count_skills "$SKILLS_SRC")"
[[ "$SRC_N" -gt 0 ]] || die "$SKILLS_SRC 下没有 SKILL.md"

log "== 装进现有 ZeroClaw =="
log "   配置目录: $CONFIG"
log "   技能:     $SRC_N 个 → $SKILLS_DST"
log "   工具:     $(find "$TOOLS_SRC" -mindepth 1 -maxdepth 1 -type d 2>/dev/null | wc -l) 个 → $TOOLS_DST"
log "   （全局层：所有 agent 共享，新建 agent 不用再配）"

# sync_dir SRC DST —— rsync 没有就 cp -a；不带 --delete，本地独有的不删
sync_dir() {
  local src="$1" dst="$2"
  [[ -d "$src" ]] || return 0
  if [[ $DRY -eq 1 ]]; then
    if command -v rsync >/dev/null; then
      local n; n="$(rsync -an --itemize-changes "$src/" "$dst/" 2>/dev/null | grep -c '^[<>ch]' || true)"
      log "   dry  $dst：会新增/更新 ${n:-0} 项"
    else
      log "   dry  $dst：无 rsync，会 cp -a 覆盖式复制"
    fi
    return 0
  fi
  mkdir -p "$dst"
  if command -v rsync >/dev/null; then
    rsync -a --exclude '__pycache__/' --exclude '*.pyc' "$src/" "$dst/"
  else
    cp -a "$src/." "$dst/"
    find "$dst" -name '__pycache__' -type d -exec rm -rf {} + 2>/dev/null
  fi
}

# ---------- 1. skills ----------
sync_dir "$SKILLS_SRC" "$SKILLS_DST"

# ---------- 2. tools ----------
sync_dir "$TOOLS_SRC" "$TOOLS_DST"
if [[ $DRY -eq 0 && -d "$TOOLS_DST" ]]; then
  find "$TOOLS_DST" -type f \( -name '*.sh' -o -name '*.py' \) -exec chmod +x {} + 2>/dev/null
  log "ok   tools: 已同步到 $TOOLS_DST"
fi

# ---------- 3. 把共享工具挂进引用它的 skill ----------
# 规则：tools/<t> 被哪些 skill 用，就看它们的脚本里有没有 `from <t>…` / `import <t>`。
# 挂法：<skill>/scripts/<t> -> <tools>/<t>（--no-link 则整份复制）。
link_one() {
  local skill="$1" tool="$2" dest="$SKILLS_DST/$1/scripts/$2" src="$TOOLS_DST/$2"
  [[ -d "$src" ]] || return 0
  if [[ -e "$dest" && ! -L "$dest" ]]; then
    if [[ $DRY -eq 1 ]]; then
      log "   dry  替换 $skill/scripts/$tool（原物移到 $BACKUP）"
      return 0
    fi
    mkdir -p "$BACKUP/$skill/scripts"
    mv "$dest" "$BACKUP/$skill/scripts/$tool"
  fi
  [[ -L "$dest" && "$(readlink "$dest")" == "$src" ]] && return 0
  if [[ $DRY -eq 1 ]]; then log "   dry  链接 $skill/scripts/$tool -> $src"; return 0; fi
  mkdir -p "$(dirname "$dest")"
  [[ -L "$dest" ]] && rm -f "$dest"
  if [[ $LINK -eq 1 ]] && ln -s "$src" "$dest" 2>/dev/null; then
    :
  else
    cp -a "$src" "$dest"
  fi
}

if [[ $DRY -eq 0 ]]; then
  for tdir in "$TOOLS_SRC"/*/; do
    [[ -d "$tdir" ]] || continue
    tool="$(basename "$tdir")"
    for sdir in "$SKILLS_DST"/*/; do
      [[ -d "$sdir" ]] || continue
      skill="$(basename "$sdir")"
      if grep -rqsE "^[[:space:]]*(from|import)[[:space:]]+${tool}([.[:space:]]|$)" \
           "$sdir" --include='*.py' --include='*.sh' 2>/dev/null; then
        link_one "$skill" "$tool"
        log "ok   $skill/scripts/$tool -> tools/$tool"
      fi
    done
  done
fi

# ---------- 4. config.toml 的 [skills] ----------
if [[ ! -x "$PACK/scripts/set-global-skills.py" ]]; then
  chmod +x "$PACK/scripts/set-global-skills.py" 2>/dev/null
fi
"$PY" "$PACK/scripts/set-global-skills.py" --config "$CONFIG" \
  $([[ $DRY -eq 1 ]] && echo --dry-run) \
  $([[ $PRUNE -eq 1 ]] && echo --prune) || die "[skills] 写入失败，config.toml 没被改动"

# ---------- 5. bridge MCP（web_search / web_extract / execute_code / process）----------
if [[ $BRIDGE -eq 1 && -d "$PACK/mcp/bridge" ]]; then
  if grep -qE '^name[[:space:]]*=[[:space:]]*"bridge"' "$CFG"; then
    log "ok   bridge: config.toml 里已有，跳过"
  elif [[ $DRY -eq 1 ]]; then
    log "dry  bridge: 会复制 mcp/bridge 并在 config.toml 里注册"
  else
    mkdir -p "$CONFIG/mcp"
    sync_dir "$PACK/mcp/bridge" "$CONFIG/mcp/bridge"
    benv="$CONFIG/mcp/bridge/bridge.env"
    if [[ ! -f "$benv" && -f "$CONFIG/mcp/bridge/bridge.env.example" ]]; then
      cp "$CONFIG/mcp/bridge/bridge.env.example" "$benv"
      chmod 600 "$benv"
      log "ok   bridge: 生成 bridge.env（按需填代理/密钥）"
    fi
    AGENT="$("$PY" - "$CFG" <<'PY'
import re, sys, pathlib
t = pathlib.Path(sys.argv[1]).read_text(encoding="utf-8", errors="replace")
m = re.findall(r"^\[agents\.([A-Za-z0-9_-]+)\]\s*$", t, flags=re.M)
print(m[0] if m else "")
PY
)"
    "$PY" "$PACK/scripts/merge-existing.py" \
      --config "$CFG" \
      --command "$(command -v python3 || echo /usr/bin/python3)" \
      --server "$CONFIG/mcp/bridge/server.py" \
      ${AGENT:+--agent "$AGENT"} || die "bridge 注册失败，config.toml 没被改动"
  fi
fi

# ---------- 6. 自检 ----------
if [[ $DRY -eq 0 ]]; then
  echo
  log "== 自检 =="
  log "   skills: $(count_skills "$SKILLS_DST") 个"
  log "   tools:  $(ls -1 "$TOOLS_DST" 2>/dev/null | tr '\n' ' ')"
  # 软链真的能用：拿 office 当样本做一次 import
  sample="$SKILLS_DST/docx/scripts"
  if [[ -d "$sample" ]]; then
    "$PY" - "$sample" <<'PY' || log "   share:  office 导入失败，检查它是不是断链"
import os, sys
sys.path.insert(0, sys.argv[1])
import office
print("   share:  office 导入正常 ->", os.path.realpath(os.path.join(sys.argv[1], "office")))
PY
  fi
  ZC_BIN="$(command -v zeroclaw 2>/dev/null || true)"
  [[ -n "$ZC_BIN" ]] || { [[ -x "$HOME/.cargo/bin/zeroclaw" ]] && ZC_BIN="$HOME/.cargo/bin/zeroclaw"; }
  if [[ -n "$ZC_BIN" ]]; then
    seen="$("$ZC_BIN" --config-dir "$CONFIG" skills list 2>/dev/null | head -1 || true)"
    log "   zeroclaw: ${seen:-skills list 无输出}"
  fi
  "$PY" -c 'import tomllib,sys;tomllib.load(open(sys.argv[1],"rb"))' "$CFG" 2>/dev/null \
    && log "   config: TOML 解析通过" \
    || log "   config: 跳过 TOML 校验（python <3.11）"
fi

# ---------- 7. 重启 ----------
echo
if [[ $RESTART -eq 1 && $DRY -eq 0 ]]; then
  if systemctl --user list-unit-files 2>/dev/null | grep -q '^zeroclaw\.service'; then
    log "== 重启 zeroclaw =="
    systemctl --user restart zeroclaw && sleep 3 && systemctl --user is-active zeroclaw
  elif pgrep -f "zeroclaw.*daemon" >/dev/null; then
    log "!= daemon 在跑但不是 systemd 服务，手动重启：pkill -f 'zeroclaw.*daemon' 再按原方式启动"
  else
    log "没有在跑的 daemon，下次启动就生效"
  fi
else
  log "做完。skills 要重启后才会重新加载：./install.sh --restart"
fi