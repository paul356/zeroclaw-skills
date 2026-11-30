# 认证先于读体：ASGI 探针与实现形状

适用：自带鉴权的服务里，要证明「未认证请求没有被读进内存/落盘」而不只是「回了 401」。同时也是修法模板。

## 1. 为什么依赖级鉴权不够

Starlette 处理请求的顺序是：路由匹配 → 读 body（若端点声明了 body / pydantic 模型）→ 解析依赖 → 进 handler。所以 `Depends(current_user)` 抛 401 的时刻，body 已经在内存里（小请求）或落盘（spooled 临时文件）了。对这一类攻击，401 与 200 的代价一样。

判据因此不是状态码，而是**下游 `receive` 被调用的次数**。

## 2. 探针骨架（不经过 HTTP 客户端）

```python
import asyncio

async def probe(app, path, headers, body=b"", method="POST"):
    msgs = [{"type": "http.request", "body": body, "more_body": False}]
    calls = {"receive": 0, "start": 0}
    out = []

    async def receive():
        calls["receive"] += 1
        return msgs.pop(0) if msgs else {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        if message["type"] == "http.response.start":
            calls["start"] += 1
            out.append(message["status"])

    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": method, "scheme": "http", "path": path, "raw_path": path.encode(),
        "query_string": b"", "root_path": "", "client": ("127.0.0.1", 1234),
        "server": ("testserver", 80), "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
    }
    await app(scope, receive, send)
    return out[0] if out else None, calls
```

断言矩阵（对**每条**业务路由跑一遍，含 `/openapi.json`、`/docs`、`/redoc`）：

| headers | 期望 |
|---|---|
| 无 `Authorization` | 401/403，`receive == 0` |
| `Bearer x`（形状对、凭证不存在） | 401，`receive == 0` |
| `Bearer <disabled user token>` | 401，`receive == 0` |
| `Bearer <shared token>` 打 reviewer-only 路由 | 403，`receive == 0` |
| 合法个人 token | 进入业务（`receive > 0`），结果由业务决定 |

写死单一路径的 guard 用例会漏掉后来新增的全部路由：枚举 `app.routes`，排除 health/login/静态白名单，逐条断言。

## 3. 中间件形状

```python
class GuardMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"] in PUBLIC_PATHS:
            return await self.app(scope, receive, send)
        user = authenticate(scope["headers"])          # 常量时间比较 / sha256(token) 查活跃身份
        if user is None:
            return await _reject(send, 401)            # 一次 send，绝不碰 receive
        if user.role not in allowed_roles(scope["path"]):
            return await _reject(send, 403)
        receive = _capped_receive(receive, send, limit=bounded_limit(scope["path"]))
        return await self.app(scope, receive, send)
```

要点：

- 认证在第一个 `receive` 之前；`_reject` 自己发 `http.response.start` + `body` 两次 send 就返回，不再调下游。
- 不要读 `scope["body"]`——ASGI 里不存在。要读 body 只能靠包装后的 `receive`。
- 上传路径与大 JSON 路径的上限分别取值（上传按批次累计 MB，JSON 按 1 MiB 量级），不要一刀切。
- 依赖级的角色校验仍然保留（纵深防御），但**不作为唯一防线**：依赖执行时机太晚。

## 4. body 上限的两条分支

- 缺 `Content-Length` → **411**（chunked 到非上传端点一律拒）。
- 声明超限 → **413**，在读第一块之前就回。
- 声明值撒谎（`Content-Length: 10` 实发 2 MiB）→ 包装 `receive` 累计计数，超限瞬间发 413 并置 `responded` 标志，后续字节直接丢弃。
- 断言：`start_count == 1`、无 500、无挂起（探针要带超时）。二次 `http.response.start` 是这类中间件最典型的缺陷。

## 5. 变异清单（每条都必须让 guard 变红）

1. 中间件降级成「只看 `Authorization` 前缀形状」→ 未认证 body 被读，`receive > 0`。
2. 去掉 body 上限 → 缺 `Content-Length` 的用例不再 411。
3. 上限改成恒不超 → 413 用例消失。
4. 让 `/docs` 绕过中间件 → docs 用例红。
5. 角色校验只比 `user_id`（去掉角色集）→ reviewer-only 路由用例红。

变异后先 `git diff --stat` 或 `grep -nF` 确认改到了文件，再跑用例；否则「存活」是假结论。

## 6. 收尾核查

- 合法 token 打业务路由必须仍能进（否则你把功能封死了，测试只看 401 发现不了）。
- 并发跑一批未认证请求后 `pg_stat_activity` 无残留连接、连接池回到 idle——上限/早退实现若有泄漏，这里能看到。
- 日志里不得出现 token 明文（含 `Authorization` 头回显、异常 traceback）。
