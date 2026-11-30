# 一键启动脚本模式（幂等 self-host bootstrap）

目标：新机器上一条命令完成 venv → 依赖 → 证书 → 数据库容器 → 拉起服务，且可重复执行不破坏已有状态。

## 脚本骨架（bash, set -euo pipefail, cd 到脚本所在目录）

```bash
#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
log(){ ... }; warn(){ ... }; fail(){ echo "[start] $*" >&2; exit 1; }
PY="${PY:-.venv/bin/python}"
PY_VER="${PY_VER:-3.11}"
PORT="${PORT:-8000}"
HOST="${HOST:-0.0.0.0}"

# 参数解析（POSIX 风格，非 getopt）：--cpu/--gpu/--skip-install/--help
TORCH_MODE=cpu
for a in "$@"; do case "$a" in
  --cpu) TORCH_MODE=cpu;;
  --gpu) TORCH_MODE=gpu;;
  --skip-install) SKIP_INSTALL=1;;
  --help) sed -n '2,20p' "$0"; exit 0;;
  *) fail "未知参数 $a";;
esac; done
```

## 各步骤的幂等判据

| 步骤 | 已就绪则跳过 | 缺失则执行 |
|---|---|---|
| venv | `.venv/bin/python` 存在 | `uv venv .venv --python $PY_VER --allow-existing`（uv 版本无关，0.11 均支持） |
| 依赖 | `$PY -c "import fastapi, uvicorn, sqlalchemy"` 成功 | 见下方 torch 双源安装 |
| 证书 | `certs/cert.pem` 且 `certs/key.pem` 均存在 | openssl 自签名（见下方） |
| 数据库容器 | 容器 running；存在已停则 `docker start`，也算"已就绪" | `docker run`（见下方） |
| .env | 必备键非空且非占位符 | 提示复制/填写，不阻断启动 |

## torch CPU/GPU 双源安装（实测）

requirements.txt 钉的是 `torch==2.14.0+cpu` —— PyPI 没有 `+cpu` 本地版本号，直接 `uv pip install -r requirements.txt` 失败。

```bash
if [ "$TORCH_MODE" = cpu ]; then
  log "安装 CPU 版 torch（pytorch 官方 CPU 源）…"
  uv pip install --python "$PY" --index-url https://download.pytorch.org/whl/cpu \
    "torch==2.14.0+cpu" "torchvision==0.29.0+cpu" || fail "torch CPU 源安装失败"
elif ! "$PY" -c "import torch" 2>/dev/null; then
  log "安装 CUDA 版 torch（PyPI 官方）…"
  uv pip install --python "$PY" torch torchvision || log "GPU 版失败，已回退（后续依赖安装会报错暴露）"
fi
log "安装其余依赖（requirements.txt 过滤 torch 两行）…"
grep -vE '^(torch|torchvision)==' requirements.txt \
  | uv pip install --python "$PY" -r - || fail "依赖安装失败"
```

已装 CPU 版后 pin 视为满足，`-r -` 不会再动 torch。GPU 版与 `+cpu` pin 不匹配，GPU 路径必须过滤同一两行。

## 自签名证书（缺失才生成，已存在绝不覆盖）

```bash
CERT="certs/cert.pem"; KEY="certs/key.pem"
if [ ! -f "$CERT" ] || [ ! -f "$KEY" ]; then
  mkdir -p certs
  IP=$(hostname -I 2>/dev/null | awk '{print $1}')
  CN="${IP:-localhost}"
  openssl req -x509 -newkey rsa:2048 -nodes -keyout "$KEY" -out "$CERT" -days 3650 \
    -subj "/CN=$CN" \
    -addext "subjectAltName=DNS:localhost,IP:127.0.0.1,IP:${IP}" || fail "证书生成失败"
  chmod 600 "$KEY"
fi
```

SAN 动态探测内网 IP，避免换网段后证书失效。

## 数据库容器三级状态 + 凭据纪律

```bash
ensure_db() {
  command -v docker >/dev/null 2>&1 || { warn "未安装 docker，请自行保证 5433 可用"; return 0; }
  if docker ps --format '{{.Names}}' | grep -qx 'atg-pg'; then return 0; fi          # ① 运行中
  if docker ps -a --format '{{.Names}}' | grep -qx 'atg-pg'; then                    # ② 已停
    docker start atg-pg >/dev/null && return 0
  fi
  pw="${POSTGRES_PASSWORD:-}"                                                       # ③ 不存在 → 创建
  [ -z "$pw" ] && { warn "需 export POSTGRES_PASSWORD=... 后重跑，或手动 docker run"; return 0; }
  docker run -d --name atg-pg -p 5433:5432 \
    -e POSTGRES_USER=atg -e POSTGRES_PASSWORD="$pw" -e POSTGRES_DB=atg_dev \
    pgvector/pgvector:pg16
}
```

**硬纪律**：入库的操作脚本/文档零内置凭据——密码、key、连接串一律从环境变量（或 .env）读取，只校验键名、不打印值。任务书/方案文档提交前做凭据扫描，命中值形态（密码/长串/连接串）则拒提交或脱敏。

## 拉起身

```bash
exec "$PY" -m uvicorn app.main:app --host "$HOST" --port "$PORT" \
  --ssl-certfile certs/cert.pem --ssl-keyfile certs/key.pem
```

`exec` 让进程接管脚本 PID，Ctrl+C 直接落到 uvicorn。测试拉起用 `PORT=8099 ./start.sh --skip-install` + `curl -sk https://127.0.0.1:8099/` 验活，不污染生产端口。

## 验证清单
- `bash -n start.sh` 语法
- `./start.sh --help` 打印用法后 exit 0
- `--skip-install` 快路径：日志顺序 = venv 复用 → 跳过安装 → 容器运行中 → 证书复用 → .env 就绪 → uvicorn 起 → HTTP 200
- 新机器全路径：uv venv 建新 → torch CPU 源安装 → 其余依赖 → 证书生成（首次）→ 容器 create → 拉起
