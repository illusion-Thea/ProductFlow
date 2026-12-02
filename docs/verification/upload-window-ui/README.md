# 上传窗口与 AI 窗口集成验证

## 范围与合同

上传分支基于 `develop` 的 `416609413a989a307a64e32000192d977eda12f8`。本次交付包含上传模块及与 AI 基础实现的集成验证；实际长期分支晋级另行绑定 PR/source/base SHA 确认。

当前规则（2026-12-02 用户更新）：最多 6 张，原图默认最高 8000 万像素；原文件不设字节上限，超过 25 MiB 也由服务端处理；预览和分析工作副本为不超过 10 MiB 的 PNG，保留透明和正确方向，必要时等比例缩小、不裁剪。原始文件由 AI 的存储流程保留。以下首阶段验收数字对应当时版本，本次限制修复另行验证。

空态为虚线框内的本地上传主按钮、并排作品库/商品库入口及容量说明。有图后显示约 80 px 的紧凑缩略图，每行最多三张并自然换行，下方提供继续上传和清空。第一张下方标“主图”，其余为补充图。悬浮和键盘聚焦显示预览、删除；预览打开暗色遮罩大图，删除直接执行。删除首张后，剩余第一张为主图。作品库和商品库仅展示示例、搜索和空态，不导入真实素材。

大于 10 MiB 且通过输入校验的原文件先显示压缩确认；取消不发请求，确认时再次校验锁和容量，原始字节由后端处理。上传期间显示受控等待遮罩，覆盖网络传输和后端处理，不显示虚假百分比或取消承诺。AI 分析锁定期间可预览，修改图片需先取消分析。

### 上传分支的文件所有权

- `web/src/pages/product-image-set/upload/`：受控展示组件、类型、文案、局部样式和选择校验。
- `backend/src/productflow_backend/infrastructure/image/upload_processing.py`：无存储、HTTP、数据库、队列和模型调用的 Pillow 模块。
- `backend/tests/test_upload_processing.py`：格式、容量、方向、透明、动画、像素和并发约束。
- `scripts/upload_window_ui_regression.mjs`：独立组件浏览器验收，不请求业务 API。

共享页面、Hook、API/DTO、数据库、迁移和处理接线由 AI 分支负责。双方组合时，同名上传模块必须具有相同内容哈希；不得各自修改后用冲突覆盖另一方。

### 图片处理接线

`process_upload_image(content, max_pixels=..., max_output_bytes=...)` 返回 `ProcessedUploadImage`：`content`、`width`、`height`、`original_size`、`resized`、`mime_type="image/png"`，以及由实际内容计算的 `processed_size` 属性。

`UploadProcessingError(ValueError)` 分类为：`empty_image`、`invalid_image`、`unsupported_format`、`animated_image`、`pixel_limit`、`output_too_large`。原图字节上限取消后不再产生 `input_too_large`。调用方负责 HTTP 映射和运行时限额。直接保存返回的 PNG；再次编码会改变容量和哈希。原图、工作副本各自的元数据必须与真实字节一致。

Python 3.12 的 `warnings.catch_warnings` 会修改进程全局过滤器；处理函数使用显式像素检查，不在并发请求中临时修改警告策略或 Pillow 全局配置。

### 前端接线

`ProductImageUploadPanel` 接收有序 `{id,name,url,originalBytes?,processedBytes?,width?,height?}` 列表、禁用原因、上传状态和回调。`onFiles(File[], replace?)` 返回 `void`，不代表上传已完成；服务端结果由 AI Hook 提供。替换参数保持向后兼容，截图版缩略图不再显示替换按钮。

`request` 明确区分 `idle / processing / failed / unknown`；仅确定失败提供重试/移除失败草稿，未知结果只能核验原提交。保留 save-before-upload、版本校验、幂等回执、逐张失败处理及分析锁。组件不管理调用方 object URL，不调用 API，不伪造上传进度。

