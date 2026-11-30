---
name: schema-constraint-retirement
description: "Use when dropping or narrowing a DB constraint in a re-runnable chain."
---

# 拆约束（DB 层）：从门禁降级为标注

用户说「这个字段/签名/审核人只作标注，程序上不要有什么区别」时，落地分两层：**代码层**（筛选、放行、跳过点，见 `security-invariant-audit` 的「反向不变量」）和**DB 层**（约束）。本文只管 DB 层。DB 层最省事的做法是「新迁移里 `DROP CONSTRAINT`」，而这一步在**无版本表的迁移执行器**里几乎必然留坑。

## 步骤

### 1. 先读执行器，判「迁移是否会被重复执行」

```
read migrations/run.py          # 有没有 schema_migrations / 版本表
```

没有版本表 = 每次启动把**全部**文件按文件名字典序重跑一遍，单事务。此时任何「只在第一次运行时成立」的推理都是错的：老迁移里的**幂等补丁**（`DO $$ … ADD CONSTRAINT … EXCEPTION WHEN duplicate_object`）会跑在你的 `DROP` 之前。

判据：`DROP` 之后，库里一定会合法地出现**旧规则不允许的行**（这就是本次改动的目的）。于是下一次运行：老迁移 `ADD CONSTRAINT` 校验存量行 → `CheckViolation` → 整笔事务回滚 → 你的新迁移根本没执行。单测全绿，部署与 CI bootstrap 必炸。

### 2. 把老迁移的补丁改成条件式

```sql
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM <table>
                   WHERE <新规则允许、旧规则不允许的谓词>) THEN
        ALTER TABLE <table> ADD CONSTRAINT <name> CHECK (<old predicate>);
    END IF;
EXCEPTION
    WHEN duplicate_object THEN NULL;
    WHEN check_violation THEN NULL;   -- 见第 3 条，需配注释
END $$;
```

guard 谓词必须是旧 CHECK 谓词的**逻辑否定**，逐字对照写一遍（`status <> 'published' OR (a IS NOT NULL AND b IS NOT NULL)` 的违约集是 `status = 'published' AND (a IS NULL OR b IS NULL)`）。谓词不等价会出现两类隐性错误：该跳过时补约束（炸）、该补时跳过（遗留库悄悄失去约束）。

### 3. 关掉 guard 与 ADD 之间的 TOCTOU，并写明放宽异常的语义

guard 的 `SELECT` 拿 `ACCESS SHARE`，不挡 INSERT。若恰在这两步之间有发布脚本提交了一条新规则允许的行，`ADD CONSTRAINT` 校验失败、事务回滚。两种改法：

- 在 guard 前 `LOCK TABLE <table> IN SHARE ROW EXCLUSIVE MODE;`（语义最干净）
- 或把异常处理放宽到 `WHEN check_violation THEN NULL`（最小改动）

选后者必须在注释里写死语义：「捕获 `check_violation` 表示 guard 与 ADD 之间出现并发写入，跳过补约束，与 guard 判定一致」——否则后来者会读成静默掩盖其他错误。

### 4. 单独立一条用例测「单独执行这一份迁移」

链式跑完时，后一条迁移会在同一事务里把刚加的约束再 DROP 掉，所以这段 ADD 在整链语义下**永远是死分支**，整链测试对它零鉴别力（把 guard 改成 `IF FALSE`，迁移测试照样全绿）。

补一条用例：干净行的表上先 `DROP CONSTRAINT` → **只执行这一份文件** → 断言约束回到库里（读 `pg_get_constraintdef`，断言语义不只断言名字）→ 插入新规则不允许的行必须 `CheckViolation`。用随机库名的临时库，`finally` 里 terminate + `DROP DATABASE`，不污染共享测试库。

同时在 SQL 上方留一行注释说明「本块在整链迁移里看似空转，只在本文件单独执行时生效」，否则下一个人按死代码清理，遗留库就再也补不回约束。

### 5. 新迁移与 down

