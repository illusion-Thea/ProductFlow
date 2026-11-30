# M1-02 本地成品合成与替身验收

[English](M1-02-VERIFICATION.en.md)。本切片在独立替身实例内，将十位置的无文字底图与已确认文案通过 Pillow 合成为独立 PNG。文案、字号、颜色和模板参数修改复用底图，追加版本，不新增文本或图像模型请求。产品规则以 [PRD](PRD.md) 为准。

## 使用与恢复

1. 按 [M1-01 验证指南](M1-01-VERIFICATION.md) 准备独立实例。新任务选择 seed 注册的合成模板，准备并确认对应语言的十份文字，再提交十位置生成。每个初次图像 Attempt 经过底图存储、本地合成、成品存储后才结束；十个成品进入“待输出确认”。
2. 在“本地成品合成”中选择位置、底图和历史成品，创建本地编辑草稿。修改完整文字块、字号、颜色、边距或间距，依次保存、检查字体与排版、确认文字并本地合成。现有预览保持原版本，选择新版本后才显示新成品。已保存草稿可从下拉框重新打开。
3. 缺字体、缺字、字体字节变化、溢出或非法布局会明确失败。保留文字和旧图，修正后再次预检。不会截断、改写、自动缩字或换字体。当前 BASIC 引擎明确拒绝组合重音、控制字符等不支持的序列；预组合拉丁重音和字体覆盖的中文可用。
4. 预览和下载绑定同一 CompositeVersion、同一不可变 PNG。刷新并选择旧版本后，下载取得该旧版本。预览和传输完整性验收不证明浏览器磁盘持久性，也不实现下载留存业务。
5. 本地故障到有限截止后停止自动执行，可明确继续或结束。继续使用同一 Attempt、输入和配置；已持久化的渲染结果不重新渲染。结束后修复创建新本地尝试，保留原失败，不重新生成底图。
6. 409/422 或提交结果不明保留当前输入。恢复旧提交时仍保留后来输入的文字；恢复完成后再次显式保存新文字。旧摘要缺少原请求内容时，使用“核验并解除阻塞”，不能直接换键重发。

旧 M1-01 已接受计划保持底图语义，迁移不补造历史成品。可明确创建本地草稿追加成品，记录为修订。取消后不启动新合成；执行中的迟到成品仅留历史。只豁免当前来源重试链中已关闭等待的未知祖先；来源未结束、较新或另一分支未知仍阻止提交，费用和额度不改写。采用、完成及 R0 均未在本切片实现。

## 环境与迁移

继续使用 `scripts/verify_m101.py` 的隔离检查。每个 run 独占 PG 集群/数据库角色、Redis 标记/队列、cookie、端口及 storage/tmp/cache；不启动或迁移原业务目录。迁移 head 为 `20261124_0035`，增加字体、模板、文字、布局、草稿及成品六张表和归属/不可变约束。旧底图、账本、计划和额度保持不变，禁止降级恢复账本。

Python 依赖按 `backend/uv.lock`，增加 fonttools。seed 从配置的本地字体读取字节，复制到该 run 的私有不可变存储，并记录 SHA-256/face。字体文件和私有随机密码不进入 Git。新 run 注册 `composition` 和 `legacy_matrix` 迁移夹具；旧 run 用 `add-fixture --fixture-suffix composition` 等命令追加，已有库禁止重建。测试像素均为 `test_only`，未冻结正式 9:16 尺寸。

```text
python scripts/verify_m101.py pause-delivery --run-id <run-id>
python scripts/verify_m101.py run --run-id <run-id> --mode unit -- python -m pytest backend/tests -q
python scripts/verify_m101.py run --run-id <run-id> --mode integration -- python -m pytest backend/integration_tests -q
python scripts/verify_m101.py run --run-id <run-id> --mode unit -- pnpm --dir web lint
python scripts/verify_m101.py run --run-id <run-id> --mode unit -- pnpm --dir web test:run
python scripts/verify_m101.py run --run-id <run-id> --mode unit -- pnpm --dir web build
python scripts/verify_m101.py run --run-id <run-id> --mode integration -- node scripts/m101_ui_regression.mjs
python scripts/verify_m101.py resume-delivery --run-id <run-id>
python scripts/verify_m101.py m102-ui --run-id <run-id>
python scripts/verify_m101.py stop --run-id <run-id>
```

运行浏览器前，等待 `start-app` 成功完成，确保 API 与四个投递进程加载本次源码。若启动部分完成，先核对日志与进程身份，再用 `resume-delivery` 补齐缺失进程；它跳过身份匹配的存活进程。集成测试独占 worker 生命周期；M1-01 浏览器场景暂停投递。

