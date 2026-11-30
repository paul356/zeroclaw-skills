---
name: docker-selfhosting
description: Use when building docker images or self-hosting services.
---

# Docker Self-Hosting & Image Builds

## When to use
- Building / self-hosting a containerized service from source (`docker compose build`, `build:` blocks in compose)
- Diagnosing docker build failures: registry pull timeouts, apt / pnpm / npm errors inside RUN steps
- Wiring a local HTTP proxy into BOTH the build phase and the runtime phase

## Workflow
1. **Resource check first**: memory (`free -h`), disk of the docker root (`docker info --format '{{.DockerRootDir}}'` then `df -h` on that path — it often lives on a DIFFERENT volume than `$HOME`), free port (`ss -tlnp | grep <port>`), `docker compose version`.
2. Clone the pinned release shallow: `git clone --depth 1 --branch <tag> <url>`. If `$HOME` is tight, put the clone on the big-disk directory.
3. Write `.env` per the upstream quickstart (e.g. `USE_DB_AUTHENTICATION=false` for trusted-network single-host setups). Keep `.env` minimal — only service-native vars, NOT copies of `http_proxy`/`https_proxy`.
4. See which compose services build vs pull: `grep -nE "image:|build:" docker-compose.yaml`.
5. **Build serially**: `docker compose build <svc> && docker compose build <svc2> && ...` — parallel builds on a RAM-constrained host produce flaky failures.
6. Verify BEFORE starting: readiness endpoint, then an API smoke test.
7. Only `docker compose up -d` after the user explicitly confirms.

## Pitfalls (each verified in practice)
- **Do NOT `env -u` the proxy vars.** BuildKit pulls base images using the host proxy env (`http_proxy`/`https_proxy`). If Docker Hub is unreachable directly (symptom: `dial tcp [2a03:2880:...]:443: i/o timeout` — IPv6 direct), clearing the env kills the pull. Instead `source <proxy-script>` and keep the vars.
- **apt `NOSPLIT` / `Clearsigned file isn't valid`** = the apt source host is hijacked/intercepted at the network level (returns an HTML block page), NOT a proxy-var-naming bug. Verify: `curl -s -x http://127.0.0.1:8118 http://deb.debian.org/debian/dists/bookworm/Release` (real data) vs. without proxy (HTML). Fix by routing apt through the working proxy inside the Dockerfile — don't chase variable names.
- **Two networks, two proxy addresses.** `FROM`/registry pulls use the BuildKit daemon network + host proxy env. `RUN` steps use the build network:
  - Default sandbox/bridge → `127.0.0.1` inside RUN = the container itself; host proxy unreachable.
  - `build: {context: <dir>, network: host}` in compose → RUN shares the host net stack → `127.0.0.1:8118` in the Dockerfile ENV reaches the host proxy. This is the reliable pattern for proxied builds.
  - Runtime (bridge network) → use `host.docker.internal` + compose `extra_hosts: ["host.docker.internal:host-gateway"]`. Note: compose `extra_hosts` do NOT apply during build.
- **`pnpm install` → `ERR_PNPM_EAGAIN ... copyfile ... resource temporarily unavailable`** on overlayfs-over-ZFS: pnpm's default `clone` (reflink/CoW) import method fails. Verified fix: `pnpm install --package-import-method=hardlink`. Lowering `--network-concurrency` / `--child-concurrency` does NOT fix it (tested).
- **ARG vs ENV in a Dockerfile**: `ARG x=default` = build-time overridable input (`--build-arg x=...`), gone after the build; `ENV x=$x` = persists into the image, visible to later RUN steps AND the final running container. The standard combo is `ARG x=default` + `ENV x=$x`.
- **Strip proxy ENV before CMD** (user-flagged): proxy `ENV` persists into the final image; at runtime `127.0.0.1` points at the container's own loopback → stale garbage. After ALL network RUNs, add `ENV http_proxy= https_proxy= no_proxy= NO_PROXY=` so the shipped image is clean.
- **In-flight build ignores later Dockerfile edits**: edits made while `docker compose build` is running do NOT apply to the current build; the target service must be rebuilt afterwards (cache makes the delta layer fast).