- 新迁移只 `DROP CONSTRAINT`，列保持可空，不删列、不改历史行；命名 `00NN_drop_<约束名>.sql`，与既有编号连续（撞号先解决再加，`grep -rn` 旧文件名必须 0 命中）。
- down 是**独立的 `.down.sql`**：把约束加回去。在有违约行的库上它必然 fail-closed（`CheckViolation`），这是正确行为——必须在 PR 里写清「有违约行时 down 拒绝执行，清干净后可成功」，不要写成「down 可用」。
- **down 删列前必须把「中间态」行归位，否则 down 之后再也 up 不回去。** up 若建了带谓词的部分唯一索引（`CREATE UNIQUE INDEX ... WHERE is_label AND superseded_at IS NULL`），down 删掉 `superseded_at` 后，被替换的旧行重新满足谓词，同组出现两行活跃 → 再 up 建索引时 `UniqueViolation: Key (group_id)=(1) is duplicated`。修法：down 删列**之前**先用剩余列把中间态行降级（`UPDATE ... SET is_label = false WHERE superseded_at IS NOT NULL`，保留行与文件），并在 down 头部注明这是有损回滚（旧行不再恢复为「活跃」）。写不出无副作用 down 时，宁可显式删除并写明有损，也不要留一个只能前进不能回退的迁移——但**「删」只适用于可重建的派生行**（缓存、索引态、中间态标记）。审计、签发、账目这类行一旦被 down 顺手删掉就永久丢失，必须 fail-closed 并按 5e 的 opt-in 写法处理。
- **down 自身的可重复执行：`DROP COLUMN IF EXISTS` 不够。** 归位 UPDATE 若引用了即将被删的列，第二次执行就在第一句报 `UndefinedColumn: <col>`，而文件头与 README 通常还写着「repeatable」。做法：把归位语句包进列存在性守卫，`DROP COLUMN IF EXISTS` 只管结构：

```sql
DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.columns
               WHERE table_name = '<table>' AND column_name = '<col>') THEN
        UPDATE <table> SET <flag> = false WHERE <col> IS NOT NULL;
    END IF;
END $$;
```

用例要**连跑两次 down**，第二次不报错且活跃行仍恰好 1 条；变异：去掉 DO 守卫，连跑用例必须红。
- 若执行器会把 `*.down.sql` 也当正向上行，补一行跳过逻辑（文件名后缀判断），并验证它没有误伤真实迁移。

### 5b. 放宽唯一键的作用域（全局 → 按租户复合）

把 `UNIQUE (code)` 改成 `UNIQUE (tenant_id, code)` 不是「删一条加一条」，三处必须同轮完成：

1. **沿用旧约束名，不要换成新名。** 建表/补列那份老迁移每次重跑都会 `ADD CONSTRAINT <老名>`，它的幂等守卫是「同名已存在」。换成新名后老守卫认不出，会把**单列全局唯一**重新加回多租户库，撞上刚合法写入的跨租户同号行 → 整笔迁移事务回滚：空库测试全绿，部署库必炸。判据：在含跨租户重复行的库上连续跑两次全量迁移，`pg_get_constraintdef` 仍是复合定义。
2. **把以该键定位的路径全部收窄到同一维度。** 约束放宽只保证写入合法；代码里按 `code` 单列 `WHERE … .scalar()`（取首行，不报歧义）的地方会静默返回**别家**的行：路由的 ref 解析（id/local_code 混合解析最典型）、采集与导入脚本的判重字典、缓存键。写库脚本的 `INSERT` 往往早就带了租户列，漏的永远是**先查后写**的那一步。判据：`git grep -n '<code 列名>'` 逐条看有没有租户谓词；漏一处就是串稿或写错馆，不是「后续跟进」。**「先全表重置再逐条置位」的维护脚本，重置那条也要带租户谓词**（`UPDATE … SET flag=false WHERE tenant_id=%s`）：只给逐条置位加作用域时，跑 A 家会先把 B 家的标记全清空，而只断言「A 家置了 N 条」的测试照样全绿。租户维度若在脚本的输入数据里根本不存在（manifest 无该字段），停下问来源，不要硬编码默认值把卡推下去——多租户部署下那个默认值就是误伤面。
3. **down 遇跨租户重复必须中止，不删数据。** 恢复全局唯一前 `GROUP BY code HAVING count(*) > 1`，命中就 `RAISE EXCEPTION` 并带出重复值示例；静默 `DELETE`/`DISTINCT ON` 等于把两家的数据合成一家，且事后无法还原。

