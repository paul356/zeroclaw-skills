# 读写角色分离：活库审计探针

适用：PR 声称「用户端角色不得写内容表」「生产/用户档位隔离」「只读账号」。结论必须是「某张表上这个角色的这个动作，实测结果」，不是「SQL 里有 REVOKE」。

## 1. 起一次性库，跑真实迁移

```bash
docker run -d --rm --name atg-rv$RANDOM -p 5545:5432 -e POSTGRES_PASSWORD=<临时> pgvector/pgvector:pg16
until docker exec <cid> pg_isready -U postgres >/dev/null 2>&1; do sleep 1; done
# 建业务库 + 角色前提（迁移脚本自己会建表）
docker exec -i <cid> psql -U postgres -c 'CREATE DATABASE audit'
DATABASE_URL='postgresql+psycopg://postgres:<临时>@127.0.0.1:5545/audit' python migrations/run.py
```

- 迁移必须是**生产同一条执行器**，不要手抄 DDL：手抄会漏掉后加的迁移，而漏表正是本类审计最常见的 P1。
- 临时口令用 env 传入，不进 argv、不进 `psql` 命令行（`docker exec -e PGPASSWORD=...`），否则 `/proc` 与 shell history 都是泄漏面。

## 2. 对象清单从迁移抽，不从守卫抽

```bash
grep -hoP 'CREATE TABLE (IF NOT EXISTS )?\K\w+' backend/migrations/*.sql | sort -u
```

得到 `content_tables`（讲解/事实/中心/脚本/音频等）与 `user_tables`（用户、历史、收藏、留档）。两张清单都写进报告；守卫脚本里出现的表名只作为对照，不作为事实来源。

## 3. 权限矩阵探针（不实际写数据也能定性）

```sql
SELECT c.relname,
       has_table_privilege('app_reader', c.oid, 'SELECT') AS sel,
       has_table_privilege('app_reader', c.oid, 'INSERT') AS ins,
       has_table_privilege('app_reader', c.oid, 'UPDATE') AS upd,
       has_table_privilege('app_reader', c.oid, 'DELETE') AS del,
       has_table_privilege('app_reader', c.oid, 'TRUNCATE') AS tr
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public' AND c.relkind='r' ORDER BY 1;
```

`has_table_privilege` 只看 ACL，不受行级策略干扰，适合做全表矩阵；但**被判据作为验收的那几条还要真写一次**（默认权限、SECURITY DEFINER、触发器都可能改变实际结果）：

```sql
BEGIN;
INSERT INTO <content_table> DEFAULT VALUES;  -- 期望：ERROR: permission denied
ROLLBACK;
BEGIN;
INSERT INTO <user_table> (id) VALUES (gen_random_uuid());  -- 期望：成功
ROLLBACK;
```

每条都在 `BEGIN/ROLLBACK` 里跑，探针不污染库；期望失败的那条要断言 SQLSTATE `42501`，不要只断言「报错」——列顺序/非空约束也会报错，看起来一样。

## 4. 三个必做变异（证明测试真的在守）

| 变异 | 必须观察到 |
|---|---|
| 删掉某张内容表的 `REVOKE INSERT`（或补一条 `GRANT INSERT`） | 矩阵里该表 `ins=t`，验收测试红 |
| 从 `GRANT SELECT` 清单删一张表 | 用户端读该表失败（矩阵 `sel=f`；有读取路径的测试红） |
| 把启动自证的条件取反（`if not has_priv` → `if has_priv`） | 自证测试必须红；仍绿说明测试没锁 SQL 语义，只锁了「函数被调用」 |

变异后恢复并核 `git status --porcelain` 为空；留在工作树的变异就是下一手提交的后门。

## 5. 报告形状

```
拒绝面：<n> 张内容表 × INSERT/UPDATE/DELETE/TRUNCATE → 全部 42501（实测，非推断）
允许面：<m> 张用户表 → INSERT/UPDATE/DELETE 成功（否则登录/收藏/留档会 500）
SELECT：内容表 + 用户表 均可读；序列 USAGE 存在（否则 INSERT 拿不到 nextval）
默认权限：ALTER DEFAULT PRIVILEGES 后新建表 → 只读（造一张临时表实测，验完 DROP）
缺口：<漏授权的表/动作> → P1/P2 分级
```

「拒绝面全绿 + 允许面未验」是最危险的报告形状：它同时能通过 CI 和把产品打死。
