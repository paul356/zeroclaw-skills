# 退役清扫：把「标废弃」做成可验收的派单

适用：卡面要求「某能力（订单/支付/会员/白标、某端点、某配置）已废弃，文档与代码收敛」——纯文档、纯后端、或两者混合。核心不是改文字，而是**让后来者不会照旧文档把死功能重新实现一遍**。

## 1. 先建代码事实，再动笔

废弃结论必须有可复现的证据，写进交付物本身（新建范围基线文档或 issue 正文），不要只说「代码里没有」：

```bash
# 路由全集（含 prefix，别只 grep @router，漏 include_router 的前缀与 app.mount）
grep -rnE '@(router|app)\.(get|post|put|delete|patch)\(' backend/app --include=*.py
grep -rn 'include_router\|app.mount' backend/app/main.py

# 表：废弃的付费线是否真有表
ls backend/migrations | sort | tail -5
grep -rniE 'order|payment|subscription|tenant|white_?label' backend/migrations

# 配置项 vs 路由：卡面常把 settings 开关当成端点
```

把「能力 → 代码证据」写成一张小表（几行就够），它同时是 issue 正文和 PR 描述的骨架。

## 2. 命中面按语义分类，不按正则计数

同一个能力名在文档里出现几十次，绝大多数是**叙述**，只有少数是**可执行**。分类三档：

| 档 | 判据 | 例 |
| --- | --- | --- |
| 可执行 | 读者会照着做 | 阶段任务表条目、`不做` 列表、KPI/上线门槛、契约段（API 表行、链路描述、请求示例）、验收清单项、迁移/建表清单 |
| 契约/架构 | 会被实现照抄 | API 表、路由挂载说明、模块职责、数据模型 |
| 叙述 | 只是提到 | 竞品数据（「X 有 N 万付费用户」）、历史定位、架构框图里的模块名、市场分析 |

**可执行 + 契约两档必须全覆盖；叙述档不动**（给历史数据加「已废弃」等于篡改事实记录）。卡的验收正则通常只覆盖第一档的一小部分，所以要自己重算命中面再分类。

## 3. 标注句式（固定，别每处换说法）

- 文件级 banner（仅当文件仍现行）：
  > > **范围提示（YYYY-MM-DD 产品定位变更）**：本文件仍为现行文档，但其中 **订单 / 支付 / 会员 / 白标** 相关条目已作废，仅作历史记录；产品与范围以 `docs/dev/product-scope.md` 为准。
- 历史稿文件：
  > > **历史留档**：本文件为 <旧定位> 时期设计稿，不代表当前产品形态；产品与范围以 `docs/dev/product-scope.md` 为准。
- 章节：`### 4.4 付费链路（整节已废弃，YYYY-MM-DD 定位变更）`
- 行尾：`（已废弃，YYYY-MM-DD 定位变更）`
- 清单项：`- [x] ~~P4-2 支付接入~~ **已废弃（YYYY-MM-DD 定位变更）**`

日期用产品定位变更日，不用提交日；同一批文件里句式必须一致，否则读者要逐处判断哪句算数。

## 4. 验收：覆盖率脚本，而不是「grep 无输出」

纯文档卡没有单测可跑，验收物是「可执行档 0 条未标注」。用脚本按行判定，输出未标注清单供人逐条判档：

```python
import re, pathlib

# 能力词（判定是否作废的对象）取决于卡面，别跨卡复用
def hits(pat, root="docs"):
    rx = re.compile(pat)
    out = []
    for p in pathlib.Path(root).rglob("*.md"):
        if "archive" in p.parts:
            continue
        for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if rx.search(line):
                out.append((str(p), i, line.strip()))
    return out

MARK = re.compile(r"已废弃|作废|历史留档|历史稿|deprecated|retired", re.I)
for f, i, line in hits(r"/order/create|/pay/|会员|订阅|白标"):
    if not MARK.search(line):
        print(f"{f}:{i}: {line[:100]}")
```

判据两条：① 表格/列表/契约段里的命中必须带标注；② 剩余未标注项必须能一句话说清「这是竞品数据/历史定位/框图模块名」。说不清的，就是漏标。

## 5. 冲突面：同族文档与在售材料

废弃能力在别处仍被当成现行时，这是业务事实问题，不是文案：

```bash
grep -rn --include=*.md -F '<能力名>' docs/ops docs/business 2>/dev/null | head -30
```

把矛盾列成「文件:行 → 该处怎么说的 → 与本次结论冲突点」，交用户拍板（一并撤回 / 撤销该废弃 / 只标技术侧另开卡）。**不要在本次 PR 里替用户改在售材料**；也不要把这条冲突藏进 PR 描述的小字里，它是这张卡能否收口的判据。

## 6. PR 描述写法

- 不写逐文件命中计数（`design.md 4 处、backend-arch 3 处`）：修正轮一动就失真，下一轮 reviewer 必抓。写**类目**（banner / 章节 / 行尾 / API 表行）+ `git diff --stat` 的唯一数字。
- 单列「范围与 allowlist」：哪些文件按什么理由不改（如 ASR 供应商定价里的「会员制」是同名不同义、归档目录不碰），让 reviewer 能复核边界而不是重猜。
- 单列「待用户裁决」：本次刻意未处理的矛盾（见 §5），写清为什么它不属于本 PR。

## 7. reviewer 任务书要问的四个问题

1. 每份文件的 banner 是否与它的真实地位一致（现行 / 历史稿）？能为「历史稿」在别处找到一句定性才好写历史稿措辞。
2. 是否还有**整节可执行**的内容没标（阶段任务表、KPI、契约段、验收清单）？
3. 标注是否自相矛盾（同一文件既说「整篇废弃」又说「仍现行」；同一清单项既勾选又标作废）？
4. 与 `docs/ops`、`docs/business`、用户端载体的说法是否冲突？冲突是否已被上抛而不是被本次 PR 悄悄抹平？

要求 reviewer 给出 `READY: yes/no` 与 P0/P1/P2（每条带 `file:line`），并把「刻意未处理的范围」写进 Out of scope——否则下一轮会把已上抛的冲突当新发现重报。
