# 反欺诈企业本体 MVP（电信网络诈骗域优先）

基于开源 Unity Catalog（UC OSS）`ontology` 分支的 Unity Ontology 原型，构建"本体即代码"的反欺诈知识层，并用一个策略分析助手演示：**问题 → 本体检索（MCP）→ 口径/规则 → SQL 计算 → 带引用的回答**。

> 全部数据为合成数据（虚构姓名、账号、负责人），不含任何真实个人信息。未推送到任何远程仓库。

## 设计原则（融合 Palantir Foundry / OpenSPG / FIBO / Quantexa）

- **Git 中的 YAML 是唯一事实源**；UC（以及未来的 OpenSPG）只是编译目标，通过适配器写入。
- **Palantir 风格**：Object Types（主键 + 承载表）、Link Types（基数）、Properties、Action Types（参数/前置条件/角色/副作用/审计字段，**仅描述，永不执行**），外加反欺诈专属概念 Metric / Typology / Rule。
- **FIBO 对齐**：核心对象可选 `fibo_ref`（客户→Party，账户→Account，交易→Transaction）。
- **Quantexa 风格实体解析**：公共域含 `解析实体(ResolvedPerson)`（匹配证据 + 置信度 + 归并策略）与 `团伙(Ring)`，高频共享媒介（公共WiFi/热门设备/营业厅终端）降权；两者均由 `warehouse/build_network.py` 从数仓物化为真实表（`resolved_persons`/`customer_resolved`/`entity_match_candidates`/`rings`/`ring_members`/`shared_media`/`account_shared_media`），并由 CI [9] 校验。
- **双时态**：口径与规则带 `valid_from / valid_to`（业务生效期）+ `recorded_at`（录入时间）。
- **适配器隔离**：`sync/ontology_client.py` 是唯一接触后端的模块；预留 `OpenSPGBackend` 桩与映射说明。

## 架构

```
ontology/public/*.yaml ──┐                 ┌─> UC OSS (real, :8080)  REST + MCP
ontology/restricted/*.yaml┤  sync/push.py   │
                          ├─> render ──> adapter(ontology_client.py) ──┤
connectors/ (规则配置/案件) ─> review queue ┘                 └─> uc_mock (FastAPI, :8090) 同形接口
                                                            └─> (future) OpenSPG
warehouse/ (DuckDB 合成数仓) <── agent/ (策略分析助手) ── ontology_search / get_asset_info / submit_feedback (MCP)
ci/validate.py + tests/  ;  eval/ (50题对比)  ;  ranking.py (权威度)
```

| 目录 | 内容 |
|---|---|
| `ontology/public/` | `domains.yaml`（公共域/电信网络诈骗域/营销域stub）、`object_types.yaml`（13个对象类型、11个关系）、`metrics.yaml`（23个口径，含"新开户"90天 vs 营销域30天的域内重定义）、`typologies.yaml`（5种手法）、`rules.yaml`（11条规则，阈值仅占位符）、`actions.yaml`（6个处置动作）、`policies.yaml`（1份虚构制度） |
| `ontology/restricted/thresholds.yaml` | 规则阈值与手法参考阈值，**仅 `strategy_team` 可见** |
| `ontology/generated/` | `ontology.ttl`（由 YAML 生成的 OWL/SKOS Turtle）、`export_uc-real.ttl`（真实 UC 服务端导出）、`export_uc-mock.ttl` |
| `warehouse/` | `generate.py`（seed 固定，~2000 客户、90 天、5 类手法 + 良性相似样本 + 植入的同一证件/手机/设备与公共 WiFi 信号）、`build_rule_hits.py`（按规则回放生成命中与处置）、`build_network.py`（实体解析 + 团伙检测 + 高频媒介降权物化）、`sources/`（合成决策引擎规则配置 JSON、结案记录） |
| `ci/validate.py` | 9 类检查（见下） |
| `sync/` | `ontology_client.py`（适配器 + 中文同义词表 + 角色过滤 + 权威度重排）、`render.py`、`push.py` |
| `connectors/` | `rule_config.py`、`case_closure.py`（上游 `Connector`/`SnippetItem` 风格），`review.py`（审核队列 CLI：extract/list/approve/reject/sync/promote） |
| `ranking.py` | 权威度 = 来源权重(制度1.0>已发布Page0.8>规则配置0.6>草稿0.5>案件0.4>SQL日志0.2) × 认证(1.5) × 引用(1+ln(1+n)) × 新鲜度(半衰期180天) |
| `agent/` | 策略分析助手 CLI（离线 mock-LLM 路由；数值全部由 SQL 算出） |
| `eval/` | 50 道中文题 + 金标准，对比有本体 vs 无本体基线，输出健康度指标 |
| `uc_mock/` | FastAPI 版 UC 子集（同路径同 JSON 形状 + MCP 5 个工具） |

