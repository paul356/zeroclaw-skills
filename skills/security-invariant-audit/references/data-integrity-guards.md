# 数据驱动正文的完整性守卫

适用：内容以结构化卡片/条目存储，运行时按档位（brief/deep/…）挑字段，再用「引导语 + 值」拼成用户读到的正文。要证明的是「正文既不粘连，也不静默缺内容」。

## 三层断言（缺一层就有逃逸路径）

```python
# 1) 全量：不经过选择逻辑，直接看数据源
for card in cards:
    for key, val in card["facts"].items():
        assert val.strip(), f"{card['id']}.{key} 为空"
        assert val.rstrip()[-1] in "。！？；", f"{card['id']}.{key} 无终止符"

# 2) 选中序列快照：防静默回退到次级字段
EXPECTED = {  # (card_id, tier) -> tuple(keys in order)
    ("card_a", "brief"): ("name", "dynasty_detail", "form"),
    # ...
}
assert tuple(f["key"] for f in select(card, tier)) == EXPECTED[(card["id"], tier)]

# 3) 组合点：每条引导语前必须是终止符或串首，整串以终止符收尾
for tier in TIERS:
    text = build(card, tier)["text"]
    assert text.rstrip()[-1] in "。！？"
    for lead in model.FACT_GROUPS:            # 从被组装模块实时读，不抄常量
        pos = text.find(lead)
        while pos != -1:
            assert pos == 0 or text[pos - 1] in "。！？；", f"粘连于 {text[max(0,pos-8):pos+8]}"
            pos = text.find(lead, pos + 1)
```

要点：

- 第 1 层覆盖**影子字段**（正文中永远不出现的低优先级字段）——它在高优先级字段缺失时才会顶上，只遍历正文永远看不到它。
- 第 2 层是唯一能发现「字段被清空 → 选择函数静默回退」的断言；没有任何现象层断言能看见它（正文依然通顺）。
- 第 3 层的 `pos == 0` 分支要配一条「串以引导语开头是合法的」用例，否则会误报第一条。
- 数据源为空时第 1 层会空转：先断言 fixture 数量（`len(cards) == N`），否则删光数据也是绿的。

## 变异矩阵（每一条都必须红）

| 变异 | 期望被哪层抓住 |
|---|---|
| `card.facts.form = ""` | 第 1 层（非空）+ 第 2 层（序列少一项） |
| `del card.facts["name"]` | 第 2 层 |
| 中间条去掉句末「。」 | 第 1、3 层 |
| **末条**去掉句末「。」 | 第 1 层 + 整串收尾断言（不产生粘连，最易漏） |
| 影子字段改成无终止符的句子 | 第 1 层 |
| 把引导语常量换一套 | 第 3 层（若常量是抄进测试的，这条会绿 → 检查器硬绑了旧文案） |
| 选择函数改成始终返回全部字段 | 第 2 层 |

## 父进程自证脚本骨架（不复制被测断言）

```python
import copy, sys
sys.path.insert(0, "backend")
import tests.test_guard as T          # 被测测试模块

orig = T._card

def red(name, mutate, card_id, **kw):
    def patched(i):
        c = copy.deepcopy(orig(i))
        if i == card_id:
            mutate(c)
        return c
    T._card = patched
    try:
        getattr(T, name)(**kw)
    except AssertionError as e:
        print(f"RED  {card_id}: {str(e)[:110]}")
    else:
        print(f"GREEN(逃逸!) {card_id}")
    finally:
        T._card = orig
```

对每个变异调用一次；全部 RED 才算这条守卫有鉴别力。测试模块里的加载器若是模块级常量（`CARDS = load_all()`），改成函数式 `_card(id)` 才可 patch —— 这是可测性要求，写进任务书。

## 任务书里要钉的验收句式

- 「贴出 N 个变异实验的**原始输出**，不接受『测试通过』作为完成声明」。
- 「快照必须是当前 HEAD 的真实取值，逐条可核对，不得手编」。
- 「只加测试、零生产代码改动」——数据修复类补测不授权改实现，否则测试会追着新实现写、且掩盖真实回归。
- 文档精度类改动要逐条对数据核实后再改（引用的是哪一条来源、字段优先级），不要按「读起来更顺」重写。
