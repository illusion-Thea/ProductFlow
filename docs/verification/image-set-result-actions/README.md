# 套图单张重做与版本反馈验收

本阶段实现成功图画面重做、逐版本反馈、每轮每位置唯一当前成品，以及取消轮成功图的单张新修订轮。
修订使用选中版本的无字底图与历史商品原图，继承该版文字/字号/位置/尺寸；用户明确提交才新增图片请求。
新结果保持待定，已选当前成品不被替换。来源上传修复 `4fe4dff` 已三方适配，保留本分支策划、生图和本地排版。

## 工程检查

2026-12-02，在独立PG27432、Redis28379、API29392、Web29393与任务存储下完成以下检查，真实请求额度为0。

| 检查 | 结果 |
| --- | --- |
| 后端 Ruff 与完整 pytest | 562项通过；28条既有弃用警告 |
| 前端 lint、test:run、TypeScript/Vite build | 231项通过；构建保留体积提示 |
| 套图 PostgreSQL/Redis与迁移 | 16个不同测试通过；含并发受理、重复投递、反馈/选择竞争、审计/来源约束与保留旧记录升级0041 |
| 原型合成约束、来源谱系和执行 | 18项真实PostgreSQL回归通过 |
| 上传/分析桌面浏览器 | 12组通过，含24MP、超过25MiB、逐项失败、未知清空和切换套图 |
| 策划桌面浏览器 | 11组通过 |
| 生成/版本操作桌面浏览器 | 18组通过 |

共41组浏览器检查，最终结果的`errors=[]`，源码固定且无热更新。中途一次因构建触发Vite重载的运行未计入通过，
失败证据仍保留。最后分别重跑上传、策划和生成/版本操作场景。

关键断言包括：旧轮重新活动后的轻量轮询、另一窗口反馈及时更新、反馈与当前选择相互独立、撤采用原子清空选择、
历史版本跨轮跳转、修订草稿刷新恢复、CAS冲突保留编辑、确认响应丢失后核验原提交、同位置互斥、
取消轮创建单张新轮、有效迟到成品可作新轮来源、底图占输入容量且主图必选、其余原图由用户明确选择。
原型合成数据库约束和未知结果保护继续生效；本地排版恢复不新增模型请求。

可复跑命令（项目专用venv与已准备的隔离harness）：

```text
uv run --no-sync --directory backend ruff check .
backend/.venv/Scripts/python.exe scripts/verify_m101.py run --run-id image-set-phase1 --mode unit -- python -m pytest -q backend/tests
pnpm --dir web lint
pnpm --dir web test:run
pnpm --dir web build
backend/.venv/Scripts/python.exe scripts/verify_image_sets.py test --tests backend/integration_tests/test_image_set_postgres.py backend/integration_tests/test_image_set_planning_postgres.py backend/integration_tests/test_image_set_generation.py backend/integration_tests/test_image_set_results.py backend/integration_tests/test_image_set_migration.py backend/integration_tests/test_image_set_result_migration.py
backend/.venv/Scripts/python.exe scripts/verify_image_sets.py test --tests backend/integration_tests/test_composition_constraints.py backend/integration_tests/test_composition_lineage.py backend/integration_tests/test_composition_execution.py
backend/.venv/Scripts/python.exe scripts/verify_image_sets.py ui
backend/.venv/Scripts/python.exe scripts/verify_image_sets.py ui-planning
backend/.venv/Scripts/python.exe scripts/verify_image_sets.py ui-generation
```

迁移fixture需由现有harness注册独立`_image_sets`和`_result_actions`数据库；重跑保留既有记录，不删除重建。
本次证据位于工作区`.local/verification/m1-01/image-set-phase1/evidence/`：

- 全量后端：`command-1796210129-a00c68.log`。
- 上传：`image-set-ui-1796210231821/results.json`。
- 策划：`image-set-plan-ui-1796210260786/results.json`。
- 生成/版本：`image-set-generation-ui-1796209954392/results.json`。

## 一次真实单张重做

用户Q35明确批准1次image、0次text，2026-12-02 19:45完成，许可已消费。使用Q25无字底图1152×2048及同一800×800
蓝色内衣主商品原图；`api.apiyi.com / gpt-image-2.6-sunburst`，medium、n=1、1152×2048、180秒超时。
只要求白色背景改浅灰，自动继承“蓝色内衣 · 可见正面细节”、字号56和位置(80,160)。

- 唯一请求成功，新增1次image、0次text，无补发；副本账本共2次，包含保留的Q25原1次。
- 新底图和成品均为1152×2048，文案/字体/布局继承；新成品为待定。旧版2继续是原明确选定的当前成品。
- 新成品预览与下载字节一致，SHA-256为`10ec325717181638ca690ba26962b675234145e87bd2b280a6561c4e5be6e04f`。
- 新请求usage为2808输入、1212输出、4020总tokens；供应商请求ID和金额为空，费用继续记为未确认，没有补造。
- 原Q25全表旧列记录/文件hash及原型、Q9、Q14账本与额度比较不变；本次API/worker/publisher/scanner已停止。

已目视核对原图、旧底图、新底图和成品：背景改为浅灰，商品完整，正面轮廓、肩带、可见扣件与三个镂空区域仍可辨认；
中文完整且没有遮挡商品。模型重新绘制了织物纹理和局部缝线，不能以这一样本认定商品细节完全一致。
本次无蒙版，未验证严格限定区域外像素保持；未验证真实AI初始布局、四语言翻译、正式十槽R0或容量。
真实输入、响应、许可与保留校验位于工作区`.local/real-image-set/revision-q35-20261202/`，私有配置和真实图片不纳入仓库。

## 迁移、兼容与后续范围

0041新增画面修订草稿、反馈/选择状态及审计表；新增single_revision来源约束，并受控允许明确来源的跨底图/跨轮图层继承。
没有反馈记录的旧成品按待定/版本0读取，不补造历史人为操作。原型`m102_composition_guard`保持原定义。
升级保留全部旧账本/文件/版本；禁止丢弃业务证据的降级，旧程序回退须先停止不兼容消费者。

上传独立模块按固定来源Git blob保留；共享API、DTO、Hook和验证脚本逐段适配。
本阶段未推送、未晋级、未更新用户服务。商品关联、蒙版编辑、正式十槽R0、账号/团队隔离和生产容量仍未由本阶段验收。

## 桌面界面

以下截图使用合成测试素材，只表示交互检查。

![深色画面修订](revision-dark.png)

![反馈与当前选择记录](feedback-selection.png)

![保留主图并选择补充原图](reference-subset.png)
