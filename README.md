# zeroclaw-pack —— 解压完只要一条命令

两种装法，按"这台机器上有没有 ZeroClaw"选，都是一条命令：

```bash
unzip zeroclaw-pack-20261201.zip && cd zeroclaw-pack-20261201

./install-existing.sh        # A. 已有 ~/.zeroclaw，把 skills+bridge 装进去（用你现在的模型/通道/密钥）
./start.sh                   # B. 没有 ZeroClaw 或想独立并存，自带 home/ 起一套
```

两种都幂等，重复跑没有副作用；`--dry-run` 可以先看会改什么。

## A. 融入现有 ZeroClaw（`install-existing.sh`）

| 动作 | 落到哪 |
|---|---|
| 91 个 skill | `<config>/shared/open-skills/skills/` + `[skills] open_skills_enabled/open_skills_dir`（**全局层，所有 agent 共享**） |
| 身份文件 | 同目录，缺哪个补哪个，已有的一律不覆盖（`--force-docs` 才覆盖） |
| bridge MCP | `config.toml` 里**没有才追加**，已有就跳过；模型/通道/risk_profile 一个字节不动 |

```bash
./install-existing.sh --dry-run             # 只看会改什么
./install-existing.sh --restart             # 装完顺手 systemctl --user restart zeroclaw
./install-existing.sh --prune-workspace     # 从旧版升级：清掉各 agent 里的重复副本
./install-existing.sh --mode workspace      # 退回老路子（每个 agent 各拷一份）
```

### 为什么用 `open-skills` 而不是 `skill_bundles`（实测对比）

| 方案 | 一份物理拷贝 | 新加的 agent 要不要再配 | 结论 |
|---|---|---|---|
| `[skill_bundles.main]` + `agents.<a>.skill_bundles = ["main"]` | 是 | **要**，不写就完全看不到（实测 a2 只加载内置 skill） | 目录共享 ≠ 全员生效 |
| `[skills] open_skills_enabled + open_skills_dir` | 是 | **不用**，新建 agent 直接就有 | ✅ 默认走这条 |
| `<agent>/workspace/skills/` 逐 agent 复制 | 否，N 份 | 要，每个 agent 各拷一份 | 兜底 `--mode workspace` |

`open_skills_dir` 必须是**绝对路径**，且目录结构是 `<dir>/skills/<name>/SKILL.md`
（直接把 `<name>/SKILL.md` 放在 `<dir>/` 下面扫不到）。`workspace/skills` 里的同名 skill
会覆盖全局版本；两边内容不同则两份都出现，所以第一次切换时用 `--prune-workspace`
把与全局**逐字节相同**的旧副本挪到 `<config>/shared/skills/_deleted/prune-<时间戳>/`（不是 `rm`），
改过的一律保留。

`rsync -a` 不带 `--delete`，你本地独有的 skill 不会被删。配置改动前会备份成
`config.toml.bak-<时间戳>`，写完再用 tomllib 解析校验，校验不过直接回滚不落盘。

> 加进去的 skills 要重启 daemon 才会加载：`--restart` 或 `systemctl --user restart zeroclaw`。

首次运行会问一次模型 API key（也可先在 `pack.env` 里填好），然后直接起 daemon。
**没有 sync、没有 copy、没有手改路径。** 包解压到哪，路径就算到哪。

## 一条命令里自动做完的事

| 原来要手动做的 | 现在 |
|---|---|
| 把 skills 拷到 `agents/<agent>/workspace/skills` | **零拷贝**：skill 随包躺在 `home/shared/skills/main/`，配置里用 `skill_bundles` 注册，运行期不复制 |
| 改 config.toml 里的绝对路径 | 模板渲染，`{{PACK}}/{{HOME}}/{{PY}}` 按当前位置替换 |
| 生成 bridge.env、写 workdir/proxy | 按包路径生成，workdir 指向本包 workspace |
| 判断有没有 cua-driver / 要不要那一段 | 探不到就整段不生成，daemon 照常起 |
| 配置 lark 通道 | `pack.env` 有 app_id/secret 才生成，没有就不生成 |
| 建 state/data 目录、开权限 | 自动，`config.toml` / `pack.env` 600 |
| 装开机自启 | `./start.sh --service` |

## 目录

```
zeroclaw-pack/
├── start.sh              # 唯一入口
├── make-zip.sh           # 打发行包（--with-binary 可带上 zeroclaw 二进制）
├── pack.env.example      # 唯一需要填的文件
├── template/             # config.toml 模板 + 可选片段（cua / lark / peer_group）
├── scripts/render.py     # 渲染器：替代所有手工 sync/copy
└── home/                 # 便携运行家：ZeroClaw 的 --config-dir
    ├── shared/skills/main/  # 91 个 skill，就住在这里，不复制、不同步
    ├── agent-template/   # AGENTS.md / SOUL.md / IDENTITY.md … 首次运行补进 workspace
    └── mcp/bridge/       # 纯标准库 MCP：web_search / web_extract / execute_code / process
```

`home/` 就是 ZeroClaw 的 `--config-dir`：`config.toml`、`data/`、`state/` 全在里面。
所以这套东西**不和机器上已有的 `~/.zeroclaw` 打架**，可以直接并存、可以整体搬走。

## 常用

```bash
./start.sh              # 前台跑（Ctrl-C 停）
./start.sh --bg         # 后台跑，日志 logs/daemon.log
./start.sh --status     # 看状态（只读）
./start.sh --stop       # 停后台实例
./start.sh --service    # 装成 systemd/launchd 用户服务
./start.sh --force      # 重写 config.toml（丢手工改动）
```

同机跑第二份：在 `pack.env` 里改 `GATEWAY_PORT` 和 `AGENT_NAME`。

## 两个必须知道的限制

1. **`--service` 的单元名固定为 `zeroclaw.service`**，一台机器只能注册一份；
   已有 `~/.zeroclaw` 服务的机器请用 `--bg` 或前台跑。
2. **`start.sh`（独立模式）走 `skill_bundles`，`install-existing.sh` 走 `open-skills`**：
   独立模式下配置和 skills 都在包内、会整体搬家，所以用相对路径的 `[skill_bundles.main] directory = "shared/skills/main"`
   最省事。但要记住：bundle 只有被 `agents.<a>.skill_bundles` 列出才生效，**后加的 agent 不会自动继承**。
   想让"所有 agent（含以后新建的）都自动有"，就用 `open-skills`（`install-existing.sh` 的默认行为），
   代价是 `open_skills_dir` 只能写绝对路径。校验方法：`zeroclaw skills list --agent <a>`。
3. **key 是明文写进 `config.toml` 的**（ZeroClaw 的 `enc2:` 封装绑定本机 `.secret_key`，
   搬机器必然解不开，所以只能用明文）。两个文件都已 chmod 600 并 gitignore，
   打包脚本也不会带上它们 —— 别把运行中的 `home/` 直接发给别人。

## 分发

```bash
./make-zip.sh                # 约 3MB，对方需要已有 zeroclaw
./make-zip.sh --with-binary  # 约 50MB，对方什么都不用装（Linux x64）
```