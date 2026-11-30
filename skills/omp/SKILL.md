---
name: omp
description: "Delegate coding to OMP CLI (features, refactors, commits)."
version: 1.0.1
author: Hermes Agent
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [Coding-Agent, OMP, Delegate, Code-Review, Refactoring]
    related_skills: [claude-code, codex, hermes-agent]
---

# OMP CLI（Oh My Pi 编码 agent）

把编码任务交给 OMP CLI（`omp`，由 Hermes terminal 驱动）。OMP 是自带 TUI 的自主编码 agent CLI，支持文件上下文、会话续接、subagent 并行、自动提交。

## When to use

- 构建功能 / 重构 / 批量修 issue
- 需要独立 agent 跑完整任务（写代码→跑测试→提交）
- 与 Hermes 同一个阿里云 token-plan 订阅，**零额外模型开销**（见下）

## Prerequisites

- `omp` 在 PATH（本机 `/home/user1/.local/bin/omp`，v18.2.1）
- 认证：○ 复用 `~/.omp/agent/config.yml` 已配好的 `alibaba-token-plan` 通道（deepseek-v4.1-flash:high 主模型、glm-5.2 plan）→ **无需任何 API key**；也可用 `omp auth` / 环境变量（ANTHROPIC_API_KEY / OPENAI_API_KEY / OPENROUTER_API_KEY 等）
- **与 Codex 不同：不需要 pty**。`-p` 非交互模式直接跑（已验证），后台时配 `background=true` 即可
- **写文件类任务在 `-p` 下自动批准工具调用**（已验证：写文件+执行命令无卡顿）——远超 Codex 默认的审批门槛，注意安全边界：限定 `--cwd`、任务描述收窄

## 快速验证（新环境冒烟）

```
omp -p '只回复这一行: OMP_SMOKE_OK'    # 期望输出 OMP_SMOKE_OK
```

## One-Shot 任务（最常用，已验证）

```
# 纯问答/无副作用：直接跑，秒回
shell(command="omp -p '用三句话总结这个仓库的架构'", workdir="/home/user1/code/ai-tour-guide")

# 写文件类任务：-p 下自动批准工具调用，agent 自己写文件、跑命令
shell(command="omp -p '创建 poc/hello.py 打印 hello，并运行验证'", workdir="/home/user1/code/ai-tour-guide")

# 带文件上下文：@file 作为独立参数（不能和 prompt 混在一个引号里）
omp -p @docs/backend-arch.md "按这份设计搭 FastAPI 骨架"
# 注意：@file 必须是独立 argv，粘进 prompt 字符串会报 File not found

# 指定 cwd / 限定工作区
shell(command="omp -p '任务' --cwd /home/user1/code/ai-tour-guide/poc")
```

## 后台模式（长任务，实测规模参考）

```
shell(command="omp -p '重构 auth 模块并跑通测试'", workdir="~/project", background=true)
# → 返回 session_id；监控：
process(action="poll", session_id="<id>")
process(action="wait", session_id="<id>", timeout=180)  # wait 被钳制在 180s，可多次调用
```

实测参考（2026-09，单任务）：
- 简单任务（建 FastAPI 骨架）≈ 1-2 分钟（420s 前台超时截断过）
- 中等任务（17KB 脚本 + 768 维向量化 144 图 + 96 次检索 + 验证）≈ 7-8 分钟
- **经验：一律 `background=true` + notify=true，**不要用外部 `timeout` 截断**（前台默认 420s 必断，但后台任务不该设逃生计时器——见 Rule 14 血泪教训）
- 完成信号：`process(action=wait)` 返回 exited，或 notify 模式收到 agent finished
- **输出陷阱：`| tail -N` 会缓冲，进程退出后 poll 可能只剩 "Working..."**——别靠输出判断结果，直接检查产物（文件存在性、数据库行数、测试输出）
- **孤儿进程陷阱（P1-3 实战，锁库 25 分钟）**：omp 被外部 timeout 杀掉时，它启动的子进程（pytest/python）会变成孤儿继续跑。若子进程持有 DB 连接且 `idle in transaction`（如约束测试写明数据未提交），会锁住整个库——表现为后续所有查询/测试无故卡死。处置：`ss -tnp | grep <端口>` 找持有连接的 pid → kill；事务自动回滚释放锁。**所有测试必须显式 commit/rollback 清理写操作**（尤其约束测试），不能用长连接裸写；omp 任务外层的 `timeout` 要大于 omp 内部可能跑的子任务总时长
--

## 模型与配置（关键，本机已配好）

- 默认模型链（`~/.omp/agent/config.yml`）：
  - default/task: `alibaba-token-plan/deepseek-v4.1-flash:high`
  - plan/advisor: `alibaba-token-plan/glm-5.2`
  - slow: `alibaba-token-plan/deepseek-v4.1-flash:max`
  - smol: `alibaba-token-plan/deepseek-v4.1-flash:off`
- 覆盖：`--model <fuzzy>` / `--smol` / `--slow` / `--plan`，或环境变量 `PI_SMOL_MODEL`/`PI_SLOW_MODEL`/`PI_PLAN_MODEL`
- providers 支持极广：ANTHROPIC/OPENAI/GEMINI/OPENROUTER/GROQ/XAI/AZURE/GOOGLE_VERTEX 等，见 `omp --help` 的 Environment Variables 段
- 可用模型：`omp models`（list）、`omp models find <pattern>`、`omp models refresh`

