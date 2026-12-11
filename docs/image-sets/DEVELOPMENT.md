# 商品套图：分析、策划、生成与版本操作

当前分支实现共享管理员强制登录、草稿和素材保存、异步七段分析回填、逐图策划候选和显式版本选用，
以及逐图生图、可编辑文案排版、单张画面重做、版本反馈和每轮当前成品选择。
它是独立的灵活套图功能试用版；正式固定十位置批次、单规格与 R0 规则保持。
商品关联属于后续阶段。共享口令使用者可以查看和编辑全部套图。

右侧单图目标工作流已实现逐槽目标图、方案确认、首图、自然语言改稿及按版本 AI 检查。
使用方法、调用费用和兼容交付顺序见 [单图工作流说明](REFERENCE_WORKFLOW.md)；应用内帮助为
`/help?page=image-set-workflow`。下文的旧整套策划与本地 overlay 操作保持原语义。

## 页面操作

进入 `/product-images` 并验证共享登录。可以先填写商品信息，再上传原图及其他角度图，最多六张。
“保存草稿”保存七段信息、平台、文案语言、数量与两组尺寸；“已保存套图”恢复记录。
图片逐张提交，成功项立即保留；损坏或格式无效的图片单独提示，后续有效图片继续保存。
遇到权限、版本冲突或未知提交时暂停；核验成功只清理对应的待处理项，其余失败或未开始项等待显式继续。
失败项可以逐张重试或放弃。第一张当前素材显示为主图，删除后由剩余首张接替，重新打开记录保持顺序。
悬浮或键盘聚焦缩略图可预览和删除；“清空”逐张移除当前素材引用，遇到未知结果即暂停。
核验清空结果后不会自动继续删除，原始文件和历史引用保留。

原文件不设单张字节上限，超过 25 MiB 也可上传。超过 10 MiB 时，确认画质风险后才上传原始文件；取消不提交。
套图原图默认最高 8000 万像素（例如 10000 × 8000），通过独立配置 `image_set_upload_max_pixels` 管理。
优先保持原分辨率；只有最终 PNG 超过 10 MiB 时才等比例缩小。原始 JPEG 小于 10 MiB 并不保证转成 PNG 后仍小于上限。
原文件完整保留，其他上传入口的 `upload_max_pixels` 不受此项调整影响。
服务器处理期间显示等待状态，完成后展示真实原始/处理后大小。切换套图会清除尚未确认的本地选图。
作品库和商品库入口当前为明确标注的来源示例，导入功能尚未接通。

“AI 分析商品”先保存当前输入，再提交后台任务。分析期间输入锁定，需要修改时点击“取消分析后修改”，
等待确认后编辑，再显式分析。成功时七段建议自动回填；“分析依据与历史”显示来源和未知项。
人工修改和 AI 回填均不等于事实核实。再次分析会保留未修改建议的 AI 来源。

取消无法保证撤回已发送给供应商的请求。迟到结果保留在历史，不覆盖当前草稿。请求结果未知时保留
未确认费用，重新分析需要确认可能重复计费。保存响应丢失时，页面提供“核验上次提交”，不会重复提交。

“预览生成方案”打开逐图编辑区，点击“AI 策划套图”才调用模型。原图和已有人工信息可以直接开始，
商品分析不是必经步骤。系统按当前 1–10 张、类型、序号、两组尺寸和文案语言生成方案，保存用途、
产品文案、无营销文字底图提示词，以及各字段的来源和未知项。

“保存方案”只保存人工编辑，不调用模型。“重新策划新版本”先保存输入和手稿，再生成完整候选方案，
包括此前人工修改过的字段。AI 完成后当前稿保持原样；首次策划也需要在“方案版本与依据”明确选用。
“采用此方案”切换当前版本；有未保存手稿时，按钮显示“保存当前稿并采用此版”，先保存手稿再切换。
旧稿、人工清空的值、新候选及原始建议均保留在版本历史中，可再次选用；选用本身不调用模型。
停用类型或减少数量不会删除当前手稿，恢复对应位置后可继续编辑。策划期间同样先取消再修改；迟到结果只进入历史。

文案支持中文、马来语、印尼语和菲律宾语，各语言独立保存和恢复。切换语言本身不翻译或调用模型。
商品输入变化会提示当前方案依据可能过时；保存手稿或选用旧版不会更新旧 AI 依据，也不等于事实核实。
跨窗口修改会阻止旧方案覆盖新版本，并保留本地手稿供核对；“重新载入最新方案”需要显式确认放弃手稿。
“方案版本与依据”按需读取不可变历史，包括 AI 原始建议和人工保存版本。选用响应丢失时同样通过
“核验上次提交”恢复结果，不重复选用，也不自动发起策划。

