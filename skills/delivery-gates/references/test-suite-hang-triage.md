# 测试套件挂死 / 成片报错的归因与修复

只在前置条件：父进程独立复跑全套，结果与交付方自报不符（挂住、超时、`1 failed`、成片 `E`）。先判归因，再谈缺陷。

## 1. 顺序：先问「是不是我造成的」

三种干预会让别人的绿变成自己的红，且都不会在代码里留痕：

| 我做过什么 | 症状 | 判法 |
|---|---|---|
| `pg_terminate_backend` 掐过连接 | 恰好在用那条连接的一条用例抛 `KeyError: 'response'`、`InterfaceError`、`connection closed` | 单跑该用例，绿 → 自己造成 |
| 同库并发跑 pytest（自己 + reviewer、上一轮没退干净） | 清表/夹具用例互相踩，随机红 | `pg_stat_activity` 看有没有另一条 `application_name` 指向 pytest 的活会话 |
| 临时分区写满 | setup 成片 `E`，报错形态各异（`FileNotFoundError`、驱动错误、OCI `no space left on device`） | `df -h /tmp` |

单条复跑命令：

```bash
cd <worktree> && export <DSN 变量>="$(cat /tmp/<dsn_file>)" \
  && .venv/bin/python -m pytest "<path>::<test>" -q --tb=long > /tmp/one.log 2>&1
```

绿了就撤回此前的失败结论，并在给用户的汇报里明说「那条 fail 是我 kill 连接导致的，撤回」——这类撤回比不报更值钱，因为它把「产品有缺陷」改成了「我污染了测量」。

## 2. 挂住：查库，不查代码

```bash
docker exec <pg> psql -U <u> -d <test_db> -Atc \
  "select pid,state,now()-xact_start age,pg_blocking_pids(pid),left(query,50)
     from pg_stat_activity where datname='<test_db>' and pid<>pg_backend_pid()"
```

- `state='idle in transaction'` + `pg_blocking_pids` 非空 / 或它自己持锁 → 夹具的 `TRUNCATE`（或 `DROP`、`ALTER`）在等它。`AccessShare` 来自 `SELECT`，只要事务没结束就一直挂着。
- 请求期会话为什么会 idle in transaction：应用在同一个 session 里 `SELECT` 之后去 `await asyncio.to_thread(...)` 调模型，事务在 await 期间一直开着；被测代码故意放慢（SlowVlm 一类）时尤其明显。这是被测侧缺陷，不是测试的锅。
- 进程内定位：`uv tool run py-spy dump --pid <python-pid>`；输出被工具层截断时从 `~/.hermes/logs/process-results/proc_<id>.json` 取原文。**`pgrep -f pytest` 常匹配到 wrapper shell，py-spy 会报 `Failed to find python version from target process`**——先 `pgrep -af` 看清哪条是 `python -m pytest` 再 dump。

夹具的正确形态（缺一即回派）：

```python
with engine.begin() as conn:
    conn.execute(text("SET LOCAL lock_timeout = '10s'"))
    conn.execute(text("SET LOCAL statement_timeout = '120s'"))
    conn.execute(text(f"TRUNCATE {TABLES} RESTART IDENTITY CASCADE"))
```

超时要抛可读错误并带上 `pg_blocking_pids` 与 idle 会话列表（SQLSTATE `55P03`），不要吞成泛化异常；`db` 夹具 teardown 显式 `session.rollback()` + `close()`，不靠 GC。

## 3. 分区写满：夹具自己漏的

```bash
ls -d /tmp/<prefix>* | wc -l
du -shc /tmp/<prefix>* | tail -1
rm -rf /tmp/<prefix>*          # 先清，再复跑
```

`tempfile.mkdtemp(prefix="...-test-storage-")` 建的目录，测试退出后不会自己消失：一次跑一个，230 次跑就是 179 MB，1.3 GB 的 `/tmp` 撑满后所有子进程一起坏。修法：`tmp_path_factory`/`basetemp`（pytest 自己回收）或在 session fixture 收尾 `shutil.rmtree(..., ignore_errors=True)`，并加一条「删掉清理逻辑就变红」的测试。**磁盘满期间产生的红全部作废**，不要拿它当缺陷证据，也不要拿它当「跑过了」的证据。

## 4. 回派口径

回派时给的不是「套件不稳」，而是三条带机制的整改要求：夹具清表加超时并抛可读错、夹具 teardown 关事务、临时目录自清理；外加一条回归测试（故意用另一条连接占 `AccessShare`，证明改前挂死、改后 10 秒内报可读错）。验收要求「两遍全量 + 每遍结束后 `idle in transaction` 计数为 0」。
