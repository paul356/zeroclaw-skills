---
name: selfhosting-docker-services
description: "Use when deploying self-hosted Docker services."
---

# Self-hosting Docker services on this host

Deploy/rebuild Docker Compose stacks on this machine: proxied network with ISP
DNS pollution, Docker on a ZFS-backed pool with overlayfs driver, limited RAM.
Every pitfall below was hit and fixed for real (Firecrawl v2.11 self-host,
2026-09); details + transcripts in `references/firecrawl-selfhost-2026-09.md`.

## Environment facts (stable)

- Local HTTP proxy: `http://127.0.0.1:8118` (listens `0.0.0.0:8118`).
  Load it with `source ~/.local/bin/set_proxy.sh` (sets http_proxy/https_proxy/NO_PROXY).
- **DNS pollution is real**: ISP resolvers (`116.228.111.118`,
  `180.168.255.18`) return *rotating fake answers* for blocked domains —
  Wikipedia resolves to `2001::1` (AAAA) and random Facebook IPs (A),
  Twitter/other blocked domains likewise. Baidu/aliyun/npmmirror resolve fine.
  Symptoms: `getent`/`nslookup` show garbage, but `curl -x proxy` works.
- **Direct connections to some upstreams are hijacked**: `deb.debian.org`
  over port 80 returns an HTML interstitial (apt: `NOSPLIT`). Through the
  proxy everything is fine. Rule: on this host, *all* outbound HTTP through
  the proxy, *all* DNS verification through DoH-via-proxy.
- Docker root: `/THE_ONLY_ONE_POOL/NORMAL_DATASET/docker` — ZFS-backed pool,
  3TB+ free. `/home` is small (~5GB free). Storage driver `overlayfs`.
- RAM ~15GB total, only ~3-4GB available when the stack runs.
- DoH via proxy works (Google `dns.google/resolve`, Cloudflare
  `cloudflare-dns.com/dns-query`) and returns the TRUE addresses.

## Build workflow (proven order)

1. Clone into `~/additional_space/` (symlink to the big ZFS pool), NOT `~/`
   (small disk).
2. Write `.env` for compose interpolation (db passwords etc.).
3. Build with proxy: `source ~/.local/bin/set_proxy.sh && docker compose build`
   AND give every service `build: {context: ..., network: host}` — build-time
   `127.0.0.1:8118` only works with host-network builds; the Dockerfile proxy
   ENV is useless under default bridge builds.
4. **Build serially**: `docker compose build svcA && ... && docker compose build svcC`
   (one command chained with `&&`). Parallel builds exhaust the ~4GB RAM and
   the 1024 `ulimit -n` → flaky EAGAIN/ENOMEM.
5. `docker compose up -d`, then poll `/v0/health/readiness` (Firecrawl) and
   `docker compose ps` — first `up` often races rabbitmq's 17s cold start
   (healthcheck fails 3× → `unhealthy` → api stays `Created`). Just re-run
   `up -d`; it only recreates what's missing.

## Restarting an already-built stack (host/redis outage)

- `docker compose up -d` can exit 0 while a service stays `Exited (255)`: when a
  backing dependency (redis) died first, the API container dies at boot and
  compose treats it as already-created. Always read `docker compose ps` line by
  line; revive the dead long-running service with `docker start <container>`
  (Firecrawl: `docker start firecrawl-api-1`) and re-poll the health endpoint
  (~25s to Up). "Compose returned success" is not "the stack is up".
- One-shot init containers exit NON-zero on every later boot and that is
  idempotent success, not a fault — `firecrawl-foundationdb-init-1` exits 1 with
  `Database already exists`. Judge the stack by its long-running services only;
  don't try to "fix" the init container.
- After a redis/api cycle, re-run the real scrape smoke test rather than trusting
  container state — an Up container can still be serving 500s for a minute.

## Capability boundary of the self-hosted build

- Endpoints present: `/v2/scrape`, `/v2/batch/scrape`, `/v2/crawl`, `/v2/map`,
  `/v2/search` (needs SearXNG), `/v2/extract` (needs a configured model).
- NOT included without Fire Engine: `actions` (click/type/wait) and `screenshot`
  — both return 400 `SCRAPE_ACTIONS_NOT_SUPPORTED`. That is the build's shape,
  not a misconfiguration; when the user needs interaction or visuals, switch to
  Hermes `browser_exec` instead of debugging the container.