作用域来源选**部署级配置**（一个进程服务一个租户），服务端自动加谓词，客户端契约零改动；做成请求参数会把租户维度泄给所有调用方，单租户部署还得处处带默认值。未配置时必须保持旧的全局行为，并有一条「同一批查询在 base 分支与本分支结果 diff 为空」的回归证据。

### 5c. 整列下线（不只是拆约束）

用户说「这个字段不要了，做干净数据集」时，删列比拆约束多三处风险，缺一处就是静默丢能力：

1. **先问这列在承载什么语义。** 一个看着只作文注的列（馆方藏品编号、外部系统中的别名）常同时挂着 `UNIQUE (...)`，采集/导入脚本靠约束抛 `IntegrityError` 判重。删列本身不报错，重复行从此直接进库。判据：`git grep -n '<col>' -- <app 目录> <scripts 目录>`，凡 `except IntegrityError` / `ON CONFLICT` / 判重字典命中处，都要在剩余键（如 `(tenant_id, local_code)`）上重建同等语义，并配一条变异——让判重恒返回「无重复」，必须有用例变红，否则这条语义是随列一起被删掉的。
2. **老迁移会把它加回来，更糟的是：任何引用该列的老语句重放时 `undefined_column`。** 无版本表执行器每次启动按文件名重跑全部文件，`CREATE UNIQUE INDEX ... (col)`、视图、seed 的 `INSERT ... (col)` 在列删掉之后第二次启动即整笔事务回滚——单测全绿、部署必炸。做法：`git grep -n '<col>' -- migrations/` 逐条处置（老文件里那几条改成条件式或删掉该列），并在同一库连跑两次全量迁移验证终态。
3. **删列 + 改模型 + 清数据必须同一个 PR。** 清单：`models.py` 的列与 `UniqueConstraint`、`migrations/00NN_drop_<col>.sql`（`DROP COLUMN IF EXISTS` + 独立 `.down.sql`）、全部内容文件（逐文件只删该键，键顺序与其余字节不动，`source_url` 这类溯源键明确不动）、采集脚本与 manifest 模板、文档引用。这些文件之间没有编译器保护，只能靠清单逐项核。

负向断言要有牙齿：「数据里不再有该键」写成全量扫描，不是一张夹具：

```python
for p in sorted(CARDS_DIR.glob("*.json")):
    assert "<col>" not in json.loads(p.read_text())
```

变异打在**任意一张非首张**卡上（把键加回去必须红）；只断言第一张卡等于没测。消费侧早已零调用时，这类断言是唯一会红的东西，别指望功能测试。

判重语义的变异要打**两条路径**，只打「跳过」不够：

- 跳过路径：已有行按新键命中，必须判为重复、不新增。
- **插入路径**：清单里新键与行 id **不相等**的展品入库后，库里那一列必须等于清单值。夹具若用 `local_code` 默认等于 `id` 的样本，把写入改成 `p["id"]` 的变异会存活、套件全绿——此后 `local_code` 与内容文件名对不上，讲解/图片关联静默失效，没有任何测试会红。

**变异存活时的诊断顺序**：①先确认变异真的落盘——`sed` 的模式不匹配时退出码仍是 0 且文件一字未改，旧代码照绿就被读成「无覆盖」；改完 `grep -F` 新串必须命中、`git diff --stat` 必须列出该文件，再解释结果。②再问「夹具是否让两种实现产出同一个值」（两个键同值、只造单条候选、只覆盖已存在行）。③再问「代码是否真没消费这个键」。把存活读成「无遗漏」是最常见的误判：只覆盖「第二次运行跳过已有行」的判重测试，对写入端写错键名永远零鉴别力。