M1-02 使用 `m102-ui` 外层控制入口。浏览器确认本地合成前请求暂停本 run 的投递，外层核验环境与 PID/创建时间、等待进程停止后才应答。浏览器观察至少三次真实未完成 status，断言等待期间只有提交引起的一次完整详情刷新、历史和选中预览均保留；外层恢复投递后，验证新成品自动进入历史。浏览器不调用嵌套 runner；数据库隔离栅栏保持不变。控制消息限定环境、顺序和唯一证据目录，测试失败或超时会恢复本次暂停的投递。后端查询量仍由 PG 测试单独验证。

脚本自行启动/关闭本 run 的 Vite/Chrome，不与 `start-web` 同时运行。Ruff 检查命令沿 M1-01 指南。

### Windows 浏览器进程清理

`m102-ui` 由 `verification_process_tree.py` 管理一个本次专属、匿名且不可继承句柄的 Windows Job。根进程先挂起创建，核验 PID/创建时间并加入 Job 后才恢复初始线程；其后代自动受同一 Job 约束，不允许 breakaway。仅停止直接子进程不足以证明 Chrome 后代退出。[Windows Job 文档](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects)

正常退出、异常退出、超时及部分启动失败均执行进程树清理。先给浏览器有限时间处理 abort，再清理 Job 并等待活动进程归零；已创建但未成功加入 Job 的挂起根进程，仅通过本次保留的创建句柄清理。成员快照核对 PID、创建时间与 Job 归属，不按 Chrome/Python 名称批量结束进程。Job 关闭有退出兜底；清理或投递恢复失败仍使验收返回非零。

每次 `browser-delivery-*` 目录新增 `process-tree.json`（成员身份、清理前后数量、退出结果及错误）和 `supervision-result.json`（子进程原始退出码、验收退出码及错误；未创建子进程时原始退出码为 null）。保留 abort、投递恢复及原始失败日志。结束后应确认 Web/CDP 端口可重新绑定，执行 `stop` 后再确认本 run 五个端口全部释放。原运行环境与历史证据只读。

进程所有权测试使用真实三级进程链，根和后代均忽略 abort，并保留一个独立同名进程作为对照。测试还覆盖父进程先退出、启动中途失败、身份错误、清理故障和投递恢复故障。原生浏览器 Job 入口只支持 Windows；其他平台在启动前明确拒绝，相关原生用例标记平台条件。

在新 run 的数据库和 Redis 完成隔离预检后执行专项；Ruff 范围包括新增的进程容器模块：

```powershell
python scripts/verify_m101.py run --run-id <run-id> --mode unit -- python -m pytest backend/tests/test_browser_process_tree.py backend/tests/test_verification_runner.py -q
python scripts/verify_m101.py run --run-id <run-id> --mode unit -- python -m ruff check backend scripts/verify_m101.py scripts/verification_process_tree.py scripts/probe_m101_isolation.py scripts/inspect_m101_execution.py scripts/verification_bootstrap
```

## C01–C10 证据入口

2026-11-24，独立 `m102-composition-01` 最终组合验收通过：后端358、真实隔离PG/Redis115、前端171；Ruff、lint、TS/Vite构建通过；M1-01浏览器9项、M1-02浏览器10项通过。最终浏览器API已重启加载整合源码，后端136文件摘要相符。原目录495文件摘要及四个服务身份保持不变；本run进程已停止，数据与证据保留。

| 验收 | 证据及覆盖边界 |
| --- | --- |
| C01 十独立成品 | `test_composition_api.py`：四种语言各十成品、来源版本和待输出确认；不证明真实文案质量 |
| C02 四种独立修改 | 同文件四步各只改一个字段，实际底图/历史文件 SHA、其他位置、两类 ModelCall、传输日志和额度均不变 |
| C03 明确错误 | `test_composition_rendering.py`、执行测试和浏览器：缺字体/字形、摘要、宽高溢出、非法参数、EXIF 与草稿保留 |
| C04 同文件 | 每次编辑后检查新旧成品预览/下载全字节；浏览器实际下载及刷新切旧版 |
| C05 本地恢复 | `test_composition_execution.py`：进程退出91、receipt 消费、存储前后/登记前后故障，原 Attempt、一次渲染、唯一成品 |
| C06 有限恢复 | 截止后无自动执行，继续同 Attempt，结束后新本地修复，账本/传输零增量 |
| C07 并发/取消/来源 | 两 PG 连接确认、两 Redis worker 重复投递、幂等、SQL 约束、跨根/位置、取消边界及 `test_composition_lineage.py` |
| C08 语言与确认 | 四语言渲染；新键的错误语言/hash/row_version、未预检和编辑后失效均拒绝 |
| C09 旧数据兼容 | `test_composition_migrations.py`：0034→0035 旧表摘要/底图字节不变；旧底图明确补合成不回填首次成品 |
| C10 实际交互 | `m102_ui_regression.mjs`：合成编辑器409/422、503/丢响应、刷新恢复、轻量轮询、桌面浅色/手机深色；另运行 M1-01 浏览器回归 |

