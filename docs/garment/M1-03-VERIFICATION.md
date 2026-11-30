# M1-03 单位置蒙版编辑与替身验收

[English](M1-03-VERIFICATION.en.md)。本切片基于 M1-02 交接提交 `efa87e6`，在独立验证实例中编辑所选位置的无文字底图，保存新底图并复用原文字、布局、字体及模板生成新成品。产品规则仍以 [PRD](PRD.md)、[技术设计](TECH_DESIGN.md) 为准；M1-01 执行账本与 M1-02 本地合成继续适用。

## 操作与契约

2026-11-30 用户确认“整个开发目前不需要管理手机端”。当前开发与验收以桌面端为范围，手机布局、真机和触摸编辑不列为交付目标。已有 M1-01/M1-02 历史回归保留。

1. 在“本地成品合成”中选择位置及历史成品。“局部蒙版编辑”显示该成品对应的无文字底图，按实际方向显示，可拖动框选或用数值调整矩形。输入修改要求后保存并检查蒙版。保存和检查均不调用模型。
2. 后端按实际文件尺寸处理 EXIF 1–8，计算预览 contain 的缩放及留白，将预览坐标变换到原生像素；底图和蒙版统一为无方向标记的 PNG。蒙版透明值 0 表示编辑，255 表示保护。API 也接受原始底图坐标系、原始尺寸的 RGBA PNG；它与底图应用同一次方向变换。拒绝软 Alpha、空或全图选区、越界、错误尺寸/格式/方向、动画、多帧及超限文件。当前上限 25 MB、1600 万像素，替身输出尺寸带 `test_only` 标记。
3. 确认页面展示已保存要求、Alpha 蒙版、实际尺寸及编辑像素数。确认绑定不可变输入 hash 和任务版本；再次修改输入会取消当前选择。历史蒙版需显式选择后确认。来源必须是同任务、同位置、可用且已结束的成品及其底图，同一位置最多一个活动操作。
4. 确认创建一个 `image/revision` 操作。模型输入以所选底图为第一张，保留商品原图证据；原宣传文案及本地合成配置不进入模型请求。M1-03 只允许 `mock/stub`，每次实际图像请求计入原实验共享的 12 次上限，不自动重发。
5. 编辑产出独立底图；随后复用原 `TextLayerVersion`、`LayoutVersion` 和 M1-02 compose/store 管线追加 `CompositeVersion`。父成品、新底图、原文字/布局和 MaskAsset 均可追溯；不会改变任何位置的 first_attempt，也不会自动切换选中的历史预览。
6. 合成前校验结果为 PNG、方向已归一且尺寸相同，记录 RGBA 区域内外变化像素。替身的区域外差异为零不证明真实模型保真。新旧成品预览与下载各自绑定同一不可变文件。
7. 取消接受后停止新请求和合成；已返回的迟到底图仅留历史。未知结果不会重发，关闭等待不清除未知记录或费用；明确重试要求重复计费确认并消耗新额度。合成/存储故障沿 M1-02 有限本地恢复处理，继续同一 Attempt；明确结束后的修复保留来源且不调用模型。
8. 409/422、响应丢失及恢复保留当前输入。恢复旧准备请求后仍保留后来输入，须显式选择已保存版本。运行期间只轮询轻量 status；新产物或结束时刷新详情，选中预览与历史保留。

## 实现与迁移

| 层 | 入口与变更 |
| --- | --- |
| 输入与存储 | `infrastructure/image/masks.py`：方向、坐标、Alpha、摘要检查及像素差；新文件按内容摘要独立存储 |
| 用例与 API | `application/mask_edit.py`；`presentation/routes/prototype_masks.py`、`presentation/schemas/prototype_masks.py`：准备、确认、授权预览，沿原幂等事务入口 |
| 执行 | `execution/legacy_inputs.py` 过滤模型输入；`model_gateway.py` 替身；`composition/execution.py` 复用原层和本地恢复；`result_store.py` 正确结束取消后的迟到存储 |
| 数据 | 迁移 `20261130_0036` 在现有 Base 添加不可变 `mask_assets` 及归属约束，仅为经 MaskAsset 证明的编辑开放跨底图父成品关系 |
| 界面 | `MaskEditor.tsx`、`maskSelection.ts`，嵌入原成品面板；请求集中在 `api.ts`，DTO 同步；界面遵循当前中文基线 |