down 脚本只能恢复**列**，恢复不了**值**：`DROP COLUMN` 之前先 `pg_dump -t <table>` 留一份，或在 down 头注释里写死「结构可回滚、数据不可回滚」，不要让 down 看起来像一次撤销。

### 5d. 退役「源数据本来就没有」的标识 → 换自然键

用户说「这个编号拿不到，去掉」时，删列只是第一步：必须给被它承担的**唯一性**找替代键，而替代键的唯一率要先用 SQL 量出来，不能凭直觉选：

```sql
SELECT count(*) AS rows, count(DISTINCT (norm_a, norm_b)) AS pairs FROM <t>;
```

实测形状：五万行里只有约三万对不同值 —— 近 10% 的键对应多行。此时**禁止**「取第一条」/`DISTINCT ON`/`ON CONFLICT DO NOTHING`：那会把两件不同的东西静默并成一张卡。做法：`ambiguous boolean not null default false` + `(norm_a, norm_b)` 唯一索引；同键多行且属性不一致时置 true，消费端命中 ambiguous 就停在待人工定类（`needs_*` 状态）、不建派生物，并把这个数字写进任务书与 PR，让验收知道「几个键长期停在待定」是设计内行为而不是漏做。

派生主键用**归一化后的键算哈希**（`sha256(norm_a|norm_b)` 取前缀），同步脚本必须幂等：第二次运行报 `inserted=0 / unchanged=N`。

**同一步的 upsert 冲突目标必须是唯一索引那两列，不是派生主键。** 写 `ON CONFLICT (anchor_id)` 去更新一张 `(norm_a, norm_b)` 唯一的表，同键改属性时撞的是主键、`DO UPDATE` 改不动它，而异键同 id 时直接 `UniqueViolation` 中止——两件不同的事被同一句写错。正确写法：`ON CONFLICT (norm_a, norm_b) DO UPDATE SET <可变属性>`，键列不进 SET。这条**行为测试抓不住**：套件里的 fake 会话不解析语句文本，把目标键改回派生主键，全部用例照绿。必须有静态断言（`re.search(r"ON CONFLICT \(name, era\)", sql)`）再配一次真库探针：首跑 `inserted=1` → 重跑 `unchanged=1` → 同键改属性 `updated=1` → 同 id 异键 `UniqueViolation 23505` 且事务中止（fail-closed）。归一化口径（strip + NFKC）本身会改变去重结果（全角与表意空格会折叠若干对），所以「原始去重对数」与「归一化后键数」要分开报，别拿一个数当结论——少的那几对正是会被合并的展品。

**零命中守卫要按目录限定。** down 迁移与迁移测试必须保留旧标识的字面量（否则回滚路径无法验证），守卫只扫产品目录（`app/`、`scripts/`），并在 PR 里写明白名单就是「迁移 + 迁移测试」这两处。全仓零命中是错误目标，会逼实现者删掉 down 的恢复能力。

旧标识表被删后，存量派生物的新列必然为空：PR 里写明「结构可回滚、旧行语义不可逆」，并让下一次装配按 probe 哈希判 stale 自动重建回填；不要写一个「尽量回填」的猜测映射。

变异：把 `if ambiguous:` 改成 `if False and ambiguous:` 必须让歧义用例变红；把「缺任一字段即不就绪」的判定改成恒放行，必须让缺字段用例变红。两条都不红，说明歧义与缺字段根本没人测。

### 5e. 放宽身份类约束（「两人审签」→「同一人可自审自签」）

用户说「我是一人公司，一个人审核签发就行」时，禁止的做法是造第二个账号，也不是直接删掉互斥 CHECK、让审计无法区分自审与两人审签。正确形态是把互斥改成**带标志位的等价关系**：

