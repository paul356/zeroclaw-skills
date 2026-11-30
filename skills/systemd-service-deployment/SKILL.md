---
name: systemd-service-deployment
description: Use when deploying a service to a host with systemd.
---

# systemd deployment of a single-host service

For "run this app as a service on one machine, reachable on a port": uvicorn/
gunicorn, a Node server, or an internal console UI. Covers the no-root case,
which is the common one on borrowed or shared boxes.

## 1. Decide root vs user unit before writing any file

```bash
id -u; sudo -n true 2>&1 | head -1        # "a password is required" = no root
loginctl show-user "$(id -un)" -p Linger  # Linger=yes needed for user units to survive logout
systemctl --user is-system-running
```

- No usable root → **user unit** in `~/.config/systemd/user/`, managed with
  `systemctl --user`, and `Linger=yes` is mandatory or the service dies at
  logout. Ask for `sudo loginctl enable-linger <user>` once; if Linger is
  already `yes`, nothing else is needed.
- Ship the unit as a **template with placeholders** (`@APP_DIR@`,
  `@VENV_PYTHON@`) plus an install script that substitutes real paths. Do not
  let the script derive `APP_DIR` from `$(pwd)`: a drill run from a throwaway
  worktree bakes that path in, and the manual then describes an install that
  does not exist on the box. A drill in a temp worktree is fine — what is not
  fine is leaving it installed: `systemctl --user show -p WorkingDirectory --value <unit>`
  must end up on the long-lived checkout. Sequence after the branch merges:
  `git pull` in the main checkout → re-run `install.sh` → `daemon-reload` +
  `restart` → re-probe `/healthz`, `/readyz`, UI path, and the working directory —
  **before** deleting the worktree, otherwise the unit keeps pointing at a
  directory that no longer exists and only dies at the next restart.
- `is-system-running` returning `degraded` is not a blocker — it means some
  unrelated unit failed. Check the unit you care about
  (`systemctl --user is-active <unit>`) instead of stopping to fix the manager.

## 2. Pick the port from the box, not from habit

```bash
ss -ltnH | awk '{print $4}' | awk -F: '{print $NF}' | sort -n | uniq | tail -20
```

8080 is almost always taken. Bind `0.0.0.0:<port>` for intranet access, and
say in the doc how to narrow it to one NIC IP. Put the port and path in one
place in the manual so the health-check examples cannot drift from the unit.

## 3. Unit shape that survives unprivileged start

```ini
[Unit]
Description=<service>
After=network-online.target

[Service]
Type=simple
WorkingDirectory=@APP_DIR@
EnvironmentFile=%h/<svc>/<svc>.env
ExecStart=@VENV_PYTHON@ -m uvicorn app.main:app --host 0.0.0.0 --port <port>
Restart=on-failure
RestartSec=3

# 不加沙箱块。user unit 上 PrivateTmp/ProtectSystem/ProtectHome/ReadWritePaths
# 全部静默无效（机制见下），写了只会制造「已加固」的假象。
```

Pitfalls that cost a restart loop:

- **Mount-namespace 类加固在 user unit 上静默失效。** `PrivateTmp` /
  `ProtectSystem` / `ProtectHome` / `ReadWritePaths` 都靠给服务建 mount namespace
  再重挂载；`systemd --user` 没 `CAP_SYS_ADMIN`，建不出来就跳过，unit 里写得再漂亮也
  没生效。验证要两步：`readlink /proc/$(systemctl --user show -p MainPID --value <unit>)/ns/mnt`
  与 `readlink /proc/self/ns/mnt` **相同** = 没建 namespace；`systemctl --user show
  <unit> -p PrivateTmp -p ProtectHome` 只反映配置文件，不算证据。同一族的
  `ProtectKernelModules=yes` 会在 spawn 阶段直接失败（`status=218/CAPABILITIES`）。
  探针脚本见 `references/probing-deployment-claims.md`。
