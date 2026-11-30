# 归一化定点审计（标签/键规范化）

用于「把展签/名称/年代压成一个查表键」这类函数：`label_core` / `anchor_key` / slug / dedupe key。
目标不是「样例看起来对」，而是**任何输入算出的键都稳定且一次到位**。

## 1. 探针：三个断言，一个字母表

```python
import random, unicodedata
from app.anchors import label_core

ALPHA = list("青銅鼎豆钟簠盨壶"            # CJK
    + "ABCabc0123 -_/"                  # ASCII
    + "（）［］【】《》〈〉{}[]()"        # 括号族（全半角）
    + "０１２３４５６７８９"              # 全角数字
    + "：；，。、—–−‐‑‒―─"                 # 全角标点与破折号族
    + "\u201c\u201d\u2018\u2019\"'"      # 引号族
    + "\u0000\u00a0\u2028\u2029\u3000\u205f\u200b"  # Unicode 空白/零宽
)

def check(n):
    bad = {"nonidem": 0, "raised": 0, "tail": 0, "unbalanced": 0}
    for _ in range(n):
        s = "".join(random.choice(ALPHA) for _ in range(random.randint(1, 60)))
        try:
            a = label_core(s)
        except Exception:
            bad["raised"] += 1; continue
        if a is not None and label_core(a) != a: bad["nonidem"] += 1
        if a and a[-1] in " -_/—–·,;:（(［[【《〈\"'": bad["tail"] += 1
        if a and (a.count("（") != a.count("）") or a.count("［") != a.count("］")):
            bad["unbalanced"] += 1
    return bad
```

四条都必须为 0。报数字时一并报样本量与字母表内容——**字母表里没有 `U+3000` 的百万样本是零信息**。

## 2. 定点失效的三种典型形状

| 形状 | 症状 | 修法 |
|---|---|---|
| 循环外补刀 | 第一趟 `'…, 1457,  \u3000'`，第二趟才 `'…(1457年)'` | 全部格式化搬进 `while changed` 循环 |
| 只清 ASCII 空白 | 尾部 `U+3000` / `U+00A0` 永远留着，下一趟的 strip 才吃掉 | 剥离集合用「Unicode 空白 ∪ 分隔符 ∪ 括号 ∪ 引号」 |
| 复合不收敛 | `label_core` 定点，但 `normalize_field(label_core(x))` 仍在全角标点处漂移 | 先 NFKC 再走规则，并把下游那一步也算进定点断言 |

## 3. 过度清理：切分规则的三条约束

1. **必须有边界**：只有英文段前面出现分隔符/空白/括号/冒号时才切；无边界（`松江府豆Dou`）不切。
2. **必须有下限**：切完若汉字 <2 个、或原文本就无汉字（`M1:23`），放弃这次切分并返回原文核心。
3. **必须让位给引号/书名号**：`_quoted_name_spans` 之类保护区在截断前算一次，跨区间的 cut 一律放弃。

回归夹具（全部必须原样保留）：`A型墓`、`T形帛画`、`I号墓`、`M1:23`、`第M1:23号墓`、`"X"形器`、`“X”形器`、`《兰亭序》摹本`、`郭店楚简《五行》`、`南宋 1127-1279`、`元 1368`、`永乐 1403`。
必须被清干净的：`青铜鼎（重 10kg）`→`青铜鼎`、`青铜鼎［Ding (food vessel)］`→`青铜鼎`、`松江府豆 (Dou, food vessel)`→`松江府豆`。

## 4. 变异清单（每个都应让套件变红）

- 收敛循环退化成单趟 → 定点用例红
- 剥离集合去掉 `\s` → 尾部用例红
- 去掉引号保护区 → 引号定名用例红
- 括号族缩到圆括号 → 未闭合括号用例红
- 切分去掉「须有边界」→ 编号保真用例红
- 「至少 N 个汉字」守卫改成 1 → **如果仍绿，就是没有载荷测试**
- 写入侧 `auto_category` 守卫改成 `>=1` → 单字自动锚点用例红
- 读侧复用路径去掉重判 → 「脏锚点不得让组变 ready」用例红
- 删除前不做引用重查 → 仍被引用的锚点被删（`still_referenced` 归零）用例红

## 5. 存量键重整（renormalise）

改了归一化规则 = 已有键全部变成孤儿。脚本字段固定：

- `--dry-run`（默认）/ `--apply`；`--apply` 单事务，失败整体回滚
- 逐行 `computed = key(row)`；`computed != stored` 才处理
- 目标键已存在 → **合并**：把草稿/组的 `anchor_id` 重指到目标行，再删旧行；不要 `UPDATE` 撞唯一键
- `locked_by_human = true` 的行**不动**，只报 `skipped_locked`
- **被已签发记录引用的键也不动，只报 `skipped_signed`**：合并要重指 `*_id`，而该 id 往往就在内容摘要里；重指之后导出报 stale、重签又被 `content_changed` 拒，等于把已签的产废掉。收集引用时连签发表一起查（`<表> join <signoff 表> on object_id`），命中整键跳过。单独验一条：签署 → 跑 `--apply` → 同一记录导出仍 exit 0；只看 `merged=N` 不算通过。
- 输出 `scanned / renamed / merged / skipped_locked / skipped_signed / unresolved`，二次运行必须全部为 0（no-op）
- 验收：生产库 `select count(*) where stored_key != computed_key` = 0，且随机抽 20 行手工比对

## 6. 读时闸门的三个落点

同一个「类别只能由机器在合法取值范围内给」的闸门，要在三处各自成立，少一处就是一个绕过：

1. **复用路径**：upsert 命中旧行 / `ensure_*` 快速返回 / 缓存命中——不重判就把脏行当合法（症状：组回到 `ready`）。
2. **状态迁移点**：`submit` / `sign` / `export` 各调一次；只靠写入时校验，闸门上线前建好的草稿仍带 `signable=true`。拒绝返回可操作原因，并断言拒绝路径**不写**签发记录。
3. **人工确认豁免**：`locked_by_human` 的行不参与自动判定，否则人唯一的补救入口被自己的闸门封死。必须真跑一遍「人工确认 → ready → 建卡 → 提交 → 签发 → 导出」。

修复脚本同理：`park 引用方 → 重查 → 才删`必须整体在**同一把锁**内（`LOCK TABLE ... IN SHARE MODE`），锁外先查后删会让等待期间新提交的组留在 `ready` 而锚点已删。注意旧用例常把竞态写成预期（`assert parked == 0`），修好后它必须变红——改断言，别迁就。

## 7. 复审轮的分级与收口

- 每轮复审任务书写死：**只有真实数据可达的输入才配 P1**，每条 finding 附一句「真实展签能不能产生它」。
- 要求复审方跑**真实数据等价性**：生产库全部真实标签（组数当场 `select count(*)` 数，别用上一轮报的数）的 `key(raw)` 与 `key(一次归一化后)` 全等；存量锚点 `stored != computed` 计数。
- 要求**变异自证**并附「变异后仍绿」的清单——那是测试缺口，不是通过。
- 父进程对每条 P1 先本地一行命令复现，再决定派不派修复；不复现就转发等于替复审方背书。
- 收口判据：一轮里所有新发现都不可达（真实数据无法产生）→ 记 backlog 合入，并保留不变量测试防止回退。
