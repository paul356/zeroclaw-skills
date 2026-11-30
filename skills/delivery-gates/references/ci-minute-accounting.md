# CI 分钟计费：量清楚，再决定怎么省

用于两件事：用户问「我们是不是把额度用光了」，以及长时间 PR 循环把额度烧穿后决定降耗方案。

## 1. 先判仓库是计费还是免费

```bash
gh api repos/{owner}/{repo} --jq '{visibility,private}'
```

- **private**：按 job 分钟计费，免费计划含每月 2,000 分钟（Linux 2-core），超出需支出上限 + 支付方式。
- **public**：标准 runner 免费无上限。public 仓库还报计费失败时，问题在账户本身（欠费/支出上限），不在用量。

计费口径：**每个 job 单独向上取整到整分钟**，并行 job 分别计数——三 job 并行跑 4 分钟，记 12 分钟，不是 4 分钟。用 run 的 `created_at`→`updated_at` 估总量会低估约三倍。

## 2. 聚合本月用量

```bash
gh api --paginate "repos/{owner}/{repo}/actions/runs?created=%3E=<YYYY-MM-01>&per_page=100" \
  --jq '.workflow_runs[] | [.id,.created_at,.updated_at,.conclusion] | @tsv' > /tmp/runs.tsv
: > /tmp/jobs.tsv
while IFS=$'\t' read -r id created upd concl; do
  gh api "repos/{owner}/{repo}/actions/runs/$id/jobs?per_page=100" \
    --jq '.jobs[] | [.name,.started_at,.completed_at] | @tsv' | sed "s|^|$id\t|" >> /tmp/jobs.tsv
done < /tmp/runs.tsv
echo "runs=$(wc -l < /tmp/runs.tsv) jobs=$(wc -l < /tmp/jobs.tsv)"
```

求和用 `ceil((completed-started)/60)`，跳过没有 `started_at` 的 job（没被调度 = 不计费，这正是额度耗尽后的形态）。再按日分组，能一眼看出是哪几天烧掉的（多轮 review 的 PR 循环通常集中在最后两三天）。

**两处静默假零，必须显式证伪再相信结果：**
- `gh api --jq` **不接受 `--arg`/`--argjson`**（那是 jq 二进制才有的参数）。写成 `--jq --arg id "$id" '...'` 会报错，若同时 `2>/dev/null`，整个循环几秒内跑完、产出 0 行，看上去像「本月没有用量」。先 `wc -l`，再拿它和 runs 行数比对：jobs 行数为 0 或远小于 `runs × job 数`，就是聚合本身坏了，不是没用量。
- 平均值/合计要和一个独立的粗估对得上（runs 的 wall-clock 总分钟 × 并行 job 数）。两个数差一个数量级时，先怀疑脚本。

## 3. 三条降耗改法（按收益排序，都要单独开卡）

1. **`concurrency` + `cancel-in-progress`**：同一分支连续 push 时取消旧 run。修复轮最常触发——一轮 3 个 push 只留最后一次真正跑完。
2. **按路径过滤 job**：只改后端就不跑 web/小程序 job（`paths`/`paths-ignore`，或 job 级 `if`）。三 job 结构下这能砍掉大半。
3. **合并轻量 job**：把 lint / typecheck 并进跑测试的那个 job，少一次环境安装与 checkout。

另外两条不靠改工作流：**攒批 push**（一轮修复只有一个 commit，别 P1 一个、P2 一个，每个 push 都是一次全量 run）；**内容可公开时把仓库转 public**（授予决定权在用户，先列清楚仓库里有哪些数据与凭据风险，不要自行改可见性）。

## 4. 向用户汇报的形状

给三样：按日的用量表 + 上限 + 剩余可用分钟数（这次是 1,971 / 2,000，剩 29 分钟，连一次完整 run 都不够）。再说清「这些分钟里有多少是我造成的」（review→修复→复评的 push 循环），不要只说「额度用完了」。最后按「最快解封 / 治本」分两组给选项，让用户选，不要替他改仓库可见性或付费方式。
