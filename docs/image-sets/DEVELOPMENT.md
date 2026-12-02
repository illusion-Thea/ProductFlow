# 商品套图：保存与七段分析

当前分支实现首阶段：共享管理员强制登录、草稿和素材保存、异步七段分析回填、取消后修改及重新分析。
它是独立的灵活套图功能试用版；正式固定十位置批次、单规格与 R0 规则保持。策划、生图、合成、
成品版本操作和商品关联仍属于后续阶段。共享口令使用者可以查看和编辑全部套图。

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

## 配置与运行

新迁移为 `20261202_0037` 和 `20261202_0038`，在已确认的目标环境备份后升级。前者新增套图记录，后者保存
原始尺寸、处理后字节数和是否缩小的信息；旧素材的未知信息保持空值。它们保留旧记录和文件；不提供删除新业务证据的
降级操作。旧版本软件回退需要保留新增数据，并停止不兼容的套图消费进程。

API、worker、publisher、scanner 必须使用同一数据库、存储、Redis namespace 和执行环境配置。

| 配置 | 默认 / 含义 |
| --- | --- |
| `IMAGE_SET_EXECUTION_ENABLED` | `false`；显式启用分析执行 |
| `IMAGE_SET_REAL_REQUEST_LIMIT` | `0`；真实请求总额度，unknown/取消不退款或重置 |
| `IMAGE_SET_ANALYSIS_TIMEOUT_SECONDS` | `180`；单次供应商等待上限 |
| `EXECUTION_ENVIRONMENT_ID` | 独立环境标识，不能保留 disabled |
| `EXECUTION_RELEASE_ID` | 本轮软件执行版本 |
| `EXECUTION_QUEUE_NAME` | 套图队列使用其 `.image_sets` 后缀 |
| `EXECUTION_REDIS_NAMESPACE` | 与其他运行环境隔离 |
| `IMAGE_SET_MAX_ASSETS` | `6` |
| `IMAGE_SET_INFO_MAX_LENGTH` | `16000`，七段信息总长度 |

文本 provider 复用已有 text binding 的 `brief_model` 和 `text_responses` profile 能力，需要支持图片输入和
结构化 Responses 输出。profile 可用 `image_input_max_bytes`、`image_input_max_count`、
`image_request_max_bytes` 表达更低的网关限制。受理分析后，代码不会二次压缩或换图绕过供应商限制。

服务端保留原始文件，使用 Pillow 将工作PNG处理到≤10MiB；保留透明背景和EXIF方向，必要时等比例缩小，
不裁剪。预览和分析使用同一份最终PNG。上传窗口的独立缩略图组件通过控制器接入，
其 API 调用、幂等收据、逐项失败队列和清空顺序仍由套图控制器管理。

`IMAGE_SET_UPLOAD_MAX_BYTES` 已退役，已有环境变量和数据库设置不再生效，旧导出配置中的该键在导入时忽略。
套图仍校验格式、静态帧和 `UPLOAD_MAX_PIXELS`；其他模块继续使用各自上传限制。
Compose 的 Nginx 仅对 `/api/image-sets/{id}/assets` 取消请求体大小限制，其他路径保持 20m；
外部另有反向代理时也需允许此路径传入原文件。模型请求继续校验最终工作副本和供应商限制。

在已配置 Python 导入路径和环境的后端进程中分别运行：

```text
python -m productflow_backend.image_set_worker worker
python -m productflow_backend.image_set_worker publisher
python -m productflow_backend.image_set_worker scanner
```

mock binding 不调用外部模型，页面明确标为模拟分析。真实调用还要求 `PROTOTYPE_EXECUTION_ENABLED=false`、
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
backend/.venv/Scripts/python.exe scripts/verify_image_sets.py stop
```

`restart` 只重启此 run 已记录的 API 和三个套图进程。浏览器验证由父进程管理 Windows Job，
包括异常退出后的浏览器回收和暂停 worker 的恢复。测试证据位于该工作区
`.local/verification/m1-01/image-set-phase1/evidence/`；不删除失败证据或重建数据以绕过额度。

详细接口和并发约束见 [后端规范](../../.trellis/spec/backend/image-set-analysis.md)；
页面状态与断连恢复见 [前端规范](../../.trellis/spec/frontend/image-set-analysis.md)。