## 运行

```bash
make setup                      # pip 依赖 + 克隆上游 ontology 分支并安装 ai/knowledge（上游 Python 客户端/连接器框架）
make data validate              # 生成合成数仓 + CI 校验 + pytest
make sync demo eval             # 默认 UC_BACKEND=mock（自动启动 uc_mock :8090）

# 使用真实 UC OSS：
make uc-up                      # 需要 JDK17（脚本会自动下载 Temurin），sbt 构建 server 后启动 :8080
UC_BACKEND=real make sync demo eval
```

注意：若环境有 HTTP 代理，适配器会自动把 `localhost` 加入 `NO_PROXY`（本次排查中发现代理会把 localhost 请求拦成 403）。

## 本次实际验证的后端

**真实 UC OSS 后端已跑通**（并且 mock 也跑通）：

- 上游：`github.com/unitycatalog/unitycatalog` 分支 `ontology`，commit `b71d00c6`（2026-12-16），服务端版本 `0.9.0-SNAPSHOT`。
- 环境：aarch64 沙箱，无 apt JDK，改用 Temurin 17.0.21 tarball；`build/sbt server/package` 约 86 秒成功；`bin/start-uc-server` 启动于 8080（未开启鉴权）。
- 在真实服务端上验证了：创建 catalog/schema/外部 Parquet 表、标签驱动的 Domain、CLASS/PROPERTY/RELATIONSHIP 类型化页面（含 DATA_MAPPING 与列映射）、DEFAULT 页面（发布/草稿）、Snippet 源 + 同步（上游 `sync` 框架）、MCP `ontology_search`/`ontology_get_asset_info`/`ontology_list_domains`/`ontology_create_page`/`ontology_submit_feedback`、`/knowledge/export` Turtle 导出。
- mock 的作用：在没有 Java 的环境下保持同一套代码可运行；它实现了上游接口的子集（无鉴权、无幂等 request_id、无 fail-safe 比例检查、无分页）。

## CI 检查（`make validate`）

1. 每个口径 SQL 在 DuckDB 上可执行，且返回 (key, value)
2. 对象类型承载表、主键、属性列、关系键存在
3. 关系端点为已定义对象类型，键列类型与端点主键类型一致
4. 每个概念有 owner 与 version；口径/规则有双时态字段；域存在
5. 引用可解析：规则→指标/手法/动作、手法→指标/阈值引用、规则占位符↔受限阈值
6. 无阈值泄露：公开 YAML 与生成的 Turtle 中不得出现受限阈值表达式；规则逻辑中数值比较须用 `{tN}` 占位（仅允许 `>=1`/`=1`/`>0` 存在性判断）
7. 规则冲突：同场景、指标重叠、动作极性相反（放行 vs 拦截/核实）须声明 `conflict_resolution`（示例：R011 放行 vs R008 电话核实）
8. 漂移：决策引擎配置中的阈值与受限本体文件一致
9. 网络物化：`ResolvedPerson`/`Ring` 映射一一对应、无孤儿行、置信度在 [0,1]、团伙成员数与声明一致且 ≥3、团伙有非高频共享媒介证据、高频媒介权重已降权、匹配候选决策合法

pytest 用注入错误的方式验证 [4][5][6][7][9] 能被检出；另有实体解析/团伙检测不变量测试（`tests/test_network.py`）。

## 评测结果（`make eval`，mock-LLM 路由）

| 后端 | 有本体 | 无本体基线 | 阈值泄露 |
|---|---|---|---|
| 真实 UC OSS | 50/50 (100%) | 2/50 (4%) | 0 |
| uc_mock | 50/50 (100%) | 2/50 (4%) | 0 |

分类：概念 14、指标取数 16、规则解释 8、跨域歧义 5、权限 5、缺口 2。健康度（真实后端）：电诈域检索命中 80、被引用 29（引用率 0.36）；缺口队列收录 2 个无定义问题。详见 `eval/report_real.md`。

**请谨慎解读这个 100%**：题目、金标准与助手的路由规则出自同一作者，且是在开发过程中写的，结果偏乐观；基线是规则化的"稻草人"（只看表结构、用通用默认值如"新开户=30天"），不代表真实 LLM 无本体时的水平。有价值的是**可复现的对比框架**和**零泄露**，不是绝对分数。未配置 LLM key，LLM 模式未被评测。

## 演示（真实 UC 后端，节选，完整见 `eval/demo_transcript_real.txt`）

