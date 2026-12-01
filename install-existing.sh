#!/usr/bin/env bash
# install-existing.sh —— 装进**已有**的 ZeroClaw（默认 ~/.zeroclaw），一条命令。
#
#   ./install-existing.sh                  # 装 skills（全局共享，所有 agent 都能用）+ 补 bridge MCP
#   ./install-existing.sh --restart        # 装完顺手重启 daemon（推荐，skills 才会重新加载）
#   ./install-existing.sh --dry-run        # 只看会改什么
#   ./install-existing.sh --mode workspace # 老路子：每个 agent 的 workspace/skills 各拷一份
#   ./install-existing.sh --prune-workspace# 顺带把 workspace 里与全局逐字节相同的旧副本移走
#   ./install-existing.sh --no-docs        # 不碰身份文件（AGENTS/SOUL/... 一个都不补）
#
# 和 ./start.sh 的区别：
#   ./start.sh              → 独立模式：自带 home/ 当 --config-dir，不碰 ~/.zeroclaw
#   ./install-existing.sh   → 融入模式：往现有 config dir 里加东西，用你现在的模型/通道/密钥
#
# 做的事（全部幂等，重复跑没有副作用）：
#   1) skills    → 默认 <config>/shared/open-skills/skills/ + config.toml 的 [skills] 里
#                  写 open_skills_enabled/open_skills_dir（绝对路径）。
#                  这是"全局"层：所有 agent 都加载，包括以后新加的 agent，不用再登记。
#                  为什么不用 skill_bundles：bundle 目录虽然只有一份，但要逐个 agent 写
#                  skill_bundles = ["main"] 才生效，新 agent 会漏。
#                  --mode workspace 则退回老路子：<config>/agents/<agent>/workspace/skills/
#   2) 身份文件  → workspace 里缺哪个补哪个（AGENTS/SOUL/IDENTITY/TOOLS/MEMORY/USER/HEARTBEAT），
#                  已存在的一律不覆盖
#   3) bridge    → config.toml 里没有 bridge MCP 才追加；已有就跳过
set -uo pipefail

PACK="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY="${PYTHON:-python3}"

CONFIG="${ZEROCLAW_CONFIG_DIR:-$HOME/.zeroclaw}"
AGENT=""
RESTART=0
DRY=0
FORCE_DOCS=0
MODE="global"
PRUNE=0
NODOCS=0

log()  { printf '%s\n' "$*"; }
die()  { printf 'XX %s\n' "$*" >&2; exit 1; }

while [[ $# -gt 0 ]]; do
  case "$1" in
    --config-dir) CONFIG="$2"; shift 2 ;;
    --agent)      AGENT="$2"; shift 2 ;;
    --restart)    RESTART=1; shift ;;
    --dry-run|-n) DRY=1; shift ;;
    --force-docs) FORCE_DOCS=1; shift ;;
    --mode)       MODE="$2"; shift 2 ;;
    --prune-workspace) PRUNE=1; shift ;;
    --no-docs)    NODOCS=1; shift ;;
    -h|--help)    sed -n '2,20p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *)            die "未知参数：$1（--help 看用法）" ;;
  esac
done

CONFIG="${CONFIG/#\~/$HOME}"
[[ -d "$CONFIG" ]] || die "没有这个配置目录：$CONFIG
   这台机器上还没装过 ZeroClaw？那用独立模式：./start.sh"

CFG="$CONFIG/config.toml"
SKILLS_SRC="$PACK/home/shared/skills/main"
[[ -d "$SKILLS_SRC" ]] || die "包里缺 skills 目录：$SKILLS_SRC"

# ---------- 1. 认 agent ----------
if [[ -z "$AGENT" ]]; then
  [[ -f "$CFG" ]] || die "$CFG 不存在，用 --agent 指定 agent 名"
  AGENT="$("$PY" - "$CFG" <<'PY'
import re, sys, pathlib
text = pathlib.Path(sys.argv[1]).read_text(encoding="utf-8", errors="replace")
names = re.findall(r"^\[agents\.([A-Za-z0-9_-]+)\]\s*$", text, flags=re.M)
print(names[0] if names else "")
PY
)"
fi
if [[ -z "$AGENT" ]]; then
  mapfile -t DIRS < <(find "$CONFIG/agents" -maxdepth 1 -mindepth 1 -type d -printf '%f\n' 2>/dev/null | sort)
  [[ ${#DIRS[@]} -eq 1 ]] || die "认不出用哪个 agent（$CFG 里没有 [agents.*]，目录里有 ${#DIRS[@]:-0} 个）。用 --agent 指定"
  AGENT="${DIRS[0]}"
fi

WS="$CONFIG/agents/$AGENT/workspace"
case "$MODE" in
  global)    SKILLS_DST="$CONFIG/shared/open-skills/skills" ;;
  workspace) SKILLS_DST="$WS/skills" ;;
  *) die "--mode 只认 global 或 workspace（给的是：$MODE）" ;;