0035→0036 保留旧表所有行和文件摘要；旧版本不回填蒙版或新成品。普通文字草稿继续要求父成品对应同一底图。禁止降级删除账本。原 M1-02 专项迁移夹具固定到 0035；全链迁移夹具通过 Alembic 元数据读取当前 head，避免新迁移后仍断言旧版本。

## 隔离环境与复现

工作树仅 `D:/Code/ProductFlow/.local/worktrees/m1-03` 可写。独立 run 为 `m103-mask-01`，环境 ID `m1-01:m103-mask-01:a4f60b22-d527-4086-9f30-f958dad2c117`；PG/Redis/API/Web/CDP 端口依次为 **39700–39704**。PG 集群、数据库角色和迁移夹具、Redis 标记/队列、cookie、storage/tmp/cache 均独立。依赖工具只读复用，私有密码、字体、日志和缓存不入 Git。

依赖按两个锁文件离线准备；本机 Hatch 不接受现有 `readme = "../README.md"` 的 editable 构建，因此使用 `uv sync --directory backend --extra dev --frozen --offline --no-install-project`，验证 runner 明确设置本树 `PYTHONPATH`。前端通过 runner 的已固定 Node/pnpm 工具执行，避免宿主 pnpm 自动安装到全局缓存。

新增 run 自动注册 `mask_migration` 空夹具；既有 run 用 `add-fixture --fixture-suffix mask_migration` 追加，禁止重置已有库。沿 [M1-01](M1-01-VERIFICATION.md) 准备、迁移、seed 和安装前端依赖后执行：

```text
python scripts/verify_m101.py run --run-id <run-id> --mode unit -- python -m pytest -c backend/pyproject.toml backend/tests -q
python scripts/verify_m101.py run --run-id <run-id> --mode integration -- python -m pytest -c backend/pyproject.toml backend/integration_tests -q
python scripts/verify_m101.py run --run-id <run-id> --mode unit -- pnpm --dir web lint
python scripts/verify_m101.py run --run-id <run-id> --mode unit -- pnpm --dir web test:run
python scripts/verify_m101.py run --run-id <run-id> --mode unit -- pnpm --dir web build
python scripts/verify_m101.py start-app --run-id <run-id>
python scripts/verify_m101.py pause-delivery --run-id <run-id>
python scripts/verify_m101.py run --run-id <run-id> --mode integration -- node scripts/m101_ui_regression.mjs
python scripts/verify_m101.py resume-delivery --run-id <run-id>
python scripts/verify_m101.py m102-ui --run-id <run-id>
python scripts/verify_m101.py m103-ui --run-id <run-id>
python scripts/verify_m101.py stop --run-id <run-id>
```

集成套件独占 worker 生命周期；等待完成后才启动 API/投递。先跑 M1-02 浏览器，M1-03 复用它记录的任务及十个原始成品，追加一个蒙版请求。完整浏览器链使用新的验证 run；已消耗额度和历史证据不能清零后重演。两套后续浏览器沿 M1-02 外层 Windows Job 监督和投递握手，退出时等待进程树归零；不额外运行 `start-web`。

## M01–M10 验收与证据

2026-11-30 最终组合通过：后端 **400** 项、真实 PG/Redis **126** 项、前端 **173** 项，Ruff、前端 lint、TypeScript/Vite 构建均通过；M1-01/M1-02/M1-03 浏览器分别 **9/10/7** 项通过。证据根目录为 `.local/verification/m1-01/m103-mask-01/evidence/`；`commands.jsonl` 关联成功和失败原始日志，`stub-requests.jsonl` 为实际替身传输日志。

| 检查 | 本轮最终证据 |
| --- | --- |
| 后端400 | `command-1796007750-a8aca7.log` |
| PG/Redis126 | `command-1796007734-baa776.log` |
| 前端173 / lint / build | `command-1796006058-1321a3.log` / `command-1796006791-9df236.log` / `command-1796006688-2d869c.log` |
| Ruff | `command-1796007980-de175b.log` |
| M1-01浏览器9 | `ui-fixed-1796007349489`、`command-1796007349-831958.log` |
| M1-02浏览器10 | `m102-ui-1796007436610`、`command-1796007435-450220.log` |
| M1-03浏览器7 | `m103-ui-1796008303219`、`command-1796008302-1bee53.log` |

