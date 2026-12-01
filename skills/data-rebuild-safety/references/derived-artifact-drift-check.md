# 派生数据集的漂移闸（`--check` + CI + 负例测试）

适用：仓库里提交了一份「由源数据生成」的产物（脱敏数据集、导出包、生成代码、清单索引），而它的源会继续变动。目标不是重新设计产物，是让「产物与源不同步」变成 CI 可判定的红。

## 1. `--check` 必须复用生产构建函数

```python
def check(source_dir: Path, out_dir: Path) -> int:
    with tempfile.TemporaryDirectory(prefix="demo-check-") as tmp:
        trees = build(source_dir, Path(tmp))       # 同一个 build()，不是第二套实现
        _write_manifest(Path(tmp) / "manifest.json", _manifest_core(trees))
        expected = _tree_digests(Path(tmp))
    actual = _tree_digests(out_dir) if out_dir.is_dir() else {}
    ...
```

第二套实现会与真构建行为分叉，于是闸口只验证了闸口自己。校验路径与发布路径共用一个 `build()`，是这条闸唯一的意义。

## 2. 比对语义

- **内容哈希，不看 mtime**：逐文件 sha256，路径用 `relative_to(root).as_posix()`，`sorted()` 遍历保证确定性。
- **只剔除显式枚举的非确定字段**，并逐个说明理由。典型是 `manifest.json` 的 `generated_at`：读取 JSON、`pop("generated_at")`、`json.dumps(..., sort_keys=True, ensure_ascii=False)` 后再哈希。禁止「忽略整个 manifest」这类宽比对——那会把真正的字段漂移一起放过。
- **目录缺失 = 全部 MISSING**（`actual={}`），退出 1，不是 0 也不是崩溃。
- **输出三分法** `MISSING / EXTRA / CHANGED`，各自计数，清单截断到前 N 条（如 20）+ 总数 + 重建命令。CI 日志要能直接看懂「多了什么、少了什么」，而不是只看到 hash 不等。

## 3. 确定性是闸的前提

若同一源两次构建字节不同（set/dict 迭代顺序、时间戳、随机 id），闸会天天假红，然后被人加重试或跳过。先让构建确定：排序遍历、固定序列化参数、把时间戳收敛成唯一一个可剔除字段。对应测试：两次全新构建，目录哈希相同。

## 4. 三条测试

1. 对当前仓库跑 `--check` → exit 0（证明仓库是同步的）。
2. 漂移负例 → 改一个产物文件得 CHANGED/exit 1，删一个得 MISSING/exit 1（证明闸有判别力）。
3. 确定性 → 两次构建哈希相同。

第 2 条要在临时副本里做，别把工作区弄脏再 `git checkout --` 了事。

## 5. 接进 CI 与文档

- CI 在跑测试的同一个 job、同一个 working-directory 里加一步 `python -m scripts.<builder> --check`，放 pytest 前后皆可；失败即 job 红。
- 文档补三行：源改动后**必须**重建产物、CI 会校验、失败时跑什么命令修。

## 6. Pitfalls

- **不要在同一轮里「顺手重生成产物」把漂移抹平。** 产物与重建不一致时先报告差异（文件数、前几个 CHANGED 字段），由人决定是生成器错了还是提交的产物旧了。静默重生成会把判定标准降低到「和现状一样」。
- **别只校验产物文件、漏掉标记文件。** 演示/生产模式的判定常靠一个标记文件（如 `.demo-dataset`）；它被删掉时运行时会静默走错分支。让 `build()` 也生成它，闸就顺带覆盖了。
- **验收要贴两端真实输出**：`--check` 的 rc=0 行，和漂移负例的 rc=1 差异清单。只说「已加校验」等于没验。