```sql
ALTER TABLE <t> ADD COLUMN IF NOT EXISTS self_review boolean NOT NULL DEFAULT false;
ALTER TABLE <t> DROP CONSTRAINT IF EXISTS <约束名>;
ALTER TABLE <t> ADD CONSTRAINT <约束名> CHECK ((reviewer_id <> signer_id) = (NOT self_review));
```

- **用双条件（`=`），不要用 `OR`。** `(a <> b) OR self_review` 允许「两人审签却标成自审」，审计从此不可信；`=` 同时锁住两个方向：同人必须标 true、异人必须标 false，两边伪造都是 `CheckViolation`。
- **沿用旧约束名。** 建表迁移的幂等守卫按名字判存在，换新名会让老守卫下次启动把旧定义加回来（同 5b-1）。
- **标志位服务端派生，客户端只能「确认」。** `reviewer_id` 取库里已存的 `reviewed_by`，不从请求体读；`self_review` 由 `reviewer_id == signer_id` 计算。请求体只接受 `confirm_self_review: true`：同人未带 → `422`，异人带了要**忽略而不是报错**（前端复用同一个提交函数）。变异：删掉这条校验，未确认用例必须红；约束改回 `<>`，自审签发用例必须红。
- **角色改成包含式，三处一起改。** `signer ⊇ reviewer ⊇ submitter` 必须同时体现在鉴权装饰器、流水线用的 operator 校验、`/api/me`（前端据此渲染按钮）。漏一处表现为「能签发但不能上传」的 403。共享只读/上传 token 走「非自然人」early-return，不参与包含关系；未知角色仍抛错、越权仍 403。用「端点 × 角色」矩阵测试断言允许集合，别逐个端点补 `or`。
- **同人自审必须删掉「不得审自己改的稿」守卫，但要用审计标签换成可追溯。** 单人场景该守卫与业务直接冲突；删掉后两人场景再也看不出「审核的是自己改的稿」，所以在 review / reject 的 audit detail 里补 `last_edited_by` 与 `edited_by_reviewer`（不加 403、不加必填参数）。变异：把 `edited_by_reviewer` 恒置 false，用例必须红。
- **down 不得删除审计行，默认 fail-closed。** 旧约束容不下自审行，down 只有两条路：拒绝执行，或显式 opt-in 后删。

```sql
DO $$ DECLARE n int; BEGIN
    SELECT count(*) INTO n FROM <t> WHERE reviewer_id = signer_id;
    IF n > 0 THEN
        IF coalesce(current_setting('<app>.allow_lossy_rollback', true), '') <> 'on' THEN
            RAISE EXCEPTION 'refusing: % self-review rows; SET <app>.allow_lossy_rollback = ''on'' to drop them', n;
        END IF;
        DELETE FROM <t> WHERE reviewer_id = signer_id;
        RAISE NOTICE 'deleted % self-review signoffs', n;
    END IF;
END $$;
```

用例两条：默认路径断言 `RaiseException` 且**行数不变**；opt-in 路径断言只删自审行、两人审签行仍在。只测 opt-in 路径等于没测（默认路径才是运维真正会踩的）。

### 6. 验收：六件事，不是「测试全绿」

1. 空库迁移成功，约束不存在
2. 新规则允许的行可插入
3. **同一个库再迁移一次不炸**（回归只在这步出现，只测 1–2 等于没测）
4. 遗留库（旧约束仍在）**仍然拒绝**新规则不允许的行——证明新迁移没有对老库放水
5. down 有违约行时 fail-closed、清除后可恢复；**带数据的 down → up 往返**必须成立（在同一库上先造中间态再 down 再 up，不许 `TRUNCATE` 后跑往返——清空后往返永远绿，对「回滚后旧行与新约束冲突」零鉴别力）；变异：删掉 down 里的归位 UPDATE，往返用例必须红
6. 单元测试之外，单独跑一遍这六条的手工探针，输出原样贴进 PR / commit message

