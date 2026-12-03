# 商品分析与逐图策划验收修复

本次修复回应“商品分析完成后，预览生成方案仍为空”的主线验收反馈，基线为 `9f0f21d`。

## 证据与修复

用户的真实商品分析成功，七段商品信息已回填；后续策划受理快照包含相同信息和两个已选图片位置。
该策划被用户取消，远端最终返回 HTTP 400，没有生成新候选。旧响应仅保存状态码，无法确定该次拒绝的唯一原因。

代码中另已证实的缺陷是：叠字布局的五个默认字段未进入严格输出 schema 的 `required`。
模拟 HTTP 服务按严格结构校验后可复现 400；修复复用现有 OpenAI SDK schema 转换，并在受理时冻结，执行时原样发送。
依据为 [Structured Outputs 的 required 规则](https://developers.openai.com/api/docs/guides/structured-outputs?api-mode=responses)。
后续明确拒绝会保存有界、密钥脱敏的错误正文到内部响应证据，方便诊断；不改变未知结果或单次请求规则。

预览增加未完整策划提示，明确“AI 策划 → 查看并选择新方案 → 采用此方案”。
分析不会自动产生第二次模型调用；新候选仍由用户选择，旧稿保留。白底图允许空文案。

## 已执行验证

- 修复前严格 HTTP fixture 返回 400，目标回归失败；修复后分析/策划 29 项通过。
- Ruff、后端全量 563 项通过；前端 lint、231 项测试、类型检查和构建通过。
- 隔离环境全链迁移至 0041 成功，本次没有新迁移。
- 独立浏览器模拟验收通过：空方案提示；未选新候选保持原编辑状态；明确选用后两张图的用途和提示词显示；白底图空文案仍可确认。
- 浏览器出现既有 Ant Design `Spin.tip` 弃用提示，无本次交互异常。
- 验收服务已加载修复，重启前后请求账本不变。原始分析、被取消策划及失败响应均保留。

自动验证使用独立数据库、Redis、存储和端口，禁止真实模型请求。
本次修复没有主动追加真实模型调用；真实网关修复后的策划结果仍待用户手动验收。

本地证据位于 `.local/verification/m1-01/image-set-mainline-fixes/evidence/`，
包括 `commands.jsonl`、严格 schema 修复前失败日志和 `browser-planning.json`。
验收运行与只读数据核对分别记录在 `.local/manual-acceptance/evidence/planning-fix-runtime.json`
及 `user-planning-diagnosis.json`，均不包含在发布文件中。