证据保存在 run 的 `evidence/`：`commands.jsonl` 关联原始成功/失败日志，`stub-requests.jsonl` 独立记录实际替身传输，`composition-four-edits-*.json` 和四类故障报告保存动作前后快照；浏览器子目录保存截图、实际下载 PNG、零调用差额和轮询响应。503 浏览器场景在真实服务提交前/后注入客户端响应丢失，数据库提交确认丢失另由 PG 集成测试注入。

0034迁移夹具显式构造一条标记为migration-only的账本记录，只用于升级保持断言，不计入实际模型请求证据；零调用结论使用正常执行库与独立传输日志。

## 历史失败复核（2026-11-30）

用户确认逐项复核后，在全新 `m102-failure-audit-01` 中重跑：完整后端 368 项、PG 专项 3 项、前端 TS/Vite 构建、Ruff、M1-02 浏览器 10 项全部通过。本次修改验证控制与断言；未发现需要修改产品实现的遗留缺陷。此前完整 PG/Redis 115 项与前端 171 项仍为原轮证据，本次不将其写作新跑结果。

| 历史失败 | 修复及本次复核 |
| --- | --- |
| 字体 fixture 缺“案” | 受控字体已补字，18 个 renderer 用例通过；生产缺字拒绝逻辑保持 |
| SQLite 批量 DDL | 0035 已拆分 DDL 并使用 batch 调整 check，15 个迁移回归通过 |
| 迁移 fixture 缺 provider / Outbox 表名错误 | 新注册的空夹具库实际完成 0034→0035；12 表摘要与底图字节不变，未使用旧证据快速返回分支 |
| 浏览器展开、草稿加载、刷新读旧 DOM | 等待新 draft/loader 的实际浏览器流程通过，409/422/503 后保留输入和预览 |
| 嵌套 runner 被拒绝后缺少持续轮询证据 | 外层暂停/恢复投递已补齐；3 次未完成 status 跨 2093 ms，1 次详情请求、24 次历史/预览检查；无需手动刷新出现新成品，模型与额度增量零 |
| 历史 TypeScript 错误 | 本次 TS/Vite 构建通过 |

本次首次浏览器因 worker 启动握手失败停在文案准备；保留该失败目录和日志，核对缺失进程后显式补齐，再完成 10 项验收。进程退出91、缺字、409/422/503及存储/登记异常仍是有意的故障注入，不应删除其错误路径。新证据单独保存，原 run 的35份登记证据摘要保持一致。

## 浏览器进程树补修（2026-11-30）

针对 `b6a1082` 复审 P2，在全新 `m102-process-tree-01` 中先增加忽略 abort 并启动后代的回归。未修改监督器实现时连续两次失败，每次函数返回后仍有 4 个后代存活；日志 `command-1796002820-9b5e39.log`、`command-1796002875-7dca04.log` 完整保留。测试 finally 仅按本夹具 PID/创建时间清理残留。

修复后专项 22 项、完整后端 379 项、Ruff、M1-02 浏览器 10 项全部通过。专项覆盖正常/异常/超时、六种部分启动失败、身份不符、Job 清理失败与投递恢复失败，并断言独立同名进程存活。最终完整后端日志为 `command-1796003807-8d96b5.log`；浏览器目录为 `m102-ui-1796003807476`，对应 `browser-delivery-8794ac30a4de478dbcd608e4fb92785c` 记录累计 29 个 Job 成员、清理后活动成员 0、监督器返回 0。修复后的首次浏览器在根退出后仍有 1 个成员，监督器也成功将其清到 0，该轮证据同样保留。

本 run 停止后核验 256 个登记的 PID/创建时间均已退出，39600–39604 五个端口全部可独占重新绑定，见 `final-cleanup.json`。原目录 489 个文件及 M1-01 的 581 个文件、两者 HEAD/status 均未变化；此前两轮全部 3,827 + 944 个证据文件的集合和 SHA-256 不变，见 `protected-files-review.json`。所有新日志在本 run 的 `evidence/` 下。中英文指南及规范已补齐；本轮未重新运行历史 PG/Redis 全套、前端单测或 M1-01 浏览器，不将历史结果算作本次新证据。

M1-03 蒙版链路及本轮完整 M1 替身组合验收已记录在 [M1-03 验收指南](M1-03-VERIFICATION.md)。真实样本、模型、参数和字体冻结及 M2 留待后续。替身通过不证明商品保真、7/10、真实区域外稳定、正式权限/留存或生产恢复，也不授权真实调用或发布。