```
Q[analyst]: 电诈域新开户的账户有多少个？
按 M005 新开户（domains/telecom-fraud）口径，满足条件（值≥1）的账户数：62
引用：[page:pages/f2764609-… M005 新开户 (domains/telecom-fraud)]
Q[analyst]: 营销口径下新开户账户有多少？        -> 19（M005_MKT，30天口径）
Q[analyst]: 规则R005为什么会触发？              -> 逻辑/指标/手法/动作/理由 + 误报率 0.3913（M017 SQL 计算）
Q[analyst]: R001的阈值是多少？                  -> 受限信息，仅 strategy_team 可查看
Q[strategy_team]: R001的阈值是多少？            -> t1=0.8（来自受限 snippet）
无本体基线：同一"电诈域新开户"问题回答 19（误用30天）；规则与"过账快"无法回答。
```

## 界面（管理与问答）

一套只读的 Web 管理界面（React + Vite + TS + Ant Design + Cytoscape.js，后端 FastAPI），复用本体/助手/CI/排行/数仓模块。界面只读 YAML 与后端；编辑走「生成变更草稿 → 跑 ci/validate.py → 人工审核 → 本地 commit」，不绕过 CI；处置动作仅展示描述，没有执行入口；不推送任何远端。

### 启动（一条命令，默认 mock，无需 Java/Node）

```bash
make ui          # 自动：生成数仓 + CI + pytest → 起 uc_mock(:8090) + 同步本体 → 起 FastAPI(:8000)
                 # 若本机无 node，会自动下载 v20 到 .tools/node 并构建前端到 ui/web/dist
# 浏览器打开 http://localhost:8000
```

等价分步：

```bash
make ui-dev      # vite 开发服 :5173（热更新）+ 后端 :8000（proxy 到 /api）
make web-build   # 只构建前端产物 ui/web/dist
bash scripts/start_backend.sh   # 只起后端（复用已构建的 dist）
```

真实 UC OSS 后端也可用：`UC_BACKEND=real make ui`（需先 `make uc-up` 起 8080）。

### 角色与权限

- 顶栏可切换 `analyst`（分析岗）/ `strategy_team`（策略组），以请求头 `X-Role` 模拟，**后端统一过滤**：
  - `ontology/restricted/thresholds.yaml` 的 R001–R010 与 TH_* 阈值仅 strategy_team 可见；analyst 只见 `{t1}` 占位符或 `[受限]`。
  - `sensitivity: pii` 的属性字段在样例数据中脱敏显示。
- 权限测试见 `tests/test_ui_api.py`：遍历所有接口响应，断言 analyst 响应中不含任何受限阈值字面量。

### 页面

| 页面 | 内容 |
|---|---|
| 总览 `/` | 各域卡片（概念数/认证率/负责人）、健康指标（检索/引用/引用率/缺口数）、最近变更(按 recorded_at 倒序 10 条) |
| 概念浏览 `/concepts` | 域筛选 + 类型 Tab（指标/手法/规则/动作/对象类型/政策）+ 搜索（name/synonyms/ID）+ 双时态「查看日期」（所选日期会带到详情页） |
| 概念详情 `/concepts/:id` | 按类型展示；指标可「试算」（后端在 DuckDB 上执行，返回分布摘要 + 前 20 行）；规则按角色替换阈值、实时误报率、变更历史时间线；对象类型含主键/底表/属性(含 FIBO 外链)/关系基数；动作只读 |
| 关系图 `/graph` | Cytoscape 力导图：规则→指标/手法/动作、手法→指标、对象类型 Link；按域/类型过滤，点击节点跳详情；派生对象（解析实体/团伙）橙色单独着色 |
| 团伙图谱 `/network` | 实体解析 + 团伙检测物化结果：顶部统计（解析实体/自动归并/人工复核候选/团伙/团伙账户/高频媒介）；账户号查询（所属团伙、解析实体、共用媒介含降权标记）；团伙列表 + 详情（成员表、共用设备/IP 与成员二部图、风险分与状态、摘要）；解析实体（自动归并，可展开成员证据）与人工复核候选；高频共享媒介（降权原因、P99 与权重）。只读展示，不触发处置 |
| 策略分析助手 `/ask` | 调 `Assistant.answer(q, role)`，展示答案/引用（点击引用按 Page→概念映射跳转到详情页）/执行 SQL；可并排「无本体基线」；无法回答自动进缺口队列 |
| 治理 `/governance` | CI 面板（一键运行 ci/validate.py 显示错误/警告含规则冲突）、知识缺口队列（指派负责人）、待审草稿（权威度分、来源、通过/驳回/修改后通过；通过 = YAML 补丁 + 跑 CI（把补丁合并进公开 YAML 后真实验证，泄露检出等检查生效）+ 本地 commit，commit 失败如实报错并将草稿置为 failed；「全部恢复为待审」便于演示） |
| 评估 `/eval` | 读 `eval/report*.md` 与 `eval/report.json`：按类别有/无本体准确率、泄露次数；可页面重跑 |

### 后端 API（均为只读 + X-Role）

