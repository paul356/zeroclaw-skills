# 脱敏正则的绕过矩阵与审计代码

审计「编号/域名/密钥零泄漏」时按此表逐行跑一遍，每行给 `输入 → 实际输出`。

## 一、必须被切掉的形态（漏一条就是 P2，出现在真实链路里则升级）

| 类别 | 输入 | 为什么容易漏 |
|---|---|---|
| 裸域名 | `shanghaimuseum.net` | 只写了带 `https://` 的正则 |
| 大小写 | `HTTPS://WWW.Domain.NET/a/ID1` | 正则忘了 `re.IGNORECASE` |
| 子域/端口/查询串 | `m.domain.cn:8080/a?id=ID1` | 只锚定了 `www.` 或无端口的形态 |
| 协议相对 | `//domain.net/a/ID1` | scheme 写成必需项 |
| 中文标点紧贴 | `见domain.net，后` | 右边界用了 `\b`，或尾字符类混进中文标点 |
| 同 token 在别的主机 | `https://mirror.example.com/pg/ID1` | 只锚定官方域名，token 规则又被 `/` 左边界挡住 |
| 相对路径 | `/article/id/ID1` | 同上；采集端规范化 URL 后最常见 |
| URL 编码 | `domain%2Enet` | 字面量 `.` 不匹配 `%2E` |
| 方括号点 | `domain[.]net` | 反爬/防泄露写法 |
| 全角标点分隔 | `domain。net` | 中文输入法/OCR 产物 |
| 空格点 | `domain . net` | 复制粘贴断行 |
| 零宽字符 | `doma\u200bin.net` | 不可见字符插桩 |
| 全角字母 | `ＣＩ０００５４２１４` | `\d` 吃全角数字，但字面量 `CI` 不吃全角字母 |
| 小写编号 | `ci00054214` | 编号正则没加 IGNORECASE |
| 拆分 | `CI 00054214` / `CI-00054214` | 「不做模糊猜测」是合理取舍，但报告要写明这是已知不覆盖 |

## 二、必须原样保留的形态（误伤同样是缺陷）

`notdom.net/x`、`adom.net/x`、`SCI00054214`、`（来源：机构中文名）`、`example.com/a`、纯正文、`specific 12345678`。
断言用 `is`（同一对象），不是 `==`——「无命中逐字节不变」通常是别的回归测试的基线。

## 三、变异插件（判定守卫是否真有载荷）

```python
# /tmp/mut_plugin.py —— 关键：补丁放在 sessionstart，不要在 import 期 import app.*
def pytest_sessionstart(session):
    import app.llm as m
    m._sanitize_material = lambda t: t   # 换成恒等函数
```

```bash
PYTHONPATH=/tmp .venv/bin/python -m pytest tests/test_x_leak.py -q -p mut_plugin
```

判读：仍绿的守卫分三类——① 合成单测（应有、只验证函数本身）；② 扫盘守卫（**本该红**，绿即构造性成立）；③ 端点守卫（fixture 用假文本时同样恒真）。报告里把 ②③ 的数量写清楚。

## 四、字段归属统计（证明扫盘是否构造性成立）

```python
import json, re
from pathlib import Path

def walk(node, path=""):
    if isinstance(node, dict):
        for k, v in node.items():
            yield from walk(v, f"{path}.{k}")
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from walk(v, f"{path}[{i}]")
    elif isinstance(node, str):
        yield path, node

tally = {}
for f in Path("content").rglob("*.json"):
    for p, s in walk(json.loads(f.read_text(encoding="utf-8"))):
        if TOKEN.search(s):
            key = re.sub(r"\[\d+\]", "[]", p)   # 数组下标归一化
            tally[key] = tally.get(key, 0) + 1
```

输出形如 `{facts[].source_chain[].url: N, ci_code: M, source_url: K}`——若全部落在不参与渲染的键上，直接判定「扫盘与净化器无关」。

## 五、端到端串联（把两个 P1 拼成一条链）

```
未净化的 user_text → 组装函数 → prompt 含 token
                            ↓
             模型可能回读 → 输出侧无 re.sub/过滤 → 响应 text / TTS 直接下发
```

验证输出侧：`grep -rn "re.sub\|\.replace(" app/routers/`。0 命中且 response schema 含 `text` 字段即可断言链路成立。