选用方案后，“确认并生成”保存不可变输入并逐张异步生成。AI策划同时提供初始文字位置、字号和留白，
图片模型生成无营销文字底图，服务端自动叠加已确认文案，输出可预览和下载的成品。
空文案允许无字成品；底图按比例适配画布，允许放大并补背景，不裁剪或拉伸。
生成期间可以编辑左侧下一稿，已受理图片继续使用原快照。当前轮结束或取消后才可启动另一整套。

“编辑文案与排版”可以修改文案、字号和坐标，也可用鼠标或键盘移动文字框。保存并预览后明确确认新版本；
缺字、字体缺失或溢出会保留编辑并阻止确认。此操作复用无字底图，不请求文本或图片模型。
系统保存独立图层与版本；下载PNG的图文合为一体，与保存后的预览使用同一文件。

“修改画面”基于当前正在查看版本的无字底图和历史商品原图，继承该版文案、字号、位置、尺寸与语言，
仅修改本次画面提示词。保存并检查输入后再确认发送一次图片请求，返回后自动叠回原文案。
主商品原图必选，底图也占模型图片名额；容量不足时需明确选择补充原图，系统不会静默舍弃。
该历史主图不会因左侧删除或重排当前素材而改变。

本轮其他位置生成时，可以重做已完成的单张图；同一位置的活动或未决操作会阻止重复受理。
已结束旧轮重新编辑会显示其进度，并阻止同时启动另一轮。已取消轮的有效成品只能明确创建新的单张修订轮，
须等待其他活动轮结束；旧轮取消状态、版本和选择保留。取消后迟到的有效成品也可作为新轮来源，
仅有底图时不会恢复已取消轮的合成。

每个成品版本可标为“采用”“弃用”或“待定”，新成品默认待定。采用多个版本后，需另行明确选择本轮本位置的
一个“当前成品”；查看历史、生成新图、改字或收到迟到结果均不会自动替换它。撤销当前版本的采用会同时清空
选择，不自动选替代版。每轮独立保存选择，“反馈与选择记录”可查看操作人、时间和历史。
共享登录期间操作人代表共享账号，不能据此追责到真实个人。反馈、选择与预览均不调用模型或记为下载。
跨轮历史标明所属轮次，可跳转查看；跳转本身不改变采用或当前选择。

## 配置与运行

套图迁移为 `20261202_0037` 至 `20261202_0041`，在已确认的目标环境备份后升级。
0037 新增套图记录，0038 保存原始尺寸、处理后字节数和是否缩小的信息，旧素材未知信息保持空值；
0039 新增方案版本、各语言当前版本指针及策划活动指针，校验同根/语言归属、版本不可变和分析/策划互斥。
候选选用调整复用这些表，无新增迁移。新受理策划保存 `planning_mode=candidate`；此前已受理的
旧快照仍执行原来的手改字段保护和自动回填合同，历史快照和版本不改写。
0040新增稳定图片位置、生成轮次、图层归属和下载完成记录；0041新增画面修订草稿、反馈/选择状态及审计事件，
并对取消轮单张续作与跨底图版本来源增加数据库约束。原正式生产和合成数据/约束继续保留。
迁移保留旧记录和文件；不提供删除新业务证据的
降级操作。旧版本软件回退需要保留新增数据，并停止不兼容的套图消费进程。

API、worker、publisher、scanner 必须使用同一数据库、存储、Redis namespace 和执行环境配置。

| 配置 | 默认 / 含义 |
| --- | --- |
| `IMAGE_SET_EXECUTION_ENABLED` | `false`；显式启用套图后台执行 |
| `IMAGE_SET_REAL_REQUEST_LIMIT` | `0`；真实请求总额度，unknown/取消不退款或重置 |
| `IMAGE_SET_ANALYSIS_TIMEOUT_SECONDS` | `180`；分析和策划单次供应商等待上限 |
| `IMAGE_SET_GENERATION_TIMEOUT_SECONDS` | `180`；生图和画面重做单次供应商等待上限 |
| `EXECUTION_ENVIRONMENT_ID` | 独立环境标识，不能保留 disabled |
| `EXECUTION_RELEASE_ID` | 本轮软件执行版本 |
| `EXECUTION_QUEUE_NAME` | 套图队列使用其 `.image_sets` 后缀 |
| `EXECUTION_REDIS_NAMESPACE` | 与其他运行环境隔离 |
| `IMAGE_SET_MAX_ASSETS` | `6` |
| `IMAGE_SET_REFERENCE_WORKFLOW_ENABLED` | 默认 `false`；控制新增单图目标工作流准入，关闭后保留已受理执行与历史 |
| `IMAGE_SET_UPLOAD_MAX_PIXELS` | `80000000`；套图原图独立像素上限，最高8000万 |
| `IMAGE_SET_INFO_MAX_LENGTH` | `16000`，七段信息总长度 |