1–4 用临时库而不是共享 `*_test` 库跑；共享库上只跑迁移用例，且与其他人串行。

## 测试鉴别力：负例怎么证

- **删掉断言证明不了任何事**：删掉自然变绿，说明不了它是否在守。
- 正确打法是**保留断言、让输入不再违约**：把 CHECK 改成「含同样关键词但恒真」的表达式（`CHECK (status IS NOT NULL AND reviewer IS NOT NULL AND reviewed_at IS NOT NULL)` 这类恒真形态），必须看到 `DID NOT RAISE CheckViolation`。
- guard 分支用 `IF FALSE THEN` 变异，必须让第 4 步那条 standalone 用例变红。跑完 `git checkout -- <file>`，核 `git status --porcelain | wc -l` = 0。

## Pitfalls

- **`DROP CONSTRAINT` 不是拆除，只是这次运行的结果。** 老迁移会把它加回来；判据是「在含新规则允许行的库上连续迁移两次都成功，且最终约束不存在」。
- **只测空库等于没测。** 空库上 `ADD` 与 `DROP` 都成功，任何顺序都过；缺陷状态只在「存量行违反旧约束」时出现。
- **约束名字拼错会让 `DROP ... IF EXISTS` 静默成功。** 改完用 `pg_constraint` 查一次实际名字（`SELECT conname FROM pg_constraint WHERE conrelid = '<table>'::regclass`），别只信迁移文件里的字符串。
- **模型的 `CheckConstraint` 与迁移是两份实现。** 两边都要删；只删一边，`create_all` 建的新库仍会拒绝，用 `create_all` 建库的测试就暴露成「随机失败」。
- **依赖该约束的负例测试会成片变红。** 这是预期变化，不是回归；逐条把「写入被拒」改成「写入成功 + 下游标注为 false」，并在 PR 里点名这些用例（红线类负例不得被削弱，那是另一条闸）。
- **约束名不变时，断言要打在定义上。** 改作用域沿用旧名后，只断「`conname` 存在」的测试对单列与复合两种定义都绿——必须 `pg_get_constraintdef` 逐字断言，并把单列版本当变异跑一次（改回去必须红）。
- **删除型改动的 down 永远比 up 难写。** 写不出「无副作用 down」时，明确写「down 需要先清理违约行」，并给可执行步骤，不要留一个跑不通的空壳。
- **迁移改了不变量，复核者会顺手发现文档在说反话。** 文档写「该字段可选、不参与筛选」而代码或约束里还有一处拦，这本身就是 finding；判「修代码还是修文档」，不要默认文档为准。
- **删列最容易连带删掉判重，而且没人会察觉。** 唯一性约束是「不出错」的静默守卫：它消失后写入照常成功，只有数据慢慢变脏。删列前必须回答「过去是谁在拒绝重复」，并在剩余键上重建 + 变异证明。
- **清字段时别把散文里的那个值一起删掉。** 内部台账/已知问题清单里「实为 X（编号 …）」这类句子持有的是**唯一副本**；字段删掉、句子改成「编号见 source_url」后，而 source_url 指向的是现行条目的另一个号，候选号从此全仓不可查。做法：删值前先 `git grep` 这个字面量确认别处还有副本；要留线索就原样保留编号（它是散文里的证据，不是数据字段），或改成指向仍存在副本的表述。
- **运维/迁移文档里的可执行查询是「现状陈述」，必须跟着改。** runbook 里 `WHERE <col> = …`、字段清单、示例响应在列删掉后直接报 `column does not exist`；判据是读者会不会照着跑——跑得起来的片段不许按「历史留档」放过，历史叙述（「当时用该列做关联」）才可以留。
- **别把「删字段」当成一次文本替换。** 同一字段至少有四份副本（模型列、迁移 SQL、内容文件、采集脚本/manifest），少删一份就出现「代码里没有、数据里还在」或反过来的半吊子状态；验收要 `git grep -n '<col>'` 全仓命中处逐条有交代（历史文档可标注为已废弃，但不许留假引用）。