```
GET  /api/overview  GET /api/domains
GET  /api/concepts?type=&domain=&q=&asof=   GET /api/concepts/{id}?asof=
GET  /api/concepts/by-page?page=pages/...   （引用跳转：Page → 概念）
POST /api/metrics/{id}/run        （只读 SQL，10s 超时，行数上限）
GET  /api/graph?domain=&types=
GET  /api/network/summary  GET /api/network/rings  GET /api/network/rings/{ring_id}
GET  /api/network/resolved?limit=   GET /api/network/account/{account_id}
POST /api/ask {q, role, compare_baseline}   （本体后端不可达时返回 503 + 提示，不再 500）
POST /api/ci/validate   GET /api/gaps   POST /api/gaps/{id}/assign
GET  /api/drafts        POST /api/drafts/decision {draft_id, action, reviewer, note}
POST /api/review/reset  （strategy_team；演示用：把已审条目恢复为待审）
GET  /api/eval          POST /api/eval/run
```

### 页面截图

| 总览 | 概念浏览 | 规则详情（R001） |
|---|---|---|
| ![overview](docs/screenshots/overview.png) | ![concepts](docs/screenshots/concepts.png) | ![concept](docs/screenshots/concept.png) |

| 关系图 | 策略分析助手 | 治理 | 评估 |
|---|---|---|---|
| ![graph](docs/screenshots/graph.png) | ![ask](docs/screenshots/ask.png) | ![governance](docs/screenshots/governance.png) | ![eval](docs/screenshots/eval.png) |

### 界面已知局限

- 草稿只有来自连接器（规则配置/案件结案）与评测缺口队列；助手 `ontology_create_page` 创建的 DRAFT 页面暂未进待审队列。
- 「通过」草稿把变更写入 `ui/approved_patches.yaml`（审核轨迹，文件在 `.gitignore` 中，提交时用 `git add -f`）+ 本地 git commit，**不对本体 YAML 直接增删概念**（避免以伪指标/伪规则污染真源）；真正的概念变更仍需人工编辑 YAML 并走 CI。合入前的 CI 会把补丁合并进公开 YAML 的副本后执行 `validate(..., public_texts=...)`，因此受限阈值泄露等检查对草稿内容真实生效；commit 失败时接口返回失败、草稿状态置为 `failed`，不会假报成功。
- 待审队列（`sync/review_queue.json`）是运行时状态，连接器来源是静态的；演示时可点「全部恢复为待审」重放审核流程。
- 双时态按 `valid_from/valid_to` 与规则的 `change_history` 标注「当日生效版本」；旧版本逻辑的完整回放需用 git 历史还原。
- 前端中文检索按子串匹配（name/synonyms/ID），同义词扩展复用 `sync/ontology_client.py::canonical_terms` 词表。

## 已知局限

- **权限是"双保险"而非服务端强制**：UC 的 snippet 可见性依赖表权限（阈值 snippet 已链接到 `antifraud.restricted.rule_thresholds`），但本次 UC 未开启鉴权，因此实际起作用的是适配器的客户端角色过滤。生产需开启 UC 鉴权并对受限表授权给 strategy_team。另外：UC 中**已发布 Page 对能看到域的所有人可见**，所以受限内容只能走"链接受限表的 snippet"，不能放进 Page。
- 真实 UC 中 snippet 的 `domains` 返回为空（尽管所链接表已打域标签），未深究原因；mock 会按标签推导域。
- 助手是关键词/模板路由（mock-LLM），对未见过的问法泛化有限；LLM 模式只预留了接口。
- `IP`、`手机号` 对象类型以 `login_events` / `customers` 列承载，未建独立维表；`解析实体`/`团伙` 已物化（`warehouse/build_network.py`），但仅为合成数据上的离线批算，无增量更新/人工裁决写回，团伙检测为连通分量而非带权社区发现，人工复核候选只生成不落决策。
- mock 不实现鉴权、分页、幂等、fail-safe；`/knowledge/export` 只输出极简 Turtle。
- 合成数据中部分规则误报率为 0（如 R003/R004），不够真实。
- OpenSPG 适配器仅为桩（未安装 OpenSPG）。

## 下一步

1. 开启 UC 鉴权，建 analyst / strategy_team 两个主体并授权受限表，验证服务端强制的 snippet 过滤。
2. 接入真实 LLM（OpenAI 兼容）做问题理解与回答措辞，数值仍由 SQL 注入；用独立作者编写的盲测题集重测。
3. 实体解析/团伙检测接入增量更新与人工复核写回，并把团伙风险分作为新口径接入规则/看板。
4. 实现 OpenSPG 适配器（Object Type→EntityType，Rule→KGDSL 规则，Snippet→KAG chunk）。
5. 规则冲突检查扩展到条件区间重叠的形式化判断；口径变更自动影响分析（哪些规则/看板受影响）。
