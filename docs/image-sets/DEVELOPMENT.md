# 商品套图：保存、七段分析与逐图策划

当前分支实现共享管理员强制登录、草稿和素材保存、异步七段分析回填、逐图策划候选和显式版本选用。
它是独立的灵活套图功能试用版；正式固定十位置批次、单规格与 R0 规则保持。生图、合成、
成品版本操作和商品关联仍属于后续阶段。共享口令使用者可以查看和编辑全部套图。

## 页面操作

进入 `/product-images` 并验证共享登录。可以先填写商品信息，再上传原图及其他角度图，最多六张。
“保存草稿”保存七段信息、平台、文案语言、数量与两组尺寸；“已保存套图”恢复记录。
图片逐张提交，成功项立即保留；损坏或格式无效的图片单独提示，后续有效图片继续保存。
遇到权限、版本冲突或未知提交时暂停；核验成功只清理对应的待处理项，其余失败或未开始项等待显式继续。
失败项可以逐张重试或放弃。第一张当前素材显示为主图，删除后由剩余首张接替，重新打开记录保持顺序。
悬浮或键盘聚焦缩略图可预览和删除；“清空”逐张移除当前素材引用，遇到未知结果即暂停。
核验清空结果后不会自动继续删除，原始文件和历史引用保留。

原文件超过 10 MiB 时，确认画质风险后才上传原始文件；取消不提交。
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
“确认并生成”仍未接通，属于后续阶段。

## 配置与运行

新迁移为 `20261202_0037`、`20261202_0038` 和 `20261202_0039`，在已确认的目标环境备份后升级。
0037 新增套图记录，0038 保存原始尺寸、处理后字节数和是否缩小的信息，旧素材未知信息保持空值；
0039 新增方案版本、各语言当前版本指针及策划活动指针，校验同根/语言归属、版本不可变和分析/策划互斥。
候选选用调整复用这些表，无新增迁移。新受理策划保存 `planning_mode=candidate`；此前已受理的
旧快照仍执行原来的手改字段保护和自动回填合同，历史快照和版本不改写。
迁移保留旧记录和文件；不提供删除新业务证据的
降级操作。旧版本软件回退需要保留新增数据，并停止不兼容的套图消费进程。

API、worker、publisher、scanner 必须使用同一数据库、存储、Redis namespace 和执行环境配置。

| 配置 | 默认 / 含义 |
| --- | --- |
| `IMAGE_SET_EXECUTION_ENABLED` | `false`；显式启用分析和策划执行 |
| `IMAGE_SET_REAL_REQUEST_LIMIT` | `0`；真实请求总额度，unknown/取消不退款或重置 |
| `IMAGE_SET_ANALYSIS_TIMEOUT_SECONDS` | `180`；分析和策划单次供应商等待上限 |
| `EXECUTION_ENVIRONMENT_ID` | 独立环境标识，不能保留 disabled |
| `EXECUTION_RELEASE_ID` | 本轮软件执行版本 |
| `EXECUTION_QUEUE_NAME` | 套图队列使用其 `.image_sets` 后缀 |
| `EXECUTION_REDIS_NAMESPACE` | 与其他运行环境隔离 |
| `IMAGE_SET_UPLOAD_MAX_BYTES` | `26214400`，25 MiB，套图专用 |
| `IMAGE_SET_MAX_ASSETS` | `6` |
| `IMAGE_SET_INFO_MAX_LENGTH` | `16000`，七段信息总长度 |

文本 provider 复用已有 text binding：分析使用 `brief_model`，策划使用 `copy_model`；profile 需要具备
`text_responses` 能力并支持图片输入和
结构化 Responses 输出。profile 可用 `image_input_max_bytes`、`image_input_max_count`、
`image_request_max_bytes` 表达更低的网关限制。受理分析后，代码不会二次压缩或换图绕过供应商限制。

服务端保留原始文件（默认上限25MiB），工作PNG必须≤10MiB；保留透明背景和EXIF方向，必要时等比例缩小，
不裁剪。预览和分析使用同一份最终PNG。上传窗口的独立缩略图组件通过控制器接入，
其 API 调用、幂等收据、逐项失败队列和清空顺序仍由套图控制器管理。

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
backend/.venv/Scripts/python.exe scripts/verify_image_sets.py stop
```

`restart` 只重启此 run 已记录的 API 和三个套图进程。浏览器验证由父进程管理 Windows Job，
包括异常退出后的浏览器回收和暂停 worker 的恢复。测试证据位于该工作区
`.local/verification/m1-01/image-set-phase1/evidence/`；不删除失败证据或重建数据以绕过额度。
`ui` 覆盖上传和七段分析，`ui-planning` 覆盖直接策划、候选不覆盖当前稿、先保存后选用、返回旧版、
语言/位置恢复、取消、保存及选用断连核验、跨窗口方案冲突和明暗主题。模拟策划通过不证明真实模型输出质量或翻译准确性。

详细接口和并发约束见 [后端规范](../../.trellis/spec/backend/image-set-analysis.md)；
页面状态与断连恢复见 [前端规范](../../.trellis/spec/frontend/image-set-analysis.md)。
