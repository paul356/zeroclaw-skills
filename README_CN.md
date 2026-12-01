# zeroclaw-pack

把 `skills/` 和 `tools/` 装进已有的 ZeroClaw 配置目录（默认 `~/.zeroclaw`）。

## 一步安装

### 方式 A：git clone（有网有 git）

```bash
git clone https://github.com/paul356/zeroclaw-skills.git
cd zeroclaw-skills && ./install.sh --restart
```

### 方式 B：zip（离线分发 / 对方没有 git）

先在仓库里生成 zip（**打包方**这一步不能省）：

```bash
./make-zip.sh                 # → zeroclaw-pack-YYYYMMDD.zip（当天日期）
./make-zip.sh --with-binary   # 可选：连本机 zeroclaw 二进制一起打进去
```

把 zip 发给对方，对方解压后一条命令：

```bash
unzip zeroclaw-pack-YYYYMMDD.zip -d ~/zeroclaw-pack
cd ~/zeroclaw-pack/zeroclaw-pack-YYYYMMDD && ./install.sh --restart
```

`install.sh` 自己解析 `$HOME/.zeroclaw`（或 `$ZEROCLAW_CONFIG_DIR`），不需要改任何路径，也不需要手动 sync / copy。只有装到非默认目录时才加 `--config-dir DIR`。

`make-zip.sh` 只打包当前目录内容（排除 `.git`、`*.zip`、`bridge.env` 等本机私有文件），不联网、不拉取；两种方式装出来的结果一致。

## 文件落到哪

| 包内路径 | 目标路径 | 说明 |
|---|---|---|
| `skills/<name>/` | `<config>/shared/open-skills/skills/<name>/` | 91 个 skill，实体目录 |
| `tools/<name>/` | `<config>/shared/open-skills/tools/<name>/` | 共享工具规范副本 |
| `tools/<name>/` | `<config>/shared/open-skills/skills/<skill>/scripts/<name>/` | 仅复制给引用它的 skill |
| — | `<config>/config.toml` 的 `[skills]` | 三个键，见下 |
| `mcp/bridge/` | `<config>/mcp/bridge/` | 可选，`--no-bridge` 跳过 |

写入范围只有以上位置。模型、通道、密钥、`risk_profile`、agent 身份文件（AGENTS / SOUL / …）、你本地独有的 skill 都不改动。改 `config.toml` 前备份为 `config.toml.bak-<时间戳>`，写入后用 `tomllib` 校验，失败则回滚。

## skills 如何嵌入

skill 放在全局层 `open_skills_dir` 下，目录结构固定为：

```
<config>/shared/open-skills/
└── skills/
    ├── docx/
    │   └── SKILL.md
    ├── xlsx/
    │   └── SKILL.md
    └── ...
```

`config.toml` 中对应：

```toml
[skills]
open_skills_enabled = true
open_skills_dir = "/home/<你>/.zeroclaw/shared/open-skills"   # 必须是绝对路径
allow_scripts = true
```

上面这段不用手写：`install.sh` 用 `$HOME` 解析出目标机的真实绝对路径写入（哪台机器就是哪台的 home，`root` 也一样），示例里的 `/home/<你>` 只是示意。

- 所有 agent 共用这一份，新建 agent 自动可见，不需要在 agent 配置里登记 `skill_bundles`。
- 同步用 `rsync -a`（无 rsync 时 `cp -a`），不带 `--delete`：只新增和覆盖，本地独有的 skill 保留。重复执行幂等。
- 以实体目录写入，不使用软链。
- `<agent>/workspace/skills/<name>/` 下的同名 skill 优先于全局版本。
- 升级时加 `--prune-workspace`，把与全局逐字节相同的旧副本移到 `shared/skills/_deleted/prune-<时间戳>/`，内容不同的保留。

## tools 如何嵌入

单一源码在 `tools/<name>/`，例如 `tools/office/`。安装时分两步：

1. 全量同步到 `<config>/shared/open-skills/tools/<name>/`。
2. 扫描每个 skill 下的 `*.py` / `*.sh`，匹配到 `from <name>…` 或 `import <name>` 的，就把 `tools/<name>/` 复制到 `<config>/shared/open-skills/skills/<skill>/scripts/<name>/`（目标先清空再复制）。

判定用的正则：`^[[:space:]]*(from|import)[[:space:]]+<name>([.[:space:]]|$)`。

不写 import 的纯 CLI 工具，在 `SKILL.md` 里直接写绝对路径调用：

```
python ~/.zeroclaw/shared/open-skills/tools/<name>/<script>.py
```

安装后 `tools/` 与各 skill 的 `scripts/` 下的 `*.sh`、`*.py` 会补可执行权限，`__pycache__` 与 `*.pyc` 不会同步。

当前共享工具：

| 工具 | 被哪些 skill 引用 |
|---|---|
| `office/` | `docx`、`powerpoint`、`xlsx` |

## 新增内容

新增 skill：

```bash
mkdir -p skills/<name>
# 写 skills/<name>/SKILL.md（以及 scripts/ 等）
./install.sh --restart
```

新增共享工具：

```bash
mkdir -p tools/<name>          # 只放一份，不在 skill 里留副本
# 在引用它的 skill 脚本里写 from <name>... / import <name>
./install.sh --restart
```

工具需要能独立运行，不依赖某个 skill 目录内的文件。

## 选项

| 参数 | 作用 |
|---|---|
| `--config-dir DIR` | 装进指定配置目录，默认 `~/.zeroclaw` 或 `$ZEROCLAW_CONFIG_DIR` |
| `--dry-run` / `-n` | 只列出会新增/更新多少项，不落盘 |
| `--restart` | 装完重启 daemon（skills 重新加载） |
| `--prune-workspace` | 清理各 agent workspace 里与全局相同的旧副本 |
| `--no-bridge` | 不碰 `mcp/bridge`，不修改 `config.toml` 的 MCP 部分 |

安装结束会打印自检信息：skill 数量、tools 列表、`office` 导入测试、`zeroclaw skills list`、`config.toml` TOML 解析结果。

## 打包

```bash
./make-zip.sh                 # 源码 + skills + tools + bridge
./make-zip.sh --with-binary   # 附带本机 zeroclaw 二进制
```

## 前提

- 目标机器已装 ZeroClaw，且 `<config>/config.toml` 存在。
- `python3`（3.11+ 才能做 TOML 校验，低版本只跳过校验）。
- 有 `rsync` 时用 rsync，没有则回退 `cp -a`。