文本 provider 复用已有 text binding：分析使用 `brief_model`，策划使用 `copy_model`；profile 需要具备
`text_responses` 能力并支持图片输入和
结构化 Responses 输出。profile 可用 `image_input_max_bytes`、`image_input_max_count`、
`image_request_max_bytes` 表达更低的网关限制。受理分析后，代码不会二次压缩或换图绕过供应商限制。

服务端保留原始文件，使用 Pillow 将工作PNG处理到≤10MiB；保留透明背景和EXIF方向，必要时等比例缩小，
不裁剪。预览和分析使用同一份最终PNG。上传窗口的独立缩略图组件通过控制器接入，
其 API 调用、幂等收据、逐项失败队列和清空顺序仍由套图控制器管理。

`IMAGE_SET_UPLOAD_MAX_BYTES` 已退役，已有环境变量和数据库设置不再生效，旧导出配置中的该键在导入时忽略。
套图仍校验格式、静态帧和 `IMAGE_SET_UPLOAD_MAX_PIXELS`；其他模块继续使用各自上传限制。
Compose 的 Nginx 仅对 `/api/image-sets/{id}/assets` 取消请求体大小限制，其他路径保持 20m；
外部另有反向代理时也需允许此路径传入原文件。模型请求继续校验最终工作副本和供应商限制。

在已配置 Python 导入路径和环境的后端进程中分别运行：

```text
python -m productflow_backend.image_set_worker worker
python -m productflow_backend.image_set_worker publisher
python -m productflow_backend.image_set_worker scanner
```

mock binding 不调用外部模型，页面明确标为模拟分析或模拟策划。真实调用还要求 `PROTOTYPE_EXECUTION_ENABLED=false`、
`EXECUTION_STUB_ONLY=false`、已配置凭据及明确预算；不要通过改变既有原型验证实例来启用真实请求。
首次付费验收需明确样本、模型和次数。现有 legacy 路径的完整计费改造不属于此阶段。

## 独立验证

`scripts/verify_image_sets.py` 复用既有隔离验证运行器，默认 run-id `image-set-phase1`；
默认端口为 PostgreSQL 27432、Redis 28379、API 29392、Web 29393。它验证进程/数据库身份，
不会连接常规开发或用户业务数据库；真实网络模型调用保持关闭。

```text
backend/.venv/Scripts/python.exe scripts/verify_image_sets.py prepare
backend/.venv/Scripts/python.exe scripts/verify_image_sets.py migrate
backend/.venv/Scripts/python.exe scripts/verify_image_sets.py start
backend/.venv/Scripts/python.exe scripts/verify_image_sets.py start-web
backend/.venv/Scripts/python.exe scripts/verify_image_sets.py test
backend/.venv/Scripts/python.exe scripts/verify_image_sets.py ui
backend/.venv/Scripts/python.exe scripts/verify_image_sets.py ui-planning
backend/.venv/Scripts/python.exe scripts/verify_image_sets.py ui-generation
backend/.venv/Scripts/python.exe scripts/verify_image_sets.py stop
```

`restart` 只重启此 run 已记录的 API 和三个套图进程。浏览器验证由父进程管理 Windows Job，
包括异常退出后的浏览器回收和暂停 worker 的恢复。测试证据位于该工作区
`.local/verification/m1-01/image-set-phase1/evidence/`；不删除失败证据或重建数据以绕过额度。
`ui` 覆盖上传和七段分析，`ui-planning` 覆盖直接策划、候选不覆盖当前稿、先保存后选用、返回旧版、
语言/位置恢复、取消、保存及选用断连核验、跨窗口方案冲突和明暗主题。模拟策划通过不证明真实模型输出质量或翻译准确性。
`ui-generation`覆盖生成、零模型改字、历史预览/下载、反馈与当前选择、画面修订、断连核验及取消轮单张续作。
生图绑定当前支持 `mock` 与 `openai_images`；其他已有图片适配器仍保留在原模块。

详细接口和并发约束见 [后端规范](../../.trellis/spec/backend/image-set-analysis.md)；
页面状态与断连恢复见 [前端规范](../../.trellis/spec/frontend/image-set-analysis.md)。
生成/版本操作见 [后端生成规范](../../.trellis/spec/backend/image-set-generation.md)和
[前端生成规范](../../.trellis/spec/frontend/image-set-generation.md)；
本阶段验收记录见 [单张重做与版本反馈](../verification/image-set-result-actions/README.md)。
