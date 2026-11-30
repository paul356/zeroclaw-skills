# 日志零明文：时间维度与信号矩阵

适用：任何「命令输出落日志/产物文件，其中可能含凭据、DSN、token」的脚本。内容级脱敏已正确，但脱敏发生在写入**之后**时，不变量只在正常退出时成立。

## 反例形状

```bash
"$STAGE" > "$LOG" 2>&1
python3 scripts/redact_db_output.py "$LOG"      # 后置整文件替换
```

`timeout -s KILL` 在 stage 运行中打断 → `$LOG` 里明文原样留存。同族问题：脱敏器崩溃时保留原文件、日志 644、`$TMPDIR` 里的中间捕获、`bash -x` 把含凭据的 argv 写进 stderr。

## 正例形状（bash）

```bash
run_stage() {
  local name=$1; shift
  "$@" 2>&1 | python3 scripts/redact_db_output.py - >> "$LOG"
  local rc=${PIPESTATUS[0]}
  ...
}
```

要点：

- 净化器的 `-` 模式 = stdin→stdout，逐行读、逐行写并 flush；
- 日志 fd 只接收已脱敏字节，SIGKILL 只丢内存/管道缓冲；
- `${PIPESTATUS[0]}` 取生产者真实退出码（`$?` 是净化器的）；
- 目录 `install -d -m 700`，文件 `umask 077` 或收尾 `chmod 600`；
- 净化器不可用 → 截断日志 + 明确报错 + 非零退出（fail-closed），绝不保留原文件；
- `set -x` 只在本地调试开，任何含凭据的参数不得进 xtrace。

## 探针（可重跑）

```bash
# 1) 三种信号各打断一次，统计明文残留
for s in KILL TERM INT; do
  timeout -s $s 3 bash scripts/pipeline.sh --from publish >/dev/null 2>&1
  echo "$s: $(grep -rc "$SENTINEL" backend/var/pipeline /tmp 2>/dev/null | awk -F: '{n+=$2} END{print n+0}')"
done
# 2) 净化器缺失 / 崩溃
PATH=/usr/bin:/bin bash scripts/pipeline.sh ... ; echo rc=$?
# 3) 中断后的产物完整性
head -1 backend/var/pipeline/<ts>/summary.tsv
```

期望：三种信号计数均 0；净化器缺失 rc≠0 且日志无明文；summary 无半截数据行。

## 变异清单（每条都必须让某条用例转红）

1. 去掉流式管道，改回 `> log` + 后置脱敏 → 信号矩阵用例红；
2. `PIPESTATUS[0]` 改成 `$?` → 通用分支退出码用例红（别只覆盖某个特定 stage）；
3. 删掉 fail-closed 分支（净化失败仍返回 0）→ 对应用例红；
4. 去掉逐行 flush（整段缓冲）→ SIGKILL 用例红。

## 已知限制怎么写

短口令（<8 字符）在非 URL 形态下不会被正则命中——写进文档的「已知限制」，不要为了绿灯删掉断言，也不要把验收口径改成「退出时归零」。
