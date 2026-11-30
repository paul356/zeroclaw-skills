# Firecrawl v2.11.162 self-host deployment (2026-09-10)

Full transcript of the first successful self-hosted Firecrawl deployment on
this host. The SKILL.md has the generalized rules; this file has the raw
sequence, commands, and observations that produced them.

## Environment at time of deployment

- Host is behind a corporate/ISP proxy: `http://127.0.0.1:8118` also reachable
  as `192.168.71.5:8118`. Shell env may carry `http_proxy=http://192.168.71.5:8118`
  system-wide; `~/.local/bin/set_proxy.sh` sets the 127.0.0.1 flavor.
- ISP DNS: `116.228.111.118`, `180.168.255.18` (+ IPv6 variants).
- Docker compose v5.5.0, Docker 29.7.2, storage driver `overlayfs` on
  ZFS dataset `/THE_ONLY_ONE_POOL/NORMAL_DATASET` (4.5TB, 3.0TB free).
- RAM 15GB total, ~3-4GB available.
- `/home` 40G with only ~5GB free → deploy on `~/additional_space` which is a
  symlink to `/THE_ONLY_ONE_POOL/NORMAL_DATASET/user1`.

## Deployment steps (final working recipe)

```bash
# 1. Clone (shallow, pinned tag) onto big disk
mkdir -p ~/additional_space && cd ~/additional_space
git clone --depth 1 --branch v2.11.162 https://github.com/firecrawl/firecrawl.git
#   (moved from ~/firecrawl via `mv` since /home was tight)

# 2. .env for compose (trusted-network quickstart, per official docs)
#    USE_DB_AUTHENTICATION=false
#    POSTGRES_USER=postgres
#    POSTGRES_PASSWORD=<32+ char>
#    POSTGRES_DB=postgres
#    PROXY_SERVER=http://host.docker.internal:8118
#    ALLOW_LOCAL_WEBHOOKS=true        # added later for SSRF via playwright

# 3. compose changes (3 edits)
#    a) api + playwright-service + nuq-postgres: build: {context: ..., network: host}
#    b) playwright-service: extra_hosts: ["host.docker.internal:host-gateway"]
#       (api gets it via x-common-service anchor; playwright did NOT — root cause
#        of ERR_TUNNEL_CONNECTION_FAILED at runtime)
#    c) (optional) keep foundationdb as-is; NUQ_BACKEND unset → postgres queue

# 4. Dockerfile changes (3 files)
#    Add near top (after FROM, before first network RUN):
#      ARG http_proxy=http://127.0.0.1:8118
#      ARG https_proxy=http://127.0.0.1:8118
#      ARG no_proxy=*.feishu.cn,*.aliyuncs.com,*.aliyun.com,*.deepseek.com,*.eastmoney.com,*.npmmirror.com,localhost,127.0.0.1
#      ENV http_proxy=$http_proxy
#      ENV https_proxy=$https_proxy
#      ENV no_proxy=$no_proxy
#      ENV NO_PROXY=$no_proxy
#    Add near bottom (after ALL network RUNs, before CMD):
#      ENV http_proxy=
#      ENV https_proxy=
#      ENV no_proxy=
#      ENV NO_PROXY=
#    pnpm lines:
#      pnpm install --frozen-lockfile --package-import-method=hardlink \
#        --network-concurrency=4 --child-concurrency=2
#    (api/Dockerfile: same ENV/ARG block needed in BOTH base and go-build stages)

# 5. Build serially (one && chain; parallel exhausts RAM/fds)
source ~/.local/bin/set_proxy.sh && \
docker compose build playwright-service && \
docker compose build api && \
docker compose build nuq-postgres

# 6. Up (first run races rabbitmq cold start; second run fixes it)
docker compose up -d          # rabbitmq may be marked unhealthy on 1st try
docker compose up -d          # re-run: api starts once rabbitmq healthy
curl -s localhost:3002/v0/health/readiness   # → {"status":"ok"}

# 7. Hermes wiring
#    ~/.hermes/.env:  FIRECRAWL_API_URL=http://localhost:3002
#    config.yaml:     web.search_backend: ddgs
#                     web.extract_backend: firecrawl
#                     security.allow_private_urls: true   # SSRF false-positive
#    Restart gateway EXTERNALLY: systemctl --user restart hermes-gateway.service
```

## Error timeline (each → fix)

1. `apt-get update ... NOSPLIT` in api build → direct HTTP to deb.debian.org
   hijacked → proxy injection into Dockerfile + host-network build.
2. `docker build` metadata fetch `dial tcp [2a03:2880:...]:443 timeout` →
   BuildKit needs proxy for registry; `env -u http_proxy` made it WORSE;
   correct = source set_proxy.sh (proxy stays) + build network host.
3. `ERR_PNPM_EAGAIN [importPackage ...] copyfile ... resource temporarily
   unavailable` → pnpm default `clone` (reflink) on overlayfs-over-ZFS
   returns EAGAIN → `--package-import-method=hardlink` fixed it (verified in
   standalone `docker run` container first, 3 methods all passed).
4. `docker inspect` showed runtime images still carried
   `http_proxy=http://127.0.0.1:8118` → added ENV-clearing lines at end of
   each Dockerfile; re-verified with docker inspect (all 6 proxy vars empty).
5. `web_fetch` → `Blocked: URL targets a private or internal network address`
   even though direct `curl POST /v2/scrape` succeeded → NOT Firecrawl;
   Hermes `plugins/web/firecrawl/provider.py` re-checks final URL with
   `tools/url_safety.py:is_safe_url()`; local DNS returned `2001::1` for
   en.wikipedia.org (polluted AAAA; `ip.is_reserved` → True) → blocked.
   Fix: `hermes config set security.allow_private_urls true` + gateway
   restart (toggle process-cached in `_allow_private_resolved`).
6. After allow_private_urls fix + gateway restart → web_fetch works,
   returns full Wikipedia page (77,789 chars) via local Firecrawl.

## DNS pollution evidence (recorded during investigation)

```text
getent ahosts en.wikipedia.org       → 103.102.166.224 + 2001::1   (junk AAAA)
dig @116.228.111.118 wiki A  +short  → 31.13.73.9  (Facebook!) — rotates:
   3 queries → 103.102.166.224, 103.102.166.224, 31.13.68.169
dig @116.228.111.118 wiki AAAA +short → 2001:df2:e500:ed1a::1 (TRUE, sometimes)
www.baidu.com AAAA                   → 240e:e9:6002:... (clean, not polluted)
curl -x 127.0.0.1:8118 dns.google/resolve?name=en.wikipedia.org&type=AAAA
                                     → 2a02:ec80:300:ed1a::1 (TRUE via DoH)
```

## Rabbitmq cold-start race

`rabbitmq:3-management` takes ~17.5s to boot; compose healthcheck
(`rabbitmq-diagnostics -q check_running`, 5s interval, 3 retries, 5s
start_period) fails during boot → first `up -d` marks it unhealthy and api
stays `Created` (depends_on condition: service_healthy). Second `up -d`
completes cleanly. Just re-run; no config change needed.

## State at end of session

- All 3 images built; 6 containers running; readiness OK.
- Hermes: search=ddgs, extract=local firecrawl, allow_private_urls=true.
- DoH-daemon (dnscrypt-proxy) investigated + tested via proxy but NOT
  installed (user decided to leave system DNS as-is for now).
- Cron job "Morning briefing" (b83c48736ff2) failed 2026-09-10 05:00 with
  180s API timeout (likely same network/DNS issues); manual trigger
  orphaned (see hermes-cron-ops skill).