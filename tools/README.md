# tools/ —— 被多个 skill 引用的共享工具

仓库里只有一份：`tools/<name>/`。装的时候（`install.sh`）自动展开到引用它的 skill 的 `scripts/<name>/`，
`from <name>…` 照旧能跑。装完 `tools/` 也在 `<config>/shared/open-skills/tools/` 留一份规范副本。

> 为什么是复制不是软链：ZeroClaw 扫描 skill 时拒绝软链（`symlinks are not allowed in installed skills`），
> 带链的 skill 会被整条跳过。所以仓库单一源码，安装时展开。

| 工具 | 被谁用 | 用法 |
|---|---|---|
| `office/` | `docx`、`powerpoint`、`xlsx` | `python scripts/office/validate.py out.docx`、`python scripts/office/soffice.py --headless --convert-to pdf x.docx` |

`office/` 里有：`soffice.py`（LibreOffice 包装，裸 `soffice` 在沙箱里会挂）、`validate.py`（OOXML XSD 校验）、
`helpers/`（opc 打包/解包、pptx 图表与版式）、`validators/`（docx/pptx 结构校验）、`schemas/`（1.2M 的 XSD）。

## 加新工具的三条规矩

1. 放 `tools/<name>/`，只放一份；不要在 skill 里再留副本。
2. skill 里用 `from <name>...` 或 `import <name>` 引用，`install.sh` 会扫出来自动复制进去
   （`tools/<name>/` → `<skill>/scripts/<name>/`）。不写 import 的（纯 CLI）就在 SKILL.md 里写绝对路径
   `~/.zeroclaw/shared/open-skills/tools/<name>/`。
3. 工具要能独立运行，不依赖某个 skill 目录里的东西——它是公共的。