esac
log "== 融入现有 ZeroClaw =="
log "   配置目录: $CONFIG"
log "   agent:    $AGENT"
log "   模式:     $MODE$([[ $MODE == global ]] && echo '（所有 agent 共享，新增 agent 不用再配）')"
log "   技能目标: $SKILLS_DST"

if [[ "$MODE" == workspace && -L "$SKILLS_DST" ]]; then
  die "$SKILLS_DST 是符号链接。ZeroClaw 扫不到链接形式的 skills，先删掉它再来：
   rm \"$SKILLS_DST\"   （只删链接，不删内容）"
fi
[[ -e "$SKILLS_DST" ]] || { [[ $DRY -eq 1 ]] || mkdir -p "$SKILLS_DST"; }

# ---------- 2. 复制 skills ----------
count_skills() { find "$1" -mindepth 2 -maxdepth 2 -name 'SKILL.md' 2>/dev/null | wc -l; }
SRC_N="$(count_skills "$SKILLS_SRC")"
[[ "$SRC_N" -gt 0 ]] || die "$SKILLS_SRC 下没有 SKILL.md"

if [[ $DRY -eq 1 ]]; then
  if command -v rsync >/dev/null; then
    PEND="$(rsync -an --itemize-changes "$SKILLS_SRC/" "$SKILLS_DST/" 2>/dev/null | grep -c '^[<>ch]' || true)"
    log "dry   skills: 源 $SRC_N 个，会新增/更新 $PEND 项（已在位的不动）"
  else
    log "dry   skills: 源 $SRC_N 个（无 rsync，将用 cp -a 覆盖式复制）"
  fi
