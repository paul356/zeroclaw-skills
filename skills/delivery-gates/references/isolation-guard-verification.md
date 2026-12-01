# 隔离守卫的验收：两个连接串「是不是同一个库」

适用的交付形态：生产系统与既有系统分库、只读副本与主库分离、迁移脚本禁止打到源库——凡是代码里有一句 `same_database(a, b)` 或 `assert not points_to(source)` 的地方。

这类守卫的失败模式是 **fail-open**：比较器只认得连接串的一种写法，另一种写法合法但被判定为「不同」，守卫放行，副作用真的写进不该写的库，而所有单测都绿。

## 驱动认可的「同一目标」有多种写法

比较器必须把下列写法归一到同一个身份，否则每漏一种就是一个绕过口：

| 写法 | 为什么会被漏 | 归一方式 |
|---|---|---|
| `?host=…&port=…`、`?dbname=…` | 只比较 authority（`//user@host:port/db`），忽略 query | 把 query 里的 host/hostaddr/port/dbname 合进有效目标；冲突以 query 为准（驱动就以此为准） |
| `0.0.0.0`、`::` | 未指定地址被当成普通 IP，与 `127.0.0.1` 判为不同 | 未指定地址视为本机（回环集合） |
| conninfo 串 `host=x hostaddr=127.0.0.1` | URL 路径认 `hostaddr`，conninfo 路径只取 `host` | 统一 `hostaddr or host`；两条解析路径必须共用同一段归一 |
| 空 host（`postgresql:///db`）、`host=/var/run/postgresql` | 空 host 与 socket 目录是最常见的本地写法，被判成「远端未知」 | 空 host 与 socket 目录都视为本机；`/var/run` 与 `/run` 按真实目录归一 |
| `[::ffff:192.168.71.5]`、`::ffff:c0a8:4705`（IPv4-mapped IPv6） | 只对 mapped 的**回环/未指定**做回退，mapped 的普通地址仍按十六进制串比较，与点分写法判为不同 → 真实写进同一库 | 任何 IPv4-mapped 地址先取 `ipv4_mapped` 再判；mapped 的回环/未指定仍归本机 |
| 两个不同的 socket 目录、指向同一目录的符号链接、`/var/run` vs `/run` | 「凡是 socket 路径就同库」把两个真实不同的实例判成同一个（fail-closed 但错，用户永远没法让它们分开）；不做 `realpath` 时符号链接又判成不同 | 按 `realpath` 后的目录比较；只有「默认 socket 对命名 socket」这类无法静态确定的组合才 fail-closed |
| `service=`、多 host 逗号列表、空 `dbname=` | 身份无法静态确定 | **fail-closed：判为同一个库并拒绝**，理由写进报错 |

原则：**拿不准就判「相同」。** 拒绝一次错误配置的代价是让人看到一条清楚的报错；放行一次则是一次跨库写入。报错文案要带上判定依据（host 类别、port、dbname），不要只说「配置非法」。

## 一次性收口：把写法空间列全，不要按轮修被点名的那一种

这类守卫的每一轮复审都会再找出「同一个目标的下一种写法」，如果按轮只修被点名的那一条，会连烧三四轮，每轮都带着「上次那几种已关闭」的漂亮结论。做法是**在修第一轮之前就把写法空间从解析器语义里列全**（上表 + 驱动文档里 host/hostaddr/port/dbname/service/PGSERVICE/socket 的取值形态），写成表驱动用例：同一行的多种写法两两 `same=True`，跨行 `same=False`。

写用例时按「同一物理目标」而不是「同一字符串」分組，每组至少两种写法：点分 ↔ mapped、`0.0.0.0` ↔ `127.0.0.1`、`::` ↔ `[::1]`、authority ↔ query、conninfo ↔ URL、`/var/run/postgresql` ↔ `/run/postgresql` ↔ `postgresql:///db`、符号链接 ↔ 真目录。一条映射错了，同组的两条用例都会红。

任务书里要求 reviewer 每轮**新造一种作者未覆盖的写法**去试，并把结果写进评论；活下来的写法就是下一轮的 P0，不要等它自己发现。

父进程自查用不起库的快速探针，十几行就够，比复跑上百条用例快得多：