- 所以默认 unit 只写运行必需的几行（`WorkingDirectory`、`EnvironmentFile`、
  `ExecStart`、`Restart=on-failure`、`RestartSec`、`TimeoutStopSec`、`WantedBy`）。
  用户说「简单部署」时，加固项、`StandardOutput/StandardError`、root-unit 差异注释一
  并删掉，不要留下「注释里解释为什么没用」的段落。
- 真要隔离：改 root 级 system unit 或容器，并用
  `systemd-run --user -p ProtectHome=read-only … touch <保护目录外的路径>` 先证明；
  探针能写成功就说明防护没生效。数据目录在 `/home` 下时 `ProtectHome=read-only` 会连
  自己的数据一起锁死，必须配 `ReadWritePaths=`，且目录要已存在。
- 删掉 `UMask` 后文件权限不能失守：env 文件、备份产物用 `chmod 600`、数据/备份目录
  `chmod 700` 显式设置，并在测试里断言 mode。
- `EnvironmentFile` must be absolute (`%h` is fine) and mode 600; the service
  inherits no shell env, so a `.env` in the repo will not be read.
- **仓库里的默认值对已部署实例零生效。** `EnvironmentFile` 里显式写了同名键时，配置层永远读到 env 的值，代码里的新默认值只是文档：合并、重启、探针全绿，行为一点没变，且没有任何报错——这是「改了没反应」最常见的原因。改默认值的 PR 必须带一条运维动作：先列出被显式覆盖的键（**只打印键名，不打印值**：`grep -o '^APP_[A-Z_]*=' <env 文件>`），再逐个改成新值或删键后 `restart`。任务书里不要写「重启即可生效」。
- **重启会把积压的迁移一次性应用。** 迁移执行器若无版本表（每次启动按文件名重跑全部 SQL），服努停了几个 PR 再重启，等于同时上线多个 schema 变更；先把库导到备份文件（`chmod 600`）、列出本次会应用的迁移、再重启，并在重启后核一遍 `pg_constraint`/列定义而不是只看 `is-active`。
- **Never `source` the env file just to read one value.** In bash a line whose
  value carries unquoted shell metacharacters is parsed as a command and the
  "command not found" message echoes the line verbatim — the secret lands in
  your terminal or log output. Take a single key with
  `awk -F= '$1=="NAME"{print $2}' file` (or read the file inside the process),
  leave `EnvironmentFile=` as the only consumer of the whole file, and tell the
  user to rotate the key after any accidental echo.
- Python entrypoints that import `from app...` need the app dir on the path:
  set `Environment=PYTHONPATH=@APP_DIR@` rather than relying on cwd.

## 4. Split liveness from readiness

Keep `/healthz` dependency-free (process is up) and add `/readyz` that
actually touches DB and storage. Then the systemd `Restart` policy can key
off liveness while a load balancer or the operator keys off readiness. If the
readiness path must be fetchable unauthenticated, put it in the middleware's
exempt list explicitly and say so in the manual.

Startup self-check (fail fast, print no secrets): settings load, DB connect,
storage dir writable + free space, expected migration tables present, API-key
**presence as a boolean**, and — when a source DB is also configured — that
the two DSNs point at different database names. Sanitize exception text
before logging: driver errors quote the DSN.

## 5. Backup, restore, rotation

- Restore always targets a **scratch database name**, never the live one;
  refuse (non-zero exit) if the target already has tables. A drill that can
  overwrite production is a defect, not a convenience.
- Host without `psql`/`pg_dump` clients, containerized DB: run the dump inside
  the container and stream out — `docker exec <pg> pg_dump -U <u> -d <db> | gzip > f.sql.gz`
  — then `chmod 600`. Restore with `docker exec -i <pg> psql -U <u> -d <scratch>`.
