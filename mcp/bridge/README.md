# bridge — ZeroClaw 缺失能力的 MCP 桥

一个**只用 Python 标准库**的 MCP server，补 ZeroClaw 自身没有的四个工具：

| 工具 | 作用 | 为什么需要 |
|---|---|---|
| `web_search` | 搜索，返回 title/url/snippet | ZeroClaw 无内置搜索 |
| `web_extract` | 抓网页转可读文本（JS 页面回落本地 Firecrawl 渲染） | 同上 |
| `execute_code` | 起子进程跑一段 python/bash，拿回 exit code + stdout/stderr | `shell` 只适合一次性命令，不适合"把代码当数据传" |
| `process` | 后台进程：spawn / poll / write / kill / list | 长任务需要跑一次、之后多次查看 |

工具名在会话里带 server 前缀：`bridge__web_search`、`bridge__execute_code` …

## 为什么不是"搬 Hermes 的 Python 工具"

`porting/hermes-tools/` 那 395 个文件是 Hermes 的**运行时内部**（approval、session store、gateway、bot 投递），
跟它的 config/数据库/异步运行时深度耦合，搬过来只能改写成另一个项目。
真正能独立存在的，就是上面这四个；它们的语义按 ZeroClaw 的工具习惯重写，代码在本目录里自持。

## 安装

```bash
cd ~/.zeroclaw/mcp/bridge
./install.sh            # 查 python3.9+、生成 bridge.env、跑自测
```

没有 venv、没有 pip、没有编译。`server.py` 是唯一实现文件。

## 配置

已写进 `~/.zeroclaw/config.toml`：

```toml
[[mcp.servers]]
name = "bridge"
transport = "stdio"
command = "/usr/bin/python3"
args = ["/home/<你>/.zeroclaw/mcp/bridge/server.py"]   # 实际值由 install.sh 按目标机写入
tool_timeout_secs = 180

[mcp_bundles.bridge]
servers = ["bridge"]
```

并在 agent 的 `mcp_bundles` 里加了 `"bridge"`。改完重启 daemon：

```bash
systemctl --user restart zeroclaw        # 或 ./reload-zeroclaw.sh
```

## 设置：`bridge.env`

`bridge.env` 是**本机**配置，已 gitignore；模板见 `bridge.env.example`。
真环境变量优先于文件。

| 键 | 说明 |
|---|---|
| `BRIDGE_PROXY` | 出口代理。DuckDuckGo 会拦数据中心 IP（返回 202 空页），走代理或换后端 |
| `BRIDGE_FIRECRAWL_URL` | 本地 Firecrawl，默认 `http://localhost:3002`。**首选搜索后端**，无需 key |
| `BRIDGE_SEARCH_BACKEND` | `auto`（默认：firecrawl → ddg → tavily → brave）或写死一条链 |
| `TAVILY_API_KEY` / `BRAVE_API_KEY` | 可选，键值后端 |
| `BRIDGE_WORKDIR` | `execute_code` / `process` 的默认工作目录 |
| `BRIDGE_HTTP` | `auto`（默认优先 curl）或 `urllib` |

搜索走 curl 而不是 urllib 是刻意的：同一请求 urllib 会被 DDG 判成机器人（202），curl 能过。
`auto` 下没有 curl 才回落 urllib。

## 自测

```bash
python3 server.py --selftest     # 四个工具各跑一遍，输出 JSON，非 0 退出码表示有失败
python3 test_protocol.py         # 握手 / tools/list / tools/call / 未知工具 / ping
```

## 已知限制

- **串行**：请求一条一条处理（MCP 客户端本来就按 pending map 逐个发）。`execute_code` 跑满超时期间，`process poll` 会排队。
- **无 vision**：图片理解要模型侧支持，不在这里编。图像元数据用 `image_info`。
- **`process` 状态只在内存里**：daemon 重启后 id 失效，不落盘。
- **搜索依赖外部**：firecrawl 是本机 docker 服务，没起就退到 DDG（要代理）或 API key。

## 以后移植进 Rust fork

两条路，按需选：

1. **sidecar 不动**：fork 里把本目录打进发行包（或 `zeroclaw mcp install bridge` 拉取），
   二进制外挂一个 python 进程。改动最小，代价是运行时需要 python3。
2. **翻译成 Rust native tool**：`execute_code`/`process`/`web_extract` 都能直译到
   `zeroclaw-tools`；只有搜索的协议适配（firecrawl/ddg）需要单独一个 client。
   这条路做完就不再有 python 依赖。

代码尽量按"一个工具一个函数 + 一个 handler 表"组织，就是为了第 2 条路好逐个搬。