```bash
cd <app_dir> && ../.venv/bin/python - <<'PY'
from app.dsn import same_database
same = [("postgresql://u:p@[::ffff:192.168.71.5]:5433/d", "postgresql://u:p@192.168.71.5:5433/d"),
        ("postgresql:///d", "postgresql://localhost/d"), ...]
diff = [("postgresql://u:p@10.1.2.3:5433/d", "postgresql://u:p@127.0.0.1:5433/d"), ...]
for a, b in same: assert same_database(a, b), (a, b, "应判同库却放行")
for a, b in diff: assert not same_database(a, b), (a, b, "应判不同库却误拒")
print("ok", len(same), len(diff))
PY
```

两头都要断言：只验「该拒的拒了」会把「守卫恒拒」当成功，只验「该放的放了」则是本轮要防的 fail-open。

## 证明方式：真跑一次 CLI，看它写没写进去

单测只证明比较函数对自己的输入返回了什么；它证明不了「守卫挡在副作用的正确位置」。验收按三步：

1. 建一次性库（独立名，如 `<prefix>_scratch`），按生产迁移建出被写的那张表；
2. 用**两种写法指向同一个库**跑真实入口（同步脚本、迁移 runner、启动自检各一次），断言 `rc != 0` **且**目标行数未变；
3. 反过来用真正不同的库跑一次，必须 `rc == 0` 且确实写入——只测拒绝、不测放行，会把「守卫恒拒绝」当成功。

写完立刻 `DROP DATABASE`，并在交付里报「临时库已删、`pg_database` 无残留」。

同一守卫常被多处复用（启动自检、迁移 runner、同步脚本）。任一处重新实现解析就等于没修，验收要 `grep -c` 比较函数的调用点，确认每个入口都走同一份。

## 变异清单（每条都必须变红）

- 关掉 query 解析 → 一条 query 用例红；
- 关掉未指定地址归一 → `0.0.0.0` 用例红；
- conninfo 改回只取 `host` → hostaddr 用例红；
- mapped 地址只对回环/未指定回退 → mapped 远程用例（点分写法与压缩十六进制写法两条）红；
- mapped 地址直接 `str()` 不做 `ipv4_mapped` → mapped 双向、mapped 回环、mapped 未指定一起红；
- socket 比较改回「任意两个 socket 目录都同库」→ 「不同 realpath 判不同库」那条红；
- socket 比较不用 `realpath` 结果 → 符号链接/`/var/run`↔`/run` 用例红；
- 关掉 socket/空 host 归一 → 三条本地写法用例红；
- 把「拿不准 → 相同」改成「拿不准 → 不同」→ fail-closed 用例红。

变异后必须 `git status --porcelain` 为空；守卫类仓库里留在工作树的变异代码，下一次提交就是线上后门。

## 脚本的传输层不是 DSN 时：端点必须与真实数据源比对

运维脚本（备份、恢复、导出）最常见的写法是「从 `CONSOLE_DATABASE_URL` 取库名，然后 `docker exec <container> pg_dump -d <db>`」。这时 DSN 的 host/port/socket **一个都没被使用**，却仍被拿去做「这是不是本机库」的检查——于是：

```bash
# DSN 指向 9999（根本没监听）、或 host=/var/run/postgresql（宿主无此 socket）
CONSOLE_DATABASE_URL=postgresql://u:p@127.0.0.1:9999/console ./backup.sh   # rc=0，dump 成功
```

假成功的机制是双重的：校验只认库名与「host 是否属于本机」，而实际读取走的是容器内的 5432。后果不是报错，是**一份看起来成功、来源未经证明的备份**，以及与应用侧 `dsn.py`「端口不同即不同库」的语义打架。

三条做法：

1. **比端点，不比库名。** 允许备份的前提是 DSN 的 `(host, port)` 与目标数据源的实际端点逐项相等（容器发布端口从 `docker port <container> 5432/tcp` 或 compose 的 `ports:` 取，写进脚本常量或 env），端口缺省值（不写 port）要显式按该数据源的端口补齐后再比，不能当成「任意端口」。
2. **socket 与无法静态确定的端点一律 fail-closed。** `host=/var/run/postgresql`、`service=`、`passfile=`、`options=` 这类写法在宿主侧无法证明指向同一实例，直接 `exit 2` 并给出原因（「socket 端点无法与容器端点比对」），不要默默按容器端点执行。
3. **示例 env 里的端口必须与发布端口一致。** 文档/示例写着 5432、实际发布 5433，用户照着填就会撞上上面的假成功；改示例的同时补一条断言「示例里的 port == 发布 port」。

复现命令（验收时三条各跑一次，前两条必须 `rc != 0` 且不产生新备份文件）：

