# 长跑测试套件的可信度维护

适用：一个全量跑十几分钟、依赖真实数据库与临时目录的测试套件（几百条用例、多个 shard）。这类套件最贵的失败不是「真的错了」，是「分不清是产品错、环境脏、还是测试自己互相掐」——因为每一轮误判都要重新跑一遍全量才能收回。

## 先自证环境，再报缺陷

一次全量里出现「成片 `E`」「跑到某个百分比就不动」「同一用例单跑又绿」时，按这个顺序查，不要先改断言：

```bash
df -h /tmp                                   # 存储打满 → 后半程成片 E
ls -d /tmp/<test-prefix>-* | wc -l           # 夹具泄漏的临时目录（曾一次 230 个 / 179M）
psql "$TEST_URL" -Atc "select pid, state, wait_event_type, left(query,60) \
  from pg_stat_activity where datname='<testdb>' and state='idle in transaction'"
```

判据：

- **`/tmp` 不足**：`mkdtemp` 不清理的夹具每跑一条用例留一个目录，磁盘打满后失败集中在后半程，看起来像「代码在某个用例之后坏了」。
- **`idle in transaction` 占着锁**：应用代码在 session 的事务里 `SELECT` 之后把耗时工作丢到线程池（`await asyncio.to_thread(...)`），线程被阻塞时事务就一直持着 AccessShare 锁，`TRUNCATE` 永远等不到。进程不动、日志不报错，像「pytest 卡死」。修法见下。
- 单跑绿、全量红，且失败点不固定 → 先按夹具互相污染查，不要改成「重试」；重试把锁等待伪装成偶发。

**不要把自己踢掉的会话算成产品缺陷。** 手动 `pg_terminate_backend` 掐掉应用连接造成的 `KeyError`/连接中断，是你自己制造的；核实单跑通过后要公开撤回，不要写进 PR 的失败列表。

## 夹具卫生是交付物

- **锁等待必须有上限**：`clean_database()` 在同一事务里先 `SET LOCAL lock_timeout='10s'` 与 `SET LOCAL statement_timeout='120s'` 再 `TRUNCATE`；捕 `55P03` 抛带 `pg_blocking_pids` 与 `idle in transaction` 会话的诊断错误，不要裸 `TRUNCATE` 干等。
- **会话收尾**：`db` 夹具 `finally: rollback(); close()`；开跑前 `_drain_idle_transactions()` 给 5 秒宽限再 `pg_terminate_backend`，并记录被掐的 pid——静默清理会把真实泄漏藏起来。
- **临时目录自清**：`create_test_storage_dir()` 立刻 `atexit.register(shutil.rmtree, path, ignore_errors=True)`；外部显式注入目录（`CONSOLE_STORAGE_DIR` 之类）时**不清理**，那是调用者的东西。
- **每轮结束后核三个零**：`idle in transaction` = 0、残留临时目录 = 0、测试库连接数 = 0。这三个数字进汇报，下一轮才能分清新旧问题。

## 用例必须有判别力

新加的回归用例先在**改前代码**上跑一次并记录它确实失败（或确实 `rc=0` 的假成功），否则它只是把当前行为抄成期望值。变异测试同理：删掉被守的那一行 → 必须红 → 还原 → `git status --porcelain` 为空。

## 汇报格式

「自测」与「独立复跑」两组数字分开给，各带耗时（同一 SHA、同一命令、同一机器也要分开，因为它们是两次不同进程）：`387 passed / 586.28s`、`387 passed / 581.87s`。附带环境三零与 `/tmp` 可用量。只有一组数字时不要写成「两轮全绿」。
