# 角色门控内部控制台的验收（上传 → 审核 → 签发的生产控制台）

适用：一个独立前端（单令牌输入框 + 角色动作）驱动一个「共享操作令牌 + 每人令牌」的后端。这类 PR 的测试常全绿而角色工作流整体不可达——缺陷集中在「谁用哪把令牌能读什么」这条缝上，页面截图、组件单测、vitest 假后端都照不到。

## 1. 读接口的令牌类必须与 UI 实际持有的令牌一致（P0 级）

后端若按「共享令牌读 / 个人令牌写」分层，而 UI 只有一个令牌输入框，个人令牌一进首页第一次拉列表就 401 → 前端按「会话失效」清 token → reviewer/signer/admin 一个角色都用不了。

- 验收探针：每种令牌（shared / submitter / reviewer / signer / admin / 未知 / 禁用）× 每一条 GET 读路由，逐格断言状态码；任一角色 401 即 P0。做成表打进复审任务书，别只说「角色能读」。
- 修法形态：新增 `require_any_token`（任意有效令牌放行读），不把共享令牌检查复制到每个 handler；写接口另用 `require_operator_token`（共享放行 + 角色校验）。
- 别用「前端改走共享令牌读」绕过：那等于把只读令牌发到浏览器，角色鉴权就只剩显隐。

## 2. 401 与 403 的分工是行为契约，不是风格

- **缺失 / 未知 / 禁用令牌** → `401`，且发生在第一次 `receive` 之前（ASGI 探针断言 `receive_calls == 0`）。
- **令牌有效但角色不足** → `403 {"detail":"forbidden_role"}`。用 401 拒绝一个已登录用户，前端全局 401 处理器会清 `sessionStorage` 把人踢出去——合法用户被「惩罚」。
- 验收矩阵：reviewer/signer × 每一个 operator 路由（上传、追加照片、替换展签、新增组、reprocess、retry、重建草稿）→ 403；同一批路由 × 共享/submitter/admin → 200/202。任一路由仍回 401 就是漏改，因为新增写路由最容易继续抄旧的共享校验。
- 前端侧配套：403 只显示页内错误、不动会话；401 才走登出。

## 3. 按钮显隐判据来自服务端 capabilities，不在前端按角色名硬编码

`GET /api/me` 返回 `{user_id, name, role, capabilities:{read,upload,submit,review,sign}}`，前端只读 capabilities。角色→能力的映射只存在后端一处，新增角色或调整权限不需要改前端，也不会出现「前端以为是 reviewer、后端判它不能审」的错配。测试：每种角色一条 capabilities 快照；变异「admin 的 upload 置 false」必须红。

## 4. 401 响应要分代次，否则在飞请求会登出新会话

请求发起时把当时令牌带上，回调只在「当前令牌 == 发起时令牌」时清会话；`/api/me` 之类启动请求还要有单调 generation 丢弃过期响应。否则换令牌后旧的 401 迟到落地，用户刚登录就被踢。验收：模拟旧令牌 401 不得清新令牌，重复 401 只触发一次登出。

## 5. 子实体 → 父实体身份不要从分页列表反查

典型形态：批次详情只给组（`group_index`）与展签照片，草卡 id 要从 `GET /api/drafts?batch_uid=…` 反查。两个必踩的坑：

- 列表默认 `page_size=100`，第 101 个组的目标行根本不在首页 → UI 显示「本组尚未生成草卡」，那张卡无法审核。
- 列表常默认过滤 `stale`/`retired` 行，反查只会得到空，而详情页明明能打开这张草卡。

修法是让详情端点**直接返回父键**（`batch_uid`、`group_index`，纯增字段，不动既有字段与鉴权），前端优先用详情字段；分页查找只作旧后端回退。验收：ready 与 stale 两种草卡各一条身份测试；变异「删掉详情里的 group_index」必须红。另：`local_code`（`<uid>-g<index>`）只能用于展示，不要拿来推组号。

## 6. 修订对比按内容对齐，不按下标

`diffFacts(prev, next)` 若按下标配对，中间插入一条会把后续所有未变项标成「已修改」。用内容 LCS 或 `(section, field)` 键配对，再对未配对项做 modified/added/removed。用例覆盖：空列表、全量替换、重复行、插入不误伤后续行、互换两项。

## 7. 上传竞态与幂等

- 连续/并发上传：新上传先 `abort()` 旧请求，并用自增 `uploadSeq` 丢弃迟到的 `onload/onerror/onProgress/轮询` 回调；否则旧上传的完成回调会改写当前界面状态。
- 同文件集重放返回 `200 {created:false}` 是幂等成功，按成功处理，不要当失败或再起一轮轮询。
- 轮询终止态要含后端真实存在的全部终态（如 `partial`），否则批次永不停止轮询。

## 8. 受鉴权保护的图片走 fetch + blob

`<img src>` 带不了 `Authorization`。缩略图用 `fetch(url, {headers})` → `res.blob()` → `URL.createObjectURL`，并在卸载时 `revokeObjectURL`。路径穿越用例要对着 SPA 与静态挂载各打一遍（14 种 `..` 形态全 404、响应不含绝对路径）。

## 9. SPA 托管在鉴权中间件之后

- 只对 `GET/HEAD <prefix>*` 放行（登录页要能加载），同前缀的 POST/PUT/PATCH/DELETE 仍在首次 `receive` 前 401。
- 服务端开关（如 `CONSOLE_UI_ENABLED`，默认关闭）关闭时全 404；未构建产物返回明确的 503 而不是 500。
- 缓存头分开：`index.html` 用 `no-cache`，带 hash 的静态资源用 `immutable`。
- 零暴露验收：用户端前端的 `src/**`、`index.html`、`vite.config.ts` 里对该前缀的引用数为 0；用户端只有自己的 entry。

## 10. 复审任务书（父进程写）里的固定清单

把上面 1–9 压成一组可执行探针交给只读 reviewer：令牌 × 读路由矩阵、角色 × operator 路由 403 矩阵、未知/禁用令牌 `receive_calls=0`、capabilities 快照、101 组分页身份、stale 草卡身份、上传竞态、diff 对齐、穿越 14 例、零暴露 grep。每条要它报「红/绿 + 命令 + 输出尾」，并额外自拟一条变异。跑全量套件不在 reviewer 的活里——父进程负责全量，reviewer 只跑受影响文件与变异。