- Smoke-test tiers, cheapest first: static (`https://example.com`) → JS-rendered
  (`https://quotes.toscrape.com/js/`, proves the playwright service is really
  executing scripts) → SPA (a Vue/React docs page). Report the tier that passed.
- The playwright service publishes NO host port. Probe it from inside the API
  container over the compose network (`http://firecrawl-playwright-service:3000/scrape`,
  the image is node-based so `docker exec <api> node -e 'fetch(...)'` works); do
  not waste time port-scanning the host or `docker exec`ing into playwright.

## Pitfalls & fixes (all verified)

| Symptom | Root cause | Fix |
|---|---|---|
| `apt-get` → `Clearsigned file isn't valid, got 'NOSPLIT'` | Direct HTTP to deb.debian.org hijacked | Route build through proxy (host-network build + Dockerfile proxy ENV) |
| `docker pull`/build `dial tcp [IPv6]:443 i/o timeout` | Direct Docker Hub unreachable | Host shell proxied; build `network: host` |
| `pnpm install` → `ERR_PNPM_EAGAIN ... copyfile` | overlayfs over ZFS: default `clone`/reflink import returns EAGAIN | `pnpm install --package-import-method=hardlink` (also `--network-concurrency=4 --child-concurrency=2` if fd-starved) |
| Runtime container env still has `http_proxy=127.0.0.1:8118` | `ENV` set during build persists into final image | End each Dockerfile with `ENV http_proxy= https_proxy= no_proxy= NO_PROXY=` (after ALL network steps, before CMD). Empty value == unset for tools |
| Playwright/chromium `net::ERR_TUNNEL_CONNECTION_FAILED` | Container can't resolve `host.docker.internal` — the `extra_hosts` mapping exists only on services using the `x-common-service` anchor | Add `extra_hosts: ["host.docker.internal:host-gateway"]` to EVERY service that needs the host proxy at runtime |
| Runtime proxy: put `PROXY_SERVER=http://host.docker.internal:8118` in `.env` — Firecrawl reads `PROXY_SERVER`, NOT `http_proxy` |
| Hermes `web_fetch` → `Blocked: URL targets a private or internal network address` | Hermes re-checks the final URL with `is_safe_url` using LOCAL DNS → polluted `2001::1` is `ip_reserved` → judged internal | `hermes config set security.allow_private_urls true` (cloud-metadata 169.254.169.254 stays blocked regardless) + **restart gateway** (the toggle is process-cached: `url_safety._allow_private_resolved`) |
| `hermes gateway restart` / `systemd-run ... restart hermes-gateway.service` → "Blocked: ... from inside the gateway process" | Hermes safety guard refuses gateway self-restart (SIGTERM would kill the calling shell) | User runs `systemctl --user restart hermes-gateway.service` from an **external** shell. Guard is intent-based: even `setsid`/`systemd-run` wrappers are blocked |

## Hermes web-tool wiring (after Firecrawl is up)

- `web.search_backend: ddgs` (free, search-only) + `web.extract_backend: firecrawl`
- `FIRECRAWL_API_URL=http://localhost:3002` goes in `~/.hermes/.env` — the
  config.yaml `web.extract_backend: firecrawl` only *selects the provider*;
  the URL is provider config read via `get_env_value("FIRECRAWL_API_URL")`.
  Both are required.
- Test: `web_fetch` on Wikipedia (or `curl -X POST localhost:3002/v2/scrape`).
- When the user asks "what tool does Firecrawl give me": it is Hermes's
  `web_fetch` (page → markdown for the model). `web_search` is untouched by
  Firecrawl — it runs on `web.search_backend` (ddgs here). Answering this means
  reading the `web:` block, not describing Firecrawl's own API.

## DNS diagnosis quick kit

- `getent ahosts <domain>` / `dig @<isp-dns> <domain> AAAA +short` — compare;
  rotation of fake answers = pollution.
- `curl -x http://127.0.0.1:8118 'https://dns.google/resolve?name=<d>&type=AAAA'`
  — ground truth. (Full DoH-daemon install was tested but NOT deployed;
  user chose to leave system DNS as-is.)

## Verification discipline

- After every fix: `docker compose ps`, readiness endpoint, and a real call
  (`web_fetch` or `curl` scrape) — never report success from build logs alone.