## 会话管理

- `-p/--print`：非交互，跑完退出（Hermes 驱动首选）
- `-r/--resume`：续接历史会话（`-r` 不带参数进选择器；配 `-p` 用 ID/路径前缀）
- `-c/--continue`：继续最近会话
- `--no-session`：临时会话不落盘（纯验证用）
- `--export <session-path>`：导出 HTML
- 注意：**会话续接在非交互组合下的行为有不确定性**（实测 `-r -p` 组合输出异常），Hermes 驱动优先用单次 `-p` + 任务描述自包含，别依赖跨会话记忆

## 审批与安全（比 Codex 激进，注意）

- `-p` 下工具调用**默认自动批准**（含写文件、执行命令）——比 Codex workspace-write 更宽松
- 显式控制：`--approval-mode always-ask|write|yolo`、`--auto-approve`
- 安全边界实践：**必须有明确 `--cwd` 或 workdir**（否则在 ~ 启动会自动切 temp dir）；任务描述里限定改动范围；跑完审查 `git status`/diff 再提交
- `--allow-home`：允许直接在 ~ 启动（默认自动切走）

## commit 子命令（已验证）

```
# 在 git 仓库内：自动生成规范 commit message 并提交（含 changelog 更新）
omp commit
```

## 其他实用子命令

- `omp git`：全屏 git UI（diff 查看/暂存/提交）
- `omp worktree`：添加/列出/清理 git worktree（并行任务用）
- `omp cleanse`：并行 subagent 修诊断问题
- `omp bench`：模型吞吐基准；`omp stats`/`omp usage`：用量
- `omp setup`：可选依赖安装（python/browser 等）
- `omp agents unpack`：导出内置 subagent 到 `~/.omp/agent/agents`（或 `--project` 到项目）
- `omp from-claude`/`omp from-codex`（flag）：导入其他 agent 会话

## Rules

1. **优先 `-p` 单次执行**，任务描述自包含（不含跨会话依赖）
2. **不需要 pty**（区别于 Codex）——少踩「无 PTY 挂起」的坑
3. **`-p` 自动批准**：只给它明确边界内的活，跑后审查 diff
4. **@ 文件作独立参数**：`omp -p @file.md "prompt"`，别粘进 prompt 字符串
5. **限定工作区**：始终给 `--cwd`/workdir，避免误伤 ~
6. **后台长任务**：`background=true` + `notify=true` 监控；**不要外部 `timeout` 截断，不要 `| tail` 吞退出码**（见 Rule 14）
7. **验证产出**：agent 自报完成不代表做对——检查文件存在、跑一遍测试/命令行再汇报；**先 `pytest --collect-only` 对用例清单与任务书验收路径**（omp 可能只写"让测试变绿"的用例或干脆漏写测试文件，P1-5 首轮漏了 test_middleware/test_recognize_errors）
8. **回派修补闭环（用户约定 2026-09-16）**：发现 omp 遗漏测试/测试失败/实现缺陷 → 写清问题清单**回派 omp 修**，不亲自动手改；父进程只做最终验收。仅当回派成本远高于自改（如只差一行）才例外
9. **开发全归 omp（用户约定 2026-09-16）**：一切开发相关的活（写代码、改 bug、补测试、小脚本）都交给 omp，父进程不做实现——只在任务书/steer 里给设计意图、约束和指导意见，验收时 review；仅当 omp 不可用（超时、环境故障）才自己动手
10. **一任务一 session（用户约定 2026-09-16）**：每个开发任务用独立 omp session（每次 `-p` 即新会话，任务书自包含），不跨任务 `-r`/`-c` 续接、不复用旧会话上下文——避免不同任务的记忆交叉污染；同一个人并行跑多个任务时各开各的 session
11. **并行安全（原 Rule 8，编号错乱已修正）**：每个任务独立 workdir（或 worktree），互不干扰
12. **后台通知用 `notify=true` 不用 pattern 匹配（2026-09-16 实战）**：输出竞争时 watch pattern 可能永远不触发（omp 输出只剩 Working... 或 Backend buffer overflow，pattern 不命中）→ 改为进程退出即通知，事后直接验产物
13. **provider error 排查流程（2026-09-16 实战）**：omp 后台任务跑完但 git 零改动 → 先看 `~/.omp/logs/omp.*.log` 尾部：`agent turn ended with provider error` = 模型 API 挂了（alibaba-token-plan 通道），非 omp 能力问题；用最小探针 `omp -p "只回复:通道OK" --no-session` 验证通道恢复后**同任务书重派新 session**（任务书可复用，符合一任务一 session）
14. **后台不要 `timeout 580` + `| tail`（2026-09-16 深夜血泪，反复误判三次）**：`timeout 580` 会在 580s 整点 SIGTERM 杀掉 omp——**凡是中等以上任务必死**（会话 jsonl 尾部 `session_exit reason: sigterm`，工具调用进行中 `tool_execution_start` 后无 result = 被外部截杀）；而 `| tail -40` 的退出码是 tail 的（0），造成"进程正常退出"假象，实际产物没落地 → 连续三次误判"omp 空转"实为"被截杀"。**修法：后台直接 `omp ... 2>&1`（不包 timeout、不 pipe tail），靠 notify=true 收退出信号，靠验产物判断成败；判断会话死因看 jsonl 尾部而不是 tail 输出**