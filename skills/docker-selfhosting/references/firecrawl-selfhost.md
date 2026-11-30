# Firecrawl v2.11.162 Self-Host — Session Detail (2026-09)

Reference for self-hosting Firecrawl on a host with a local HTTP proxy and ZFS-backed docker storage.
Source: docs.firecrawl.dev/contributing/self-host + verified fixes from a real deployment.

## Deployment layout used
- Repo: `~/additional_space/firecrawl` (symlink `~/additional_space -> /THE_ONLY_ONE_POOL/NORMAL_DATASET/user1` — big 4.5T pool; `$HOME` was too tight at ~5G free)
- Clone: `git clone --depth 1 --branch v2.11.162 https://github.com/firecrawl/firecrawl.git`
- `.env` (minimal, official quickstart vars only):
```
USE_DB_AUTHENTICATION=false
POSTGRES_USER=postgres
POSTGRES_PASSWORD=<32+ char password>
POSTGRES_DB=postgres
PROXY_SERVER=http://host.docker.internal:8118   # runtime proxy (Firecrawl-native var)
PROXY_USERNAME=
PROXY_PASSWORD=
```
- Do NOT put `http_proxy`/`https_proxy`/`NO_PROXY` in `.env` during build — they confused compose; proxy for BUILD goes in the Dockerfiles (see below).

## docker-compose.yaml edits (3 build blocks → host network)
Compose `extra_hosts` only apply at RUNTIME, not build. To let RUN steps reach the host proxy at `127.0.0.1:8118`, each local `build:` must become host-network:
```yaml
build:
  context: apps/api
  network: host
```
Same for `apps/playwright-service-ts` and `apps/nuq-postgres`.

## Dockerfile edits (3 Dockerfiles)
Pattern for each stage that hits the network:
```dockerfile
ARG http_proxy=http://127.0.0.1:8118
ARG https_proxy=http://127.0.0.1:8118
ARG no_proxy=*.feishu.cn,*.aliyuncs.com,*.aliyun.com,*.deepseek.com,*.eastmoney.com,*.npmmirror.com,localhost,127.0.0.1
ENV http_proxy=$http_proxy
ENV https_proxy=$https_proxy
ENV no_proxy=$no_proxy
ENV NO_PROXY=$no_proxy
```
- `apps/api/Dockerfile`: add block after `FROM node:22-slim AS base` AND after `FROM golang:1.24 AS go-build` (ARG does not cross stages; must redeclare).
- `apps/playwright-service-ts/Dockerfile`: add block right after the base ENV lines (single stage).
- `apps/nuq-postgres/Dockerfile`: add block after `FROM postgres:${PG_MAJOR}`.

### pnpm EAGAIN fix (critical)
`pnpm install` fails with `ERR_PNPM_EAGAIN ... copyfile ... EAGAIN: resource temporarily unavailable` on overlayfs-over-ZFS (docker storage driver `overlayfs`, backing store ZFS). Lowering concurrency does NOT help. Fix — add import method flag to EVERY `pnpm install`:
```
pnpm install --frozen-lockfile --package-import-method=hardlink --network-concurrency=4 --child-concurrency=2
```
Verified: default (clone/reflink) fails ~70% through; `--package-import-method=hardlink` finishes in seconds.

### Strip proxy ENV before CMD (final images must be clean)
At runtime the container is on the bridge network, so `127.0.0.1:8118` points at the container itself — proxy ENV in the final image is stale garbage. After ALL network RUNs and just before `CMD`, add:
```dockerfile
ENV http_proxy=
ENV https_proxy=
ENV no_proxy=
ENV NO_PROXY=
```