失败状态可带 `items?: readonly {name: string, error?: string}[]`；`onRetry(index?)`、`onDiscard(index?)` 支持逐项操作。没有错误的条目表示尚未开始，可继续上传。未知请求不能重发。

`onClear?: () => void` 和 `clearing?: boolean` 由 AI Hook 控制。清空逐张移除当前已保存素材引用，每次使用最新 `row_version`；未知/冲突立即暂停，核验不自动继续删除。失败上传草稿另由放弃操作处理。展示组件不循环调用 `onRemove`，不删除原始文件或历史引用。

## 验证结果

2026-12-02，上传模块与 AI 最终 v3 在独立合成工作区完成以下检查。模型请求均使用模拟传输，未新增真实付费调用。

| 检查 | 当前证据 |
| --- | --- |
| Pillow 模块 Ruff、单测 | 39 项通过，包含真实 10 MiB 和 Python 3.12 并发回归 |
| 截图版前端 lint、单测、构建 | 全部门禁通过，27 文件 / 210 项测试；Vite 保留既有大块体积提示 |
| 截图版组件浏览器交互 | 五组检查通过，覆盖确认取消、原始字节交付、网格/主图/预览、失败未知、清空、来源及明暗/桌面缩放；零运行时异常、零业务 API 请求 |
| AI 共享接线与规范化元数据 | 最终 `image-set-phase1-v3` 的 76 文件逐项验入独立合成树；双方 12 个重叠文件哈希一致 |
| 独立合成树后端门禁 | Ruff、全量 465 项测试通过；保留 28 条已有弃用警告 |
| 独立合成树前端门禁 | v3 的 lint、29 文件 / 219 项测试、类型检查及构建通过 |
| 独立 PostgreSQL/Redis | 0038 全链升级与 4 项 PostgreSQL/Redis 集成通过；v3 未改变后端、迁移或集成测试 |
| 双窗口完整浏览器验收 | v3 的 11 组检查通过，运行时异常为 0；覆盖上传、分析、清空、断连核验、主题和键盘行为 |
| Git 合并结果 | v3 运行代码快照演练通过，合并输出与实际测试工作树相同；全交付演练的独立结果文件见下文 |

独立组件检查：`node scripts/upload_window_ui_regression.mjs`。可用 `UPLOAD_UI_PORT` 和 `UPLOAD_CDP_PORT` 指定未占用端口；`UPLOAD_UI_IMAGE_PATH` 指定本地 PNG 作为测试输入。脚本使用独立临时浏览器资料，完成后关闭自身进程。它不替代服务端、AI 或实际合并验收。

模块冻结快照为 `upload-window-v1`（10 个前端文件、2 个后端文件），保存在任务工作区 `.local/integration-snapshots/`；每个文件包含路径、SHA-256 和字节数。最终交付快照 `upload-window-delivery-v1` 在相同 12 个文件之外增加本报告、`design-qa.md` 和独立组件浏览器脚本，共 15 个文件。视觉证据位于 `.debug/upload-window-39304/evidence/`，StrictMode 最终交互证据位于 `.debug/upload-window-37464/evidence/`，对照结论见根目录 `design-qa.md`。本地验证夹具不使用业务账号或模型密钥。

## 独立集成输入与环境

- 上传模块 manifest SHA-256：`eb2b67f2010e8a9f0fc1b0fab69a4853a5b185f9840d8d40ffdc534a3b4a964c`。
- 最终 AI v3 manifest SHA-256：`13d47d39e40843e3d84ae76ad11f2fad3b69906712161f69b50939abe5851cce`。
- 当前 `develop` 已 fetch 并与远端引用核对，仍为 `416609413a989a307a64e32000192d977eda12f8`。
- 独立运行 ID：`upload-ai-20261202`；PostgreSQL 28432、Redis 29379、API 29412、Web 29413、浏览器调试 29414。数据库角色、Redis 标记、进程身份和路径均经 `verify_m101.preflight` 检查。模型传输为模拟，真实请求额度为 0。

