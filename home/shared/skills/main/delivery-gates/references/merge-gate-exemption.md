# 必需检查永远跑不起来时，怎么合入

适用：必需 check 因**基础设施**而非代码原因永远不可能转绿（Actions 计费欠费、runner 全网故障、workflow 在 job 启动阶段即失败——特征是 4 个 job 各自 0 步、3 秒内全 FAILURE，annotation 写 billing/spending limit）。此时 PR 永远停在 `BLOCKED`，重跑只是白白烧 run。

前置：用户已明确授权用本地等价验证替代 CI 判据。没有这句授权就停下问，不要自行放宽。

## 步骤

1. **先跑本地等价复刻**，把每个 job 的命令与结果数字落到日志（`N passed`），并扫描 diff 无凭据（DSN、`sk-`、token）。
2. **留证据**：先发 PR 评论——本地各 job 数字、被判定的 SHA、豁免人/依据、时间；这条评论在合并**之前**发。
3. 快照保护：`gh api /repos/$OWNER/$REPO/branches/<base>/protection > /tmp/prot_before.json`
4. 手工构造两个 payload（放宽 / 恢复），**不能把 GET 的 body 直接 PUT 回去**。
5. 放宽 → 合并（`--squash --delete-branch`）→ 立刻恢复 → 读回保护确认 contexts 齐全。
6. 向用户明写这次动作用过，不隐去。

## 现代仓库的 gate 在 rulesets，不在 branch protection

新仓库的必需检查经常挂在 **rulesets** 上，`branches/<base>/protection` 那套可能返回空或根本不生效。先看清楚跑的是什么：

```bash
gh pr view <N> --json mergeStateStatus,statusCheckRollup \
  --jq '{st:.mergeStateStatus, checks:[.statusCheckRollup[]?|{ctx:.context,name:.name,state:.state,concl:.conclusion}]}'
gh api repos/$OWNER/$REPO/rulesets --jq '.[]|{id,name,target:.conditions.ref_name.include,enforcement}'
gh api repos/$OWNER/$REPO/rulesets/<id> \
  --jq '{enforcement, bypass:.bypass_actors, req:[.rules[]|select(.type=="required_status_checks")|.parameters.required_status_checks[]|{ctx:.context, integ:.integration_id}]}'
```

三条判据：

- **`integration_id` 非 null（`15368` = GitHub Actions App）→ `POST /statuses/<sha>` 写的 commit status 永远不计数**（那是 app=null）。这时先跑 `mergeStateStatus`，不要写完四条 status 就宣布 CLEAN：它仍是 `BLOCKED`。
- **`bypass_actors: []` → 连 owner 的 `gh pr merge --admin` 也合不了。** 不要把 `--admin` 当成报价里的兜底；先把这一项查出来再跟用户说话。
- **只有用户授权才能放宽。** 放宽用 `PATCH /repos/$OWNER/$REPO/rulesets/<id>`，body 只要 `{"enforcement":"disabled"}`——PATCH 是局部更新，不要拿 GET 体回放（带 `id`/`source`/`current_user_can_bypass` 这些只读字段，整体 PUT 必 422）。恢复同理 `{"enforcement":"active"}`，恢复后 GET 确认 `enforcement` 与 `bypass_actors` 与放宽前一致。

## GET body 不能回放（实测 422）

`GET .../protection` 返回展开对象，`PUT` 要平铺形式：

```json
// GET
{"enforce_admins": {"enabled": true},
 "allow_force_pushes": {"enabled": false},
 "required_status_checks": {"strict": false, "contexts": ["backend (pytest)", "frontend (typecheck + vitest)"]}}

// PUT 要求
{"enforce_admins": true, "allow_force_pushes": false,
 "required_status_checks": {"strict": false, "contexts": ["backend (pytest)", "frontend (typecheck + vitest)"]}}
```

直接把 GET 体 PUT 回去 → `422 No subschema in anyOf matched`。而 GET 本身 exit 0，很容易判成「放宽已生效」却在合并时才发现没放宽。

```python
import json
snap = json.load(open('/tmp/prot_before.json'))
en = lambda v: v['enabled'] if isinstance(v, dict) else bool(v)
rsc = snap.get('required_status_checks') or {}
prr = snap.get('required_pull_request_reviews') or {}
common = {
    'enforce_admins': en(snap.get('enforce_admins')),
    'required_linear_history': en(snap.get('required_linear_history')),
    'allow_force_pushes': en(snap.get('allow_force_pushes')),
    'allow_deletions': en(snap.get('allow_deletions')),
    'required_pull_request_reviews': ({
        'dismiss_stale_reviews': prr.get('dismiss_stale_reviews', False),
        'require_code_owner_reviews': prr.get('require_code_owner_reviews', False),
        'required_approving_review_count': prr.get('required_approving_review_count', 1),
    } if prr else None),
    'restrictions': snap.get('restrictions') or None,
}
json.dump(dict(common, required_status_checks=None), open('/tmp/prot_relaxed.json','w'))
json.dump(dict(common, required_status_checks={'strict': rsc.get('strict', False), 'contexts': rsc.get('contexts', [])}),
          open('/tmp/prot_restore.json','w'))
```

## 执行与复核

```bash
gh api -X PUT /repos/$OWNER/$REPO/branches/<base>/protection --input /tmp/prot_relaxed.json \
  --jq '{rsc:.required_status_checks, ea:.enforce_admins.enabled}'      # rsc 必须为 null
gh pr merge <N> --squash --delete-branch
gh api -X PUT /repos/$OWNER/$REPO/branches/<base>/protection --input /tmp/prot_restore.json \
  --jq '.required_status_checks.contexts | length'                     # 必须等于原数量
gh api /repos/$OWNER/$REPO/branches/<base>/protection \
  --jq '{c:.required_status_checks.contexts, s:.required_status_checks.strict, a:.enforce_admins.enabled}'
```

恢复若失败立即重试——没恢复之前分支处于无保护状态。

## 红线

- 窗口只用一次、必须同一段不中断的执行里完成放宽→合并→恢复；不要放一晚上，不要跨轮次留着。
- **不得与 auto-merge 配合**：auto-merge 自己挑时间合，恢复可能先落地导致再次 BLOCKED，或窗口关上之后才合。
- 不得静默放宽：用户必须知道用过、用在哪、为什么。
- 连续两轮用同一手段，说明真问题在基建（计费/runner），该升级去修，而不是把这套当常规合入路径。
