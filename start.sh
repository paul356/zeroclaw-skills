#!/usr/bin/env bash
# start.sh —— 唯一入口。下载解压后只需要这一条命令。
#
#   ./start.sh               前台跑 daemon（首次自动初始化：生成配置、建 skills 链接、写 bridge.env）
#   ./start.sh --bg          后台跑（日志 logs/daemon.log，pid 在 state/daemon.pid）
#   ./start.sh --service     装成 systemd/launchd 用户服务并启动（开机自启）
#   ./start.sh --status      看状态（只读，不做任何改动）
#   ./start.sh --stop        停掉 --bg 跑起来的 daemon
#   ./start.sh --render-only 只做初始化，不启动（调试用）
#   ./start.sh --force       重写 config.toml（会丢手工改动，慎用）
#   ./start.sh --resync-skills  用包里的 skills/ 覆盖 workspace 里的那份
#
# 没有 sync、没有 copy、没有手改路径：所有路径在 --render-only 阶段按"解压到哪算哪"重算。
set -euo pipefail

PACK="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HOME_DIR="$PACK/home"
ENV_FILE="$PACK/pack.env"
PY="${PYTHON:-python3}"

log()  { printf '%s\n' "$*"; }
die()  { printf 'XX %s\n' "$*" >&2; exit 1; }

MODE=fg
FORCE=
RESYNC=
for a in "$@"; do
  case "$a" in
    --bg|--daemon)   MODE=bg ;;
    --service)       MODE=service ;;
    --status)        MODE=status ;;
    --stop)          MODE=stop ;;
    --render-only)   MODE=render ;;
    --force)         FORCE=--force ;;
    --resync-skills) RESYNC=--resync-skills ;;
    -h|--help)       sed -n '2,18p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *)               die "未知参数：$a（--help 看用法）" ;;
  esac
done

# ---------- 1. 找 zeroclaw 二进制 ----------
[[ -f "$ENV_FILE" ]] || { cp "$PACK/pack.env.example" "$ENV_FILE"; chmod 600 "$ENV_FILE"; }
set -a; . "$ENV_FILE"; set +a

ZC="${ZC_BIN:-}"
if [[ -z "$ZC" ]]; then
  for c in "$PACK/bin/zeroclaw" "$(command -v zeroclaw || true)" \
           "$HOME/.cargo/bin/zeroclaw" "$HOME/.local/bin/zeroclaw" /usr/local/bin/zeroclaw; do
    [[ -n "$c" && -x "$c" ]] && { ZC="$c"; break; }
  done
fi
if [[ -z "${ZC:-}" ]]; then
  cat >&2 <<EOF
XX 没找到 zeroclaw 二进制。三种解决办法（选一个，都不用改代码）：
   1) 直接装：  curl -fsSL https://raw.githubusercontent.com/zeroclaw/zeroclaw/main/install.sh | sh
      或：      cargo install --path /path/to/zeroclaw
   2) 把二进制扔进 $PACK/bin/zeroclaw
   3) 在 pack.env 里写 ZC_BIN=/绝对路径/zeroclaw
EOF
  exit 2
fi

[[ "$MODE" == status || "$MODE" == stop ]] || {
  command -v "$PY" >/dev/null || die "需要 python3（>=3.9），先装上"
  "$PY" -c 'import sys;sys.exit(0 if sys.version_info>=(3,9) else 1)' || die "python3 版本 < 3.9"
}

# ---------- 2. 首次配置只问一个问题 ----------
if [[ "$MODE" != status && "$MODE" != stop ]]; then
  if [[ -z "${API_KEY:-}" && -t 0 ]]; then
    log "== 首次运行 =="
    log "请粘贴模型 API key（写入 pack.env，回车即可；也可留空，稍后手填）"
    printf 'API_KEY: '
    read -r key
    if [[ -n "${key:-}" ]]; then
      "$PY" - "$ENV_FILE" "$key" <<'EOF'
import sys, pathlib
p, key = pathlib.Path(sys.argv[1]), sys.argv[2]
lines = p.read_text(encoding="utf-8").splitlines()
out, hit = [], False
for ln in lines:
    if ln.startswith("API_KEY="):
        out.append(f"API_KEY={key}"); hit = True
    else:
        out.append(ln)
if not hit:
    out.append(f"API_KEY={key}")
p.write_text("\n".join(out) + "\n", encoding="utf-8")
EOF
      chmod 600 "$ENV_FILE"
      export API_KEY="$key"
      log "ok  已写入 pack.env"
    fi
  fi
fi

# ---------- 3. 渲染配置（幂等；不复制 skills，只建链接）----------
if [[ "$MODE" != status && "$MODE" != stop ]]; then
  log "== 初始化 =="
  log "包目录: $PACK"
  log "运行家: $HOME_DIR"
  "$PY" "$PACK/scripts/render.py" --pack "$PACK" ${FORCE:-} ${RESYNC:-}
  mkdir -p "$PACK/logs" "$HOME_DIR/state"
fi

run_daemon() { exec "$ZC" --config-dir "$HOME_DIR" daemon "$@"; }

case "$MODE" in
  status)
    exec "$ZC" --config-dir "$HOME_DIR" status
    ;;
  stop)
    pidf="$HOME_DIR/state/daemon.pid"
    if [[ -f "$pidf" ]] && kill -0 "$(cat "$pidf")" 2>/dev/null; then
      kill "$(cat "$pidf")" && log "ok 已停止 pid=$(cat "$pidf")"
      rm -f "$pidf"
    else
      log "没有在跑的 --bg daemon"
    fi
    ;;
  render)
    log "ok 初始化完成（未启动）。启动：./start.sh"
    ;;
  fg)
    log "== 启动 daemon（前台，Ctrl-C 停）=="
    run_daemon
    ;;
  bg)
    pidf="$HOME_DIR/state/daemon.pid"
    if [[ -f "$pidf" ]] && kill -0 "$(cat "$pidf")" 2>/dev/null; then
      die "已在运行 pid=$(cat "$pidf")；先 ./start.sh --stop"
    fi
    logfile="$PACK/logs/daemon.log"
    nohup "$ZC" --config-dir "$HOME_DIR" daemon >>"$logfile" 2>&1 &
    echo $! > "$pidf"
    sleep 3
    if kill -0 "$(cat "$pidf")" 2>/dev/null; then
      log "ok daemon 已在后台启动 pid=$(cat "$pidf")"
      log "   日志: $logfile"
      log "   自查: ./start.sh --status"
    else
      rm -f "$pidf"; die "启动失败，日志：$logfile"
    fi
    ;;
  service)
    log "== 装成用户服务（开机自启）=="
    "$ZC" service install --config-dir "$HOME_DIR"
    "$ZC" service start --config-dir "$HOME_DIR"
    sleep 2
    "$ZC" service status --config-dir "$HOME_DIR" || true
    log "注意：服务单元名固定为 zeroclaw.service，一台机器只能有一份。"
    ;;
esac