后端使用本合成树独立的 Python 3.12 虚拟环境，按 `backend/uv.lock` 安装：`uv sync --directory backend --extra dev --frozen --no-install-project`。源码通过既有验证器的 `PYTHONPATH` 加载。没有修改用户主环境；`--no-install-project` 避免仓库已有 `readme = "../README.md"` 与新版 Hatchling 的 editable 打包约束冲突。验证器的外层进程使用 `PYTHONIOENCODING=utf-8`，防止 Windows GBK 输出截断检查记录。

执行 `scripts/verify_image_sets.py migrate` 后启动该运行 ID 的 API、worker、publisher、scanner 与 Web，再执行 `test` 和 `ui`。真实 Redis 测试依赖已启动的专属 worker；浏览器输入夹具为 64 × 96 的合成 PNG。测试证据保存在该运行 ID 的 `evidence/`，不使用原型环境或其他聊天占用的端口。

完整证据位于独立集成工作区下的 `.local/verification/m1-01/upload-ai-20261202/`：

- 后端：`evidence/upload-combined-pytest-1796184755-17c638.log`，465 项通过；`evidence/command-1796184909-541f5c.log`，4 项 PostgreSQL/Redis 集成通过。
- v3 前端：`evidence/upload-v3-web-lint-1796185323-7a1407.log`、`upload-v3-web-tests-1796185352-ca2b37.log`、`upload-v3-web-build-1796185374-b6950b.log`，均退出 0。
- v3 浏览器：`evidence/image-set-ui-1796185406962/results.json`，11 组通过，`errors=[]`；同目录含明暗主题、上传预览和分析历史截图。故意注入的格式拒绝 400、版本冲突 409 均被预期处理。

浏览器重点验证：取消大图确认产生 0 次上传请求；确认后传递原始字节且等待真实回执；失败文件可逐项重试或放弃，成功图片保留；未知上传先核验，不重复发送。清空在第二次 DELETE 已提交但回执丢失时暂停，核验后不继续删除，用户再次清空才移除剩余引用；历史预览仍可访问。v3 还验证了保留失败文件时，保存/清空不会误显示上传处理或上传未知状态。切换组后未确认的本地文件被组件 key 隔离。

上传、预览、删除、清空与 AI 保存、取消、重新分析、回填、断连恢复均在同一完整应用中验证。上述结果证明本次固定版本的组合行为，不代替真实模型效果或未来生产发布验收。

以下截图来自上述独立浏览器验收，使用合成测试图片与模拟分析结果：

![上传窗口与 AI 首阶段集成页面](screenshots/desktop-light.png)

## 合并演练

以临时 `GIT_INDEX_FILE` 从共同基线分别创建上传树和 AI 树，按各自 manifest 验证原始字节，再用 `git merge-tree --write-tree --merge-base=<base> <upload-tree> <ai-tree>` 执行真实合并算法。相同路径的 12 个模块内容完全一致。随后与当前 `origin/develop` 再合并，并与实际验证工作树生成的树比较。

v3 运行代码快照三项结果（上传与 AI 合并、再与 develop 合并、实际测试工作树）均为 `26a4ef6c42066b34416fee140933206372d0e812`，没有冲突。证据为运行目录下 `merge-code-v3/result.json`。

全交付演练使用上传的 15 文件快照与 AI v3 的 76 文件快照，共 79 个不同路径。新增的 3 个路径仅为验证脚本和报告；12 个上传模块保持冻结内容。完整树哈希、当前目标 SHA、路径重叠及结果保存在 `merge-delivery-v3/result.json`，独立于本报告保存以避免报告内容与自身树哈希循环依赖。

演练使用临时索引，没有创建业务提交、移动分支、推送或执行 PR 合并。实际长期分支晋级仍须绑定当时的具体 PR/source/base SHA；版本或目标基线变化后需要重新执行相应检查。
