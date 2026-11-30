# 当 CI 根本跑不起来：定位与「本地等价证据」

用于必需检查是红的、但没有任何测试真正跑过的情形：job 秒级失败且 `steps=0`、runner 起不来、账号计费/额度被卡。目标是两件事：**别改代码**，以及在没有 CI 的情况下给用户一套可核对的证据——但绝不把它冒充成 CI 判据。

## 1. 先分清「没启动」与「跑了但失败」

- `conclusion=failure` + `steps` 为 0 + 2~3 秒结束 = **从未启动**。读 diff 解释不了一个连第一步都没跑的 job。
- 取每 job 的 steps 数（注意 jq 过滤式必须拼成一个表达式，`-q` 里写两条过滤器会 exit 1）：

```bash
gh run view <RUN_ID> --json attempt,jobs \
  -q '"attempt \(.attempt) " + ([.jobs[] | "\(.name)=\(.conclusion)/steps:\(.steps|length)"] | join(" | "))'
```

等价写法：`gh api repos/{owner}/{repo}/actions/runs/<run-id>/jobs --jq '.jobs[]|{name,conclusion,steps:(.steps|length)}'`。

- 若某个时间点之后**每个** run 都是 0 steps，故障早于本次改动，base 分支同样受影响。

## 2. 账号侧成因

check-run annotation 会写明原因，常见两种：

- `The job was not started because recent account payments have failed or your spending limit needs to be increased...`（付款失败 / Actions 消费上限，private 仓库按 job 分钟计费）
- Actions 被停用或工作流权限不足

处置：把 annotation 原文与要改的设置（GitHub → Settings → Billing & plans）给用户，然后停。

## 3. 在这期间不要做的事

- 不合入、不转 `pr_open`；PR 继续挂着，看板卡不标 done，并**说一次**即可。
- 不推空提交、不改 token/权限、不注释掉 job。`--admin` 也没用：`enforce_admins=true` 时管理员不能绕过必需检查，必需检查永远到不了 pass，PR 只能停在 `BLOCKED`。
- 用户已说「billing 恢复前不必反复轮询」时按字面执行：每次只在用户回来时复核一次。

## 4. 给用户「本地等价证据」

1. **命令从 workflow 文件里抄**，不自己设计：`grep -n 'run:\|working-directory\|name:' .github/workflows/ci.yml`，逐 job 原样复跑，不加 `-k` 过滤、不跳步骤。
2. **一个脚本跑完所有 job，每段包 `START/END` + rc 打到同一份日志**。只看脚本最后的 rc 会掩盖「哪个 job 崩了、哪个真跑了」；per-job rc 才可归因。
3. **新 worktree 没有 `node_modules`**：先按 CI 同序 `npm ci`。`tsc: not found` / `vitest: not found`（exit 127）是缺安装步骤，不是测试红——装完重跑，汇报里也不要写成红。
4. **后端 `rc=4` 不是红，是「没跑」**：worktree 不带被 gitignore 的 `<backend>/.env`，pytest 在 conftest 里拒绝启动（usage error，`rc=4`），日志里也不会有 `N passed`。两条判：`grep -E 'passed|failed' <log>` 无汇总行 → 没收集到用例；`grep -c '测试库未配置\|DATABASE_URL' <log>` > 0 → 环境缺失。修法不是跳过后端 job，而是从已有的隔离测试库借连接信息：

```bash
# 从一个现成的 test-url 文件派生（不要手打、不要回显内容）
DATABASE_URL="$(python3 -c "u=open('/tmp/<svc>_test_url').read().strip();b,_=u.rsplit('/',1);print(b.replace('postgresql://','postgresql+psycopg://',1)+'/atg_test')")"
```

   - `+psycopg` 后缀是 SQLAlchemy 的，**直接 `psycopg.connect()` 时要剥掉**；两者混用会报 `unknown scheme`。
   - 改库名前先用同一份凭证 `select datname from pg_database` 确认目标库存在，否则换来的是连接错误、又一轮误判。
   - 服务的接口测试常只读自己的 DSN 变量（如 `CONSOLE_DATABASE_URL`），跑它时用 `env -u DATABASE_URL` 防配置别名兜底到业务库。
   - 不要把 DSN 打进 stdout/stderr：用命令替换注入、日志里只留 job 名与 rc。