- **PyPI 没有 `+cpu` 本地版本号**：requirements 钉 `torch==2.14.0+cpu` / `torchvision==0.29.0+cpu` 时直接 `uv pip install -r requirements.txt` 必失败（找不到该版本）。先 `uv pip install --index-url https://download.pytorch.org/whl/cpu torch torchvision`，再把 requirements 里 torch 两行过滤后装其余：`grep -vE '^(torch|torchvision)==' requirements.txt | uv pip install -r -`（uv 支持 `-r -` 从 stdin 读）。已装 CPU 版后 pin 视为满足，不会重复下载。
- **docker 端口映射后 pg_hba 的 `127.0.0.1 trust` 对宿主连接无效**：宿主 `127.0.0.1:<pub>` 连容器时，NAPT 后容器侧看到的来源是 docker 网关 IP，命中 `host all all all scram` 行而非 trust 行——凭"容器内 trust"推断外部连接免密是错的，密码真实生效。验证手法：错误密码/空密码打 127.0.0.1 都应被拒（`FATAL: password`），正确密码从局域网地址可通。同名端口映射 `0.0.0.0` 即暴露局域网，DB 收紧监听需重建容器（数据在 named volume 不丢）。
- **一键启动脚本幂等五查 + 凭据纪律**：venv 存在即复用（缺则 `uv venv .venv --python 3.11 --allow-existing`）；核心包可导入即跳过安装（`$PY -c "import fastapi, ..."`）；自签名证书缺失才生成（`openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -addext subjectAltName=DNS:localhost,IP:127.0.0.1,IP:<动态探测内网IP>`，已存在绝不覆盖）；docker 数据库容器三级状态（运行中→跳过 / 存在已停→`docker start` / 不存在→`docker run`，密码从 `POSTGRES_PASSWORD` 环境变量读）；`.env` 只校验键名存在，不打印值。**入库的操作脚本与文档零内置凭据**——密码一律从环境变量读，这是硬纪律。完整模式见 `references/service-bootstrap.md`。
- **Compose 容器名带 `-1` 后缀，rm 前先查**：`docker compose` 按 `<project>-<service>-<replica>` 命名（如 `firecrawl-foundationdb-1`、`firecrawl-foundationdb-init-1`），凭镜像/服务名手写 `docker rm` 会报名不存在（No such container）。先 `docker ps -a --format '{{.Names}}	{{.Status}}'` 拿确切名再删。删干净 Exited 容器是常规运维，即使 init 容器名看着像服务一部分——它跑完就该退。 `x-common-*:` YAML anchors apply ONLY to services that `<<: *anchor`. Standalone services (e.g. playwright-service defined without the anchor) silently miss every anchor field — including `extra_hosts` and `ulimits`. Symptom at runtime: playwright engine fails with `net::ERR_TUNNEL_CONNECTION_FAILED` / `DNS 解析失败` for `host.docker.internal` because the mapping was never added. Fix: add per-service `extra_hosts: ["host.docker.internal:host-gateway"]`, then `docker compose up -d <svc>` to recreate (config changes need recreate, not rebuild).
- **Healthcheck startup race on first `up -d`**: a service that boots slowly (rabbitmq ~17s) can be declared `unhealthy` by `docker compose up` (start_period+retries elapse during boot), which fails dependents (`dependency failed to start`). The logs show the service is actually fine (`Server startup complete`). Fix: simply re-run `docker compose up -d` — the now-healthy dependency satisfies the gate. Logs may also show transient `NuQ sender connection error ... rabbitmq 541 noproc` on first boot; verify it stops within ~30s before chasing it.
- **foundationdb-init exit messages are expected**: `Database created` then `ERROR: Database already exists!` on reruns is the init container's idempotency check resolving to the normal exit path. With `NUQ_BACKEND` unset, the queue runs on nuq-postgres and foundationdb is standby — its state does not affect the service.
- **Firecrawl self-host SSRF block (open issue)**: `web_fetch` on a PUBLIC url (Wikipedia) returned `Blocked: URL targets a private or internal network address` even though curl through the host proxy gets HTTP 200. Likely the SSRF pre-check inspects the resolved IP through the proxy path. Not yet resolved — try Firecrawl's SSRF protection toggle/env, or scrape targets that pass, and verify via `POST /v2/scrape` directly.

## Verification
- `docker inspect <image> | grep -i proxy` → confirm NO stale proxy ENV in the final image.
- `curl localhost:<port>/v0/health/readiness` (or the service's own readiness path) before smoke-testing.
- Smoke test the real endpoint (e.g. Firecrawl `POST /v2/scrape` with a URL → expect `success:true` + markdown).

## This user's workflow preferences
- Build serially, one service at a time; never let compose build in parallel on this host.
- `.env` keeps only service-native vars (e.g. `PROXY_SERVER` for Firecrawl), no `http_proxy` copies.
- Source the proxy via `~/.local/bin/set_proxy.sh` before builds; keep the shell proxy vars intact.
- Put build trees on `~/additional_space` (symlink to the 4.5T pool), not under `$HOME`.
- Never auto-start containers after a successful build — report and wait for explicit go-ahead.

## References
- `references/service-bootstrap.md` — 幂等一键启动脚本模式：venv 复用/依赖跳过判定、torch CPU/GPU 双源安装（PyPI 无 `+cpu` 版本）、自签名证书动态 SAN、数据库容器三级状态、凭据零内置纪律。
- `references/firecrawl-selfhost.md` — full Firecrawl v2.11.162 self-host session: exact compose edits, .env, proxy wiring, verification commands.