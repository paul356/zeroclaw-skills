# zeroclaw-pack —— 解压，一条命令，装进现有 ZeroClaw

```bash
unzip zeroclaw-pack-$(date +%Y%m%d).zip && cd zeroclaw-pack-*
./install.sh --restart
```

就这一步。装完所有 agent（包括以后新建的）都能用这 91 个 skill，不用再逐个登记。

## 装了什么

| 动作 | 落到哪 |
|---|---|
| 91 个 skill | `<config>/shared/open-skills/skills/<name>/SKILL.md` |
| 共享工具（`office/` 等） | `<config>/shared/open-skills/tools/` |
| 共享工具 → 用到它的 skill | `<skill>/scripts/office`（自动扫 `from office…` 生成，**复制**不是软链） |
| `[skills]` 配置 | `config.toml`：`open_skills_enabled` / `open_skills_dir`（绝对路径）/ `allow_scripts` |
| bridge MCP（可选） | 只在没有时追加，补 `web_search` / `web_extract` / `execute_code` / `process` |

**不动的**：模型、通道、密钥、risk_profile、agent 身份文件（AGENTS/SOUL/…）、你本地独有的 skill。
改 `config.toml` 前备份成 `config.toml.bak-<时间戳>`，写完用 tomllib 校验，不过就回滚不落盘。

## 为什么是 `open-skills`（而不是 skill_bundles）

| 方案 | 一份拷贝 | 新 agent 要不要再配 |
|---|---|---|
| `[skill_bundles.main]` + 每个 agent 写 `skill_bundles = ["main"]` | 是 | **要**，不写就完全看不到（实测） |
| `[skills] open_skills_dir`（本包默认） | 是 | **不用** |
| 每个 agent `workspace/skills/` 各拷一份 | 否，N 份 | 要 |

`open_skills_dir` 必须是绝对路径，结构是 `<dir>/skills/<name>/SKILL.md`。
注意：`workspace/skills/` 里的同名 skill 会覆盖全局版本；内容不同则两份都出现。
从老路子（逐 agent 复制）升级时用 `./install.sh --prune-workspace`，把与全局**逐字节相同**的副本
移到 `shared/skills/_deleted/prune-<时间戳>/`（不是 `rm`），你改过的一律保留。

## 共享工具为什么单独放

`docx`、`powerpoint`、`xlsx` 以前各带一份 1.2M 的 `office/`（XSD + 校验器 + soffice 包装），
三份逐字节相同。现在仓库/zip 里只有 `tools/office/` 一份，装的时候按引用自动展开到各 skill 的
`scripts/` 下，`from office.helpers import ...` 照旧能跑。加新工具见 [tools/README.md](tools/README.md)。

- **装完是复制，不是软链**：ZeroClaw 会跳过带软链的 skill（`symlinks are not allowed in installed skills`，
  实测那 3 个 skill 直接从列表里消失）。所以 `tools/` 是唯一源码，安装时展开成实体目录。
- 旧版留下的实体 `skill/scripts/office` 会被新版本覆盖（内容是同一份）。

## 常用

```bash
./install.sh --dry-run            # 只看会改什么
./install.sh --config-dir DIR     # 装进别的配置目录（默认 ~/.zeroclaw）
./install.sh --restart            # 装完重启 daemon
./install.sh --prune-workspace    # 升级时清掉重复副本
./install.sh --no-bridge          # 连 config.toml 都不改，只装 skills + tools
```

幂等：重复跑只新增/更新，`rsync -a` 不带 `--delete`，你本地独有的 skill 不会被删。

## 打包

```bash
./make-zip.sh                 # 源码 + skills + tools + bridge
./make-zip.sh --with-binary   # 附上本机的 zeroclaw 二进制
```

## 前提

目标机器上已经装好 ZeroClaw（`~/.zeroclaw/config.toml` 存在）。这个包只往里加 skills 和 tools。