## Verified diagnostic commands
- Proxy reaches apt source: `curl -s -x http://127.0.0.1:8118 http://deb.debian.org/debian/dists/bookworm/Release | head -c 150` (expect `Origin: Debian`; without proxy you may get an HTML block page → that's the NOSPLIT cause)
- Proxy reaches Docker Hub auth: `curl -s -x http://127.0.0.1:8118 -o /dev/null -w "%{http_code}" https://auth.docker.io/token` (expect 200)
- Container → host proxy (after adding `--add-host host.docker.internal:host-gateway`): `docker run --rm --add-host host.docker.internal:host-gateway busybox wget -q -O - --timeout 10 http://host.docker.internal:8118/` — a 400 from the proxy is actually a SUCCESS (proves connectivity; the proxy rejects the bare wget request, which is fine).

## Verification after build
- `docker inspect <image> | grep -iE "http_proxy|https_proxy|NO_PROXY"` → expect only empty-string values (or nothing).
- Readiness: `curl -s --max-time 5 http://localhost:3002/v0/health/readiness` → `{"status":"ok"}`
- Smoke: 
```bash
curl -s -X POST http://localhost:3002/v2/scrape -H 'Content-Type: application/json' \
  -d '{"url":"https://example.com","formats":["markdown"],"timeout":60000}'
```
→ expect `"success": true` with markdown.

## Runtime networking gotcha (playwright-service)
The `x-common-service` YAML anchor carries `extra_hosts: ["host.docker.internal:host-gateway"]` for the **api** service. **playwright-service is defined standalone and does NOT inherit the anchor** — without an explicit `extra_hosts` on it, `host.docker.internal` fails to resolve inside that container. Symptom in `docker logs firecrawl-playwright-service-1`:
```
Scrape error: page.goto: net::ERR_TUNNEL_CONNECTION_FAILED
```
(root cause: `PROXY_SERVER=http://host.docker.internal:8118` unresolvable → tunnel fails). Fix:
```yaml
playwright-service:
  extra_hosts:
    - "host.docker.internal:host-gateway"
```
then `docker compose up -d playwright-service` (recreate, no rebuild). Verify: `docker exec firecrawl-playwright-service-1 sh -c 'getent hosts host.docker.internal'` → `172.17.0.1 host.docker.internal`.

## Running & verifying
- First `docker compose up -d` may fail with `dependency failed to start: ... rabbitmq ... unhealthy` (healthcheck start_period too short vs ~17s cold boot). Re-run `docker compose up -d` — second pass succeeds.
- Check what is actually plugged in before chasing errors: `docker compose ps`, `docker logs firecrawl-api-1 | grep -i "NUQ"` (expect `NUQ PostgreSQL connection configured`; foundationdb is standby when `NUQ_BACKEND` unset).
- SSRF: self-hosted Firecrawl blocks public URLs with `Blocked: URL targets a private or internal network address` (seen on Wikipedia) even though host-proxy curl returns 200. Appears to be pre-scrape IP validation; workaround not yet found — verify scrape-ability via direct `POST /v2/scrape` per-target.

## Hermes web backend wiring (after Firecrawl is up)
Hermes reads `web.backend` / `web.search_backend` / `web.extract_backend` from `~/.hermes/config.yaml`. DuckDuckGo (`ddgs` plugin, free, no key) is SEARCH-ONLY; extract needs a full provider. Point Hermes at the self-host:
- Set `FIRECRAWL_API_URL=http://localhost:3002` (self-hosted; API key may stay blank per provider.py)
- `hermes config set web.backend firecrawl` (+ search/extract overrides as needed)
- Toolset changes take effect on `/reset` (new session).

**config.yaml vs .env split (verified in provider.py, `_get_direct_firecrawl_config`)**: `web.extract_backend: firecrawl` in config.yaml ONLY selects the provider plugin (a string identifier). The actual endpoint comes from the `FIRECRAWL_API_URL` **environment variable** (read via `get_env_value`); if neither `FIRECRAWL_API_KEY` nor `FIRECRAWL_API_URL` is set, the tool errors "Web tools are not configured. Set FIRECRAWL_API_URL for a self-hosted Firecrawl instance." So both are required: config.yaml picks the provider, `.env` ( `~/.hermes/.env`) supplies the URL. Sane split: `web.search_backend: ddgs` (free) + `web.extract_backend: firecrawl` (self-host).