- **When the dump runs through `docker exec`, the DSN is only a source of the db
  name — its host/port/socket are never used.** A guard that merely checks
  "dbname matches" and "host looks local" then reports success for
  `127.0.0.1:9999` (nothing listening) or a socket path that does not exist on
  the host, while really dumping the container's own 5432 — a false success and
  possibly a backup of the wrong source. Require the DSN's `(host, port)` to
  equal the container's published endpoint (missing port → fill it from that
  endpoint, never treat as "any port"), and fail closed (`exit 2` with reason)
  on socket / `service=` / `passfile=` / `options=` forms that cannot be proven
  to address the same instance. Reproduce all three before trusting the script:

  ```bash
  CONSOLE_DATABASE_URL=postgresql://u:p@127.0.0.1:9999/<db> ./backup.sh; echo rc=$?   # want rc!=0
  CONSOLE_DATABASE_URL='postgresql://u:p@/<db>?host=/var/run/postgresql' ./backup.sh   # want rc!=0
  CONSOLE_DATABASE_URL=postgresql://u:p@127.0.0.1:<published>/<db> ./backup.sh; echo rc=$?  # want rc=0
  ```

  Keep the example `*.env.example` port equal to the published port (5432 in the
  sample vs 5433 published is how users end up in the case above), and assert
  that equality in a test.
- Verify a restore by counting tables and a few row counts on both sides, not
  by "psql exited 0".
- Token rotation script: generate, write env file atomically (temp + rename,
  mode 600), restart the unit, probe readiness, print only a masked suffix.
  Then prove the old token returns 401 — a rotation nobody tested is a guess.
- **断言里不能出现字面量掩码。** 为不让 token 进 `ps`/日志而写
  `curl -H "Authorization: Bearer ***"` 时，`***` 是字面量：请求永远 401，于是
  「旧 token 已被拒」永远通过，哪怕旧 token 照旧有效。既不进 argv 又要真验证，用
  header 文件（curl 7.55+）：

  ```bash
  umask 077; hdr=$(mktemp)
  printf 'Authorization: Bearer %s\n' "$OLD_TOKEN" > "$hdr"
  curl -s -o /dev/null -w '%{http_code}' -H @"$hdr" "$BASE/api/me"   # 必须是 401
  rm -f "$hdr"
  ```

  按 URL 打桩的 curl 替身看不到 header，这类空转断言不会被测出来：替身要断言收到的
  header 内容，并加一条「换回字面量 `***`」的变异必须变红。

## 6. Prove it, and prove the logs are clean

Drill, in this order: install → start → `is-active` → `/healthz` → `/readyz`
→ UI path → wrong token 401 → stop/start again → backup → restore to scratch
→ row-count compare → rotate token → old token 401 → secret scan of the
journal:

```bash
journalctl --user -u <unit> -n 400 --no-pager | grep -cE 'postgresql://|Bearer |sk-[A-Za-z0-9]'   # must be 0
```

Record the commands and their real output in the ops doc; a manual with no
run attached is unverified. Then hand the doc plus worktree to an independent
verifier — the drill numbers are a claim until someone re-runs them.

## 7. Docs layout

`docs/ops/<service>-deploy.md` — operator manual: prerequisites, paths, port,
install, first-run migration, probes, backup/restore, rotation, upgrade/rollback,
troubleshooting table. Target ~250 lines; past ~300 lines for a single-service
deploy it is bloat — cut background rationale and sections that re-explain each
other, not the commands.

`docs/ops/<service>-deploy-drill.md` — what was actually executed, on which host,
with masked values: real numbers (file sizes, exit codes, table and row counts,
HTTP codes), the mutations proven red, and each artifact attributed to the commit
it landed in.

Hardening-era leftovers to delete when the user asks for the simple deploy:
sandbox sections, root-unit / container comparisons, `systemd-run` namespace
experiments. One sentence saying real isolation needs a root unit or a container
is enough.

Before finalizing, check the manual does not describe an install that will not
exist on the box: `grep -rn "$(basename "$(pwd)")" docs/ops/ deploy/` — a
temporary worktree path in the manual's copy-paste block dies with the worktree.
A drill record may name the worktree it ran in; the manual may not.

Keep secrets out of both: placeholders in `*.env.example`, masked suffixes in the
drill.