else
  if command -v rsync >/dev/null; then
    CHANGED="$(rsync -a --itemize-changes "$SKILLS_SRC/" "$SKILLS_DST/" 2>/dev/null | grep -c '^[<>ch]' || true)"
    rsync -a "$SKILLS_SRC/" "$SKILLS_DST/"
    log "ok   skills: $SRC_N 个源，本次新增/更新 ${CHANGED:-0} 项（无删除，你本地的 skill 保留）"
  else
    n=0
    for d in "$SKILLS_SRC"/*/; do
      [[ -f "$d/SKILL.md" ]] || continue
      name="$(basename "$d")"
      cp -a "$d" "$SKILLS_DST/$name"
      n=$((n+1))
    done
    log "ok   skills: 复制 $n 个（无 rsync，覆盖式）"
  fi
fi

# ---------- 2b. 全局模式：把目录注册成 open-skills（所有 agent 共享）----------
if [[ "$MODE" == global ]]; then
  "$PY" "$PACK/scripts/set-global-skills.py" --config "$CONFIG" \
      $([[ $DRY -eq 1 ]] && echo --dry-run) \
      $([[ $PRUNE -eq 1 ]] && echo --prune) || die "写 [skills] 失败，config.toml 没被改动"
fi

# ---------- 3. 身份文件：缺才补 ----------
DOCS=(AGENTS.md SOUL.md IDENTITY.md TOOLS.md MEMORY.md USER.md HEARTBEAT.md)
added=0
if [[ $NODOCS -eq 1 ]]; then
  log "skip 身份文件：--no-docs"
  DOCS=()
fi
for f in "${DOCS[@]}"; do
  src="$PACK/home/agent-template/$f"
  dst="$WS/$f"
  [[ -f "$src" ]] || continue
  if [[ -f "$dst" && $FORCE_DOCS -eq 0 ]]; then continue; fi
  added=$((added+1))
  [[ $DRY -eq 1 ]] && { log "dry   补 $f（现在没有）"; continue; }
  cp "$src" "$dst"
done
[[ $DRY -eq 0 && $added -gt 0 ]] && log "ok   身份文件：补了 $added 个（已有的没动）"
[[ $added -eq 0 && $NODOCS -eq 0 ]] && log "skip 身份文件：workspace 里都齐了"

# ---------- 4. bridge MCP：没有才加 ----------
BRIDGE_SRC="$PACK/home/mcp/bridge"
if [[ -f "$CFG" ]] && grep -qE '^name[[:space:]]*=[[:space:]]*"bridge"' "$CFG"; then
  log "skip bridge MCP：config.toml 里已有"
else
  log "ok   bridge MCP：config.toml 里没有，准备加上"
  if [[ $DRY -eq 0 ]]; then
    mkdir -p "$CONFIG/mcp"
    if [[ -d "$CONFIG/mcp/bridge" ]]; then
      rsync -a "$BRIDGE_SRC/" "$CONFIG/mcp/bridge/" 2>/dev/null || cp -a "$BRIDGE_SRC/." "$CONFIG/mcp/bridge/"
    else
      cp -a "$BRIDGE_SRC" "$CONFIG/mcp/"
    fi
    benv="$CONFIG/mcp/bridge/bridge.env"
    if [[ ! -f "$benv" && -f "$CONFIG/mcp/bridge/bridge.env.example" ]]; then
      cp "$CONFIG/mcp/bridge/bridge.env.example" "$benv"
      grep -q '^BRIDGE_WORKDIR=' "$benv" \
        && sed -i "s|^BRIDGE_WORKDIR=.*|BRIDGE_WORKDIR=$WS|" "$benv" \
        || printf 'BRIDGE_WORKDIR=%s\n' "$WS" >> "$benv"
      chmod 600 "$benv"
    fi
  fi
  "$PY" "$PACK/scripts/merge-existing.py" \
      --config "$CFG" --agent "$AGENT" \
      --command "$(command -v python3 || echo /usr/bin/python3)" \
      --server "$CONFIG/mcp/bridge/server.py" \
      $([[ $DRY -eq 1 ]] && echo --dry-run) || die "合并 config.toml 失败，配置没被改动"
fi

# ---------- 5. 自检 ----------
if [[ $DRY -eq 0 ]]; then
  echo
  log "== 自检 =="
  log "   skills: $(count_skills "$SKILLS_DST") 个 SKILL.md 在 $SKILLS_DST"
  ZC_BIN="$(command -v zeroclaw 2>/dev/null || true)"
  [[ -n "$ZC_BIN" ]] || { for c in "$HOME/.cargo/bin/zeroclaw" /usr/local/bin/zeroclaw; do [[ -x "$c" ]] && { ZC_BIN="$c"; break; }; done; }
  if [[ "$MODE" == global && -n "$ZC_BIN" ]]; then
    seen="$("$ZC_BIN" --config-dir "$CONFIG" skills list --agent "$AGENT" 2>/dev/null | grep -cE '^  [a-z0-9-]+ v' || true)"
    log "   agent:  ${AGENT} 现在能加载 ${seen:-?} 个 skill（含内置）"
  fi
  log "   示例:   $(find "$SKILLS_DST" -mindepth 2 -maxdepth 2 -name SKILL.md -printf '%h\n' 2>/dev/null | xargs -r -n1 basename | sort | head -6 | tr '\n' ' ')"
  if grep -qE '^name[[:space:]]*=[[:space:]]*"bridge"' "$CFG"; then
    log "   bridge: 已注册"
  fi
  if "$PY" -c 'import tomllib,sys;tomllib.load(open(sys.argv[1],"rb"))' "$CFG" 2>/dev/null; then
    log "   config: TOML 解析通过"
  else
    log "   config: 注意，TOML 解析没过（可能你这版 python <3.11，跳过）"
  fi
fi

# ---------- 6. 重启 ----------
echo
if [[ $RESTART -eq 1 ]]; then
  if systemctl --user list-unit-files 2>/dev/null | grep -q '^zeroclaw\.service'; then
    log "== 重启 zeroclaw 服务 =="
    systemctl --user restart zeroclaw && sleep 3 && systemctl --user is-active zeroclaw
  elif pgrep -f "zeroclaw.*daemon" >/dev/null; then
    log "!= 检测到 daemon 在跑，但不是 systemd 用户服务；手动重启："
    log "   pkill -f 'zeroclaw.*daemon' 然后按你原来的方式启动"
  else
    log "没有在跑的 daemon，下次启动就生效"
  fi
else
  log "做完。skills 要重启后才会重新加载："
  log "   systemctl --user restart zeroclaw     # 服务方式"
  log "   或者直接重跑一次你的启动命令"
  log "一次到位：./install-existing.sh --restart"
fi