5. **证明测试真的跑了**：grep 汇总行（`Test Files … passed`、`Tests … passed`、`N passed in Xs`），不能只看 rc。rc=0 而一条用例没收集到，是假绿。
6. **跑完还原工作树**：build/生成步骤会重写受版本控制的产物（generated 文案包、清单 JSON）。交回分支前 `git status --porcelain` 必须为空，生成物漂移用 `git checkout --` 还原，不要顺手提交。
7. **汇报措辞固定**：「<SHA> 上 N 个 CI job 的本地等价复跑：… 合计 X passed / 0 failed」，并在同一句里写明「这不满足 §5 判据 2，billing 恢复后仍需在该 SHA 真跑一次绿」。
8. **每个 job 开头自己设工作目录**：串联脚本里前一个 job `cd <repo>/<web 子目录>` 跑完 npm，后一个 job 再执行 `pytest backend/tests`，相对路径已不存在，pytest 报 `file or directory not found` 并以 **exit 4** 收尾——和「缺测试库配置」是同一个 usage error，读 rc 会误判成红或环境缺失。每个 job 第一行固定 `cd "$REPO_ROOT" || exit 1`；见到 exit 4 先 `grep -n 'file or directory' <log>`，命中即脚本 bug，改脚本，不要动代码、也不要当成基线红写进汇报。
9. **CI 矩阵没覆盖的新 app 要自己补一个 job**：PR 新增独立子应用（新目录、自己的 `package.json`）而上游 workflow 根本不跑它时，照抄 `ci.yml` 的 job 等于这块零覆盖，而它恰是本次风险最高的面。补一个 job 跑它的 typecheck + 测试 + build，并在报告里单列一句「上游 CI 无此 job，本项只有本地等价证据」——否则「N 个 job 全绿」会被读成整套构建都验过了。

## 5. 给用户的汇报形态

一张小表（判据 | 状态）+ annotation 原文 + 需要用户做的**唯一**动作 + 一句「本地绿不替代判据 2」。不要复述整条链路，也不要每次提醒都把同一张表重写一遍——无变化时写「与前次一致」并只补本轮新增证据。

## 6. 用户授权「用本地测试代替 CI」之后：唯一合法的合入路径

判据 2 可以被用户**显式替换**，不能由自己替换。拿到这句话之后：

1. **在授权对应的 SHA 上当场重跑**，不要拿几小时前的旧日志：逐 job 抄 `ci.yml` 命令，日志每段带 `START/END` + rc，记下执行窗口（`date -u`）。
2. **在 PR 上落一条记录评论**：判据逐条表（第 2 条以什么替代、依据是什么）、每个 job 的 `N passed`/耗时/执行窗口、计费 annotation 原文、「授权人 = 用户 + 原话」、以及边界（本次替代只覆盖这一次合入，不改变今后判据）。看板 comment 抄同一份。
3. **合入前先看卡点**：`gh api repos/{o}/{r}/branches/main/protection -q '.required_status_checks.contexts, .enforce_admins.enabled'`。`enforce_admins=true` 时唯一路径是**临时放宽必需检查**：
   - GET 回来的 JSON **不能原样 PUT 回去**（里层是带 `url` 的嵌套对象，422）。显式构造 body：`{"required_status_checks": null, "enforce_admins": true, "required_pull_request_reviews": null, "restrictions": null, "required_linear_history": false, "allow_force_pushes": false, "allow_deletions": false, "block_creations": false, "required_conversation_resolution": false, "lock_branch": false, "allow_fork_syncing": false}`。
   - 合入后**立刻**按同形状把 `required_status_checks.contexts` 填回原三条 PUT 回去，再 GET 核验 contexts/strict/enforce_admins 与放宽前逐项一致。
   - 「做了、为什么、已恢复」必须写进给用户的汇报与 PR 评论，不许静默改仓库设置。
4. **放宽后 `mergeStateStatus` 显示 `UNSTABLE` 是正常的**（有红 check 但都不是必需的），`mergeable=MERGEABLE` 即可合；别等 `CLEAN`，它不会出现。
5. **`gh pr merge` 不要接管道**：`gh pr merge <n> --squash --delete-branch | tail -5` 会吞掉输出，看起来像没执行，实际已合并——输出为空时绝不重试合并。核实：`gh pr view <n> --json state,mergedAt`（`merged` 不是合法字段），再 `git fetch origin && git log --oneline -1 origin/main`。
6. **确认远端分支真的删了用 API**：`git branch -r` 里的 remote-tracking ref 会残留，`gh api repos/{o}/{r}/branches/<name>` 404 才算干净；从 worktree 里合入时 `--delete-branch` 只会删本地检出，远端要另核——`git ls-remote --heads origin <branch> | wc -l` 输出 `0` 即已删，不必等下一次 fetch。
7. 合完更新看板卡（`done` + 同份记录），并把已确认的后续缺陷单独开卡——本次合入不包含它们。
