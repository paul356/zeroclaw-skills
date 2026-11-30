# 独立库 / 双 DSN 隔离守卫

适用：新系统声明「独立数据库」，或任何「写库的一侧不许碰另一个运行的库」的场景。隔离写在文档里没用，要落成启动期与迁移期的双向校验。

## 一、配置只有一个来源，不留回落

- 专用连接串只认自己的环境变量（如 `CONSOLE_DATABASE_URL`），**删掉任何回落到共享 `DATABASE_URL` / 仓库根 `.env` 的分支**。回落的危害不是「配错报错」，而是「没配也安静连上生产讲解库并建表」。pydantic 的 `AliasChoices("X", "Y")` 就是这种回落，改成单值 `validation_alias`，缺失即抛错。
- 回落点通常不止一处：`config.py`、`migrations/run.py`、`tests/conftest.py` 各有一份，三处同删同验；漏掉迁移脚本，DDL 会在应用拒绝启动之前先落进别人的库。

## 二、身份比较要规范化，否则守卫可绕过

启动自检「两个 DSN 是否同库」若按字符串比，下面每种写法都能绕过：

- 驱动后缀差异：`postgresql+psycopg://` vs `postgresql://`
- 省略默认端口：`host:5432/db` vs `host/db`
- 回环别名：`localhost` vs `127.0.0.1` vs `::1` vs `127.0.0.2`（整个 `127.0.0.0/8`）
- query 参数：`?sslmode=require`

做法：解析成结构化字段再比——主机名小写去尾点、`ipaddress` 判回环后统一成同一标识、必要时 `getaddrinfo` 取地址集合求交（名字不同但解析到同一地址也算同库）、端口缺省补 5432、**忽略凭据**。只比「库名 + 规范化主机 + 端口」。

**query 不能整体忽略：libpq 会用它覆盖 authority**。`?host=127.0.0.1&port=5433&dbname=other` 与 `host:5433/other` 指向同一物理库，只比 authority 会判成「不同库」而放行——实测同一条 CLI 因此把锚点写进了本库。做法：先从 URL 解析出 authority，再**把 query 里的 `host`/`hostaddr`/`port`/`dbname` 覆盖上去**，然后才做规范化比较；两侧都要套同一套覆盖逻辑（应用自检、迁移 runner、同步脚本共用同一个 `dsn_identity()`，别各写一份）。

**静态判不出落点的形态一律 fail-closed（视为同库、拒绝执行）**，不要猜：`service=`（走 pg_service.conf）、`hostaddr=`、逗号分隔的多 host（含任一失败回退）、以及 ssh/unix-socket 路径。理由：这些写法下「串不同但连到同一台」是常态，误判放行的代价是往生产讲解库写 DDL；误判拦截只让人改一行连接串。

## 三、迁移脚本与应用同闸

- 迁移 runner 复用同一个 `same_database()`：默认同库即 exit 2；逃生阀（`--allow-shared-db`）只在 `--help` 注明「本地一次性验证」，不进 CI、不写进运维文档。
- 验收实测：`--db-url=$DATABASE_URL` 指向对方库 → 非 0 退出且目标库没有新表；scratch 库上 `up → up → down → up` 可重复。

## 四、配置错误不许把密码打进 traceback

- pydantic 校验失败会把整个输入 dict 渲染进 `input_value`，DSN 里的口令原样出现在日志、PR 评论与 CI 输出。**配置错误用 `ConfigurationError(RuntimeError)`，不要用 `ValueError`**——pydantic 不包装非 `ValueError`，渲染里就没有 `input_value`。
- 验证不看眼睛看计数：构造非法配置触发报错，`grep -c '<口令>' <log>` 必须为 0（工具输出里的 `***` 是运行时打码，不代表文件内容）。
- 测试侧同样 fail-fast：`env -u CONSOLE_DATABASE_URL` 跑收集必须直接报错，不许静默回落跑到别的库上出一片绿。

## 五、变异自证（每条都要能红）

| 变异 | 期望 |
|---|---|
| 把读取别名改回共享变量 | 收集期即报「未配置」，不是跑到一半才连错库 |
| 删掉同库自检 | 等价写法三组（同串 / `+psycopg` 后缀 / query 顺序）全部变红 |
| 身份比较算上凭据或 query | 那三组重新变成「不同库」而放行 → 变红 |
| 停掉回环归一 | `localhost` ↔ `127.0.0.1` 被当成两个库 → 变红 |
| `_query_value()` 恒返回 `None`（不看 query 覆盖） | `?host=…&port=…`、`?dbname=…`、`service=` 三组用例变红 |
| 把 `service=` / 多 host 从 fail-closed 改成放行 | 该组「视为同库」用例变红 |
| 迁移脚本改用共享变量 | 迁移测试失败且目标库没有新表 |
