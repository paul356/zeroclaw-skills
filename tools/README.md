# tools/ —— 被多个 skill 引用的共享工具

装到这里：`<config>/shared/open-skills/tools/`（默认 `~/.zeroclaw/shared/open-skills/tools/`）。
**一份物理拷贝**，哪个 skill 要用就在自己的 `scripts/` 下挂一条指向它的软链，不复制、不改 import。

| 工具 | 被谁用 | 用法 |
|---|---|---|
| `office/` | `docx`、`powerpoint`、`xlsx` | `python scripts/office/validate.py out.docx`、`python scripts/office/soffice.py --headless --convert-to pdf x.docx` |

`office/` 里有：`soffice.py`（LibreOffice 包装，裸 `soffice` 在沙箱里会挂）、`validate.py`（OOXML XSD 校验）、
`helpers/`（opc 打包/解包、pptx 图表与版式）、`validators/`（docx/pptx 结构校验）、`schemas/`（1.2M 的 XSD）。

## 加新工具的三条规矩

1. 放 `tools/<name>/`，只放一份；不要在 skill 里再留副本。
2. skill 里用 `from <name>...` 或 `import <name>` 引用，`install.sh` 会扫出来自动挂软链
   （`<skill>/scripts/<name> -> tools/<name>`）。不写 import 的（纯 CLI）就在 SKILL.md 里写死绝对路径。
3. 工具要能独立运行，不依赖某个 skill 目录里的东西——它是公共的。