```bash
CONSOLE_DATABASE_URL=postgresql://u:p@127.0.0.1:9999/<db> ./backup.sh; echo rc=$?
CONSOLE_DATABASE_URL='postgresql://u:p@/<db>?host=/var/run/postgresql' ./backup.sh; echo rc=$?
CONSOLE_DATABASE_URL=postgresql://u:p@127.0.0.1:<published>/<db> ./backup.sh; echo rc=$?
```

## 覆盖参数只能「选择」已观测值，不能替代缺失的观测

端点守卫常配一个 `PG_PORT` / `EXPECTED_PORT` 一类的环境变量覆盖。它的正确语义是**从观测集合里挑一个**，而最省力的实现会把它写成**替代品**：

```bash
# fail-open：观测为空时，只要设了覆盖值就走 happy path
if [[ -n "$EXPECTED_PORT" ]]; then
  port=$EXPECTED_PORT            # 观测集合根本没参与校验
elif [[ ${#ports[@]} -eq 0 ]]; then
  die "容器没发布端口"           # 只有覆盖值为空时才检查
fi
```

判据：**覆盖值必须与运行时观测集合求交**——观测为空（`docker port` 无输出）时无论覆盖值是什么都拒绝；观测有多个时覆盖值必须 ∈ 集合；观测只有一个时覆盖值必须等于它。写成 `if [[ -n $override ]]; then use $override; else check_observed; fi` 的形状一律是绕过口，因为完整性检查只活在 else 分支里。

配套三条：

- **报错文案不许把绕过写成出路。** 「请给容器加端口映射，**或者设 `PG_PORT`**」这句直接把 fail-open 教给了下一位运维；写成「修复容器映射；`PG_PORT` 不能替代缺失的映射」。文案进测试断言，改实现时它一起被锁。
- **端口集合要保 IP，不能只取端口号。** `docker port <container> 5432/tcp` 打印 `0.0.0.0:5433` 与 `[::]:5433`，`awk -F: '{print $NF}'` 把绑定地址丢掉之后，容器只绑 `192.168.71.5:5433` 而 DSN 写 `127.0.0.1:5433` 也会通过，可那个地址根本连不到这条绑定。做法：保留 `(ip, port)`，`0.0.0.0`/`::` 视为通配（任何本机地址都可），具体绑定则要求 DSN 的 effective host（含 `hostaddr`、DNS 多 A 记录解析结果）与之有交集。
- **集合匹配用 `grep -Fqx`，不写 `grep -qx`。** 后者按正则解释 `PG_PORT`，`5.*`、`5[0-9]{3}` 这类值会命中集合里的 5433，报错还落在「不在已发布端口集合」这条更含糊的分支上；先校验纯数字 + 端口范围，再逐字比对。

### 验收矩阵与「改前会挂」的证据

九个格子一次跑完，别按轮补：

| 观测集合 \ 覆盖值 | 未设置 | 在集合内 | 不在集合内 |
|---|---|---|---|
| 空（容器无映射） | 拒绝 | **拒绝**（最常被漏的那格） | 拒绝 |
| 单个 | 放行（等于它） | 放行 | 拒绝 |
| 多个 | 拒绝并要求指定 | 放行 | 拒绝 |

新用例写成之后必须先在**改前代码**上跑一次，确认它 `rc=0`（假成功）——否则这条用例证明不了自己在守什么，只是把现在的行为记成期望值。交付里写「改前 `backup ok … rc=0` / 改后 `rc=4 …`」两行输出；变异就打「删除观测为空也拒绝」那块（`rc=2 ≠ 4` 也算红，说明另一条守卫在兜，但被删的那条确实有用例在守）。

## 相邻两条：单一匹配器、幂等键

- **同一个判据不要有两份实现。** 生产端一层「薄封装」带宽松正则、消费端带严格正则时，真实调用链走的是生产端那份，严格的那份只在自己单测里生效（真实数据里 `SCI00054214` 被截成 `CI00054214`，命中别的记录并当成功）。修法是抽成一个模块、两层都 import，并把端到端用例打在真实入口（`pipeline.segment()` 之类）而不是打在消费函数上。
- **幂等键必须含全部影响输出的输入。** 「探针没变 → unchanged → 不重建」本质是缓存；键里漏一个字段，改了它重建逻辑不触发，产物停在旧值。退场/降级标记同样要进键：只改 `signable=false` 而不改键，恢复原输入后仍是 `unchanged`，坏件永远修不回来。