M1-03 实际指针框选后新增一个图像请求：该任务总 ModelCall 11→12（含原文本请求），图像额度10→11。新成品复用原文字/布局 ID，区域内改变57,780像素、区域外0；实际尺寸900×1600仅为本次替身夹具。3次真实未完成轮询跨2,136ms；详情刷新、旧预览与历史保护断言通过。新旧文件均经浏览器实际下载并核对 SHA-256。截图包括选区、Alpha确认、结果和桌面深色；已目视核对截图及新下载成品。

迁移夹具保留40张旧表和2个底图/成品文件摘要。停止本 run 后，260个登记的PID/创建时间均退出，39700–39704可独占绑定，数据库、产物与证据保留，见 `final-cleanup.json`。最终API按身份单独重启加载恢复修复，最终浏览器前后253个源码文件摘要一致。

保护摘要的时间范围为组合回归开始至清理结束。M1-01的581文件、M1-02的619文件及两者HEAD/status不变。原目录486个登记文件中17个文档/规范文件出现并行变更，HEAD未变、status变化；本聊天仅只读记录差异，未覆盖或纳入M1-03提交，见 `protected-files-review.json`。不将原目录写作“全程未变化”。

| ID | 条款 | 证据入口 |
| --- | --- | --- |
| M01 | AC12/70 | `test_mask_inputs.py`：EXIF1–8、contain 留白、像素边界、PNG/RGBA、非法 Alpha/尺寸/方向及 RGBA 区域差 |
| M02 | AC11/12 | `test_mask_edit.py`、`mask-isolation-*.json`：同位置新底图、原商品证据、模型无原文案，其他九位置及全部旧文件摘要不变 |
| M03 | AC12/38/41 | 同一文字/布局 ID、父成品、新旧预览/下载字节及像素差报告；浏览器实际下载 SHA |
| M04 | AC13/32/58 | 响应丢失 unknown、重复执行零增量、关闭等待、显式确认重试及旧 unknown 留存 |
| M05 | AC11/55/64 | 两 PG 连接并发确认；两 Redis worker 八次重复投递仅一次请求；其他九位置首轮运行时就绪位置可编辑；取消前/后及迟到历史 |
| M06 | AC31/33/34 | 首轮十次＋编辑两次共享上限，第十三次 dispatch_blocked；准备/合成/恢复零模型调用 |
| M07 | AC59/61 | 本地有限截止、同 Attempt 继续、结束后本地修复；M1-02 组合套件覆盖 compose/store 崩溃和 receipt |
| M08 | 历史保护 | `test_mask_migration.py`、`mask-migration.json`：真实 0035→0036 所有旧表/文件摘要；PG 不可变与归属约束；旧版本下载 |
| M09 | UI | `m103_ui_regression.mjs`：真实指针框选、409/422/响应丢失保留、明确确认、轻量轮询、自动新历史、旧预览保留、桌面浅色/深色 |
| M10 | 组合 | 完整后端、真实 PG/Redis、前端三项、M1-01/02/03 浏览器及本 run 清理；保护范围与时间见实际摘要报告 |

## 本轮发现与后续边界

- 取消后已收到的底图原来在存储结束后仍可能留下 running 操作。现仅在已取消且尚未终结的操作上结束 Attempt，保留迟到文件、ModelCall 结论及费用；取消前后专项覆盖。
- 成品查询只按位置内版本号排序，使十个版本 1 的顺序不确定。现增加创建时间与 ID，保留全部历史内容比较；未弱化保护断言。
- 首轮组合中四个迁移断言固定旧 head，已改为当前 Alembic head；固定 0034→0035 的 M1-02 夹具仍明确使用旧终点。所有失败日志保留。
- 首轮 M1-03 浏览器发现 `mask` 未登记到通用提交查询/解除阻塞范围，丢失响应后查询返回 422。已同步查询 allowlist 和 resolve schema，增加准备/确认两条真实提交丢响应、同键重放及摘要关闭后的迟到请求拒绝测试。

真实模型、商品保真、区域外语义稳定、正式尺寸冻结、采用/R0、正式权限留存、生产容量与恢复、M2 均待后续独立验证。本轮不调用真实模型、不发布。
