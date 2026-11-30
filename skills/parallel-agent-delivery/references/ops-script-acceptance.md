# 运维入口脚本：验收清单

适用：把若干 stage 脚本串成「一条命令」的生产入口（`pipeline.sh`、`deploy.sh`、`export.sh` 一类）。这类脚本的 bug 不在算法里，全在参数、退出码、日志和前置校验上，而自测很容易只覆盖 happy path。

## 一、参数

- **每个参数先问「它有资格传给哪些 stage」**。同一批 stage 里只有一个接受 `--limit` 时，把它透传给全部会让其余 stage 直接报参数错。任务书里逐 flag 写作用域，测试断言「该 stage 的 argv 含它、其余 stage 的 argv 不含它」——只跑一次成功路径看不出这个问题。
- **列表参数不要 `for item in $LIST`**：未加引号 + `IFS=,` 会让 shell 做路径名扩展，`--exhibits 'gui_*'` 把 cwd 里叫 `gui_real_file` 的文件当成 ID 送进写库路径。做法：here-string + `while IFS=, read -r x` 逐个赋值，再逐项白名单校验（`[[ $x =~ ^[A-Za-z0-9_-]+$ ]]`），非法即拒绝。测试里在临时 cwd 造一个与通配符同名的文件，断言脚本拒绝而不是把它当 ID。
- **`--from <stage>` 的前置校验必须 fail-closed 且指名缺口**：没有持久化的通过记录时，重跑前置检查（`check_redlines --fail-on-hit` 这类）而不是「假定之前跑过」；报错要写出缺哪个 stage 的哪个产物，不能只说「前置未满足」。
- 分发到子命令的剩余参数用 `--` 之后原样透传，并在 `--dry-run` 打印时用 `%q` 转义——直接把待执行命令 `echo` 出来，带空格的参数会看不出真实切分。

## 二、退出码与串行

- **退出码是契约**：首个失败 stage 的码原样透传，后续 stage 不执行；preflight 的「配置/连库失败」与「红线命中」要区分（如 2 vs 1），否则运维会照着错误方向改内容。文档里写清每个码的含义。
- 测试要断言精确码（`== 1`），`!= 0` 会被「把 1 改成 2」这种变异骗过。
- 每个 stage 失败后必须留下可判读的日志（阶段号 + 完整 argv + 尾部 20 行），且**不吞退出码**：`cmd | tee log` 在无 `pipefail` 时返回 tee 的码，加 `set -o pipefail` 或用 `PIPESTATUS`。

## 三、dry-run 与幂等

- `--dry-run` 断言的是「零副作用」：不建表、不写库、不移动文件、不生成 wav。验收方式不是读输出文字，而是在临时 cwd 跑完 `--dry-run` 后断言目录树与开始时逐项相同（`find . -newer <marker>` 为空）。
- 重复执行的语义写死并测试：已发布的条目应打印 `SKIP` 而不是重发或报错；已存在的产物应校验后跳过。

## 四、跑脚本测试时的两件事

- **仓库 `conftest.py` 有连库 autouse fixture 时，纯脚本测试会被环境拖死**：表现为 setup error、跟你改的代码无关。先用 `pytest --noconftest <file>` 单跑证明测试本身成立；但必须在 CI（有真库）里再跑一次，确认 conftest 存在时仍绿——否则「本地 --noconftest 绿、CI 红」会在 PR 阶段才暴露。
- 脚本类测试尽量在临时目录 + 假 `docker`/`curl`/`psql` 上跑（PATH 前置一层 stub），不要打真实宿主机；stub 记录 argv 供断言，是「有没有真的调用」的唯一证据。
