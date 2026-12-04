# 分支治理与单人晋级

适用于 `illusion-Thea/ProductFlow`。每个新任务从 `main` 创建任务分支（`feat/`、`fix/`、`chore/`、`docs/`、`wip/`），依次通过 PR 进入 `develop`（测试）→ `release`（预发）→ `main`（正式主线及发布版本）。旧 `test`、`production` 分支退役，不接受新 PR；迁移核验后删除旧引用，恢复资料保留本机。工作区只隔离源码，不自动隔离数据库、端口、队列和存储。机器路径、令牌、运行日志、恢复资料不提交。

## 开始开发

先确认当前目录、分支及状态；根工作区的 main 保存正式主线，不直接开发。每个新任务从核验后的远程最新 main 完整 SHA 创建自己的分支和工作区，读取新工作区的 AGENTS 和 Trellis 规范。任务 PR 的目标仍为 develop；不强制将 develop 的其他待测功能合入任务分支。

迁移前已发布的治理任务保留原来基于 develop 的历史，在同一任务分支追加提交并进入 develop。首次完整启用需要治理源码按 develop → release → main 晋级；在 main 尚未包含治理源码时，从旧 main 分出的任务不能取得三份治理树一致的晋级报告。不能通过跳过树校验或重写已发布任务来绕过初始化。

需要 Git 和稳定的 Python 3.12+，不需要后端虚拟环境。以下命令在已审查的治理源码工作区执行；Windows 可将 `python` 替换为实际解释器路径。

```sh
python scripts/governance.py install
python scripts/governance.py doctor
python scripts/governance.py start-task feat/example ../ProductFlow-example
```

首次克隆尚未包含治理工具的旧稳定分支时，先检出已审查的治理提交，再安装；不要将“克隆成功”当成 hooks 已安装。安装仅修改该仓库的 local config，所有关联 worktree 共用安装。安装源复制到 Git common dir 的 `productflow-governance/installs/`；生成的 wrapper 可含本机解释器绝对路径，版本库源码没有这些路径。旧安装及此前 hooksPath/push.default 保留在 manifest，便于审计及人工回退。安装后每次受支持变更入口都运行 doctor。

更换目录、重建解释器、缺失 hook 或修改治理源码后重新运行 install/doctor。解释器缺失时已有 hook 通常失败；hook 目录缺失时直接 Git 会静默跳过。doctor 将两种情况都报告为故障。不要使用全局 safe.directory=*、全局 hooksPath 或业务服务环境来修复安装。

治理入口和 `scripts/git_governance/*.py` 通过 `.gitattributes` 固定为 LF。安装清单比较原始文件字节；Windows 的 `core.autocrlf=true` 不应把这些文件检出成 CRLF，否则工作区安装与从 Git blob 提取的运行控制器会产生不同哈希。旧工作区须先核对代码内容及未提交修改，再仅规范这些文件的换行，并从已审查、与当前控制器一致的源码重新 install/doctor；保留旧安装。不可只改清单里的预期哈希或跳过完整性检查。真实源码变更仍需要重新审查，换行规范化不能消除版本差异。

从较旧 main 开始维护时，保留当前已部署的治理检查范围，包括运行环境控制程序和对应测试；不要用旧清单覆盖现行规则。LF 回归使用真实 Git 检出及 Git blob 安装，覆盖 Windows 自动换行和真实内容漂移拒绝。

安装器同时设置本仓库 `maintenance.pack-refs.enabled=false` 和 `gc.packRefs=false`，并记录旧值。pack-refs 清除松散引用时可能被保护 hook 识别为删除；不能据此放行一般删除。对象 GC 仍可使用；显式 pack-refs/prune 不属于受支持维护入口。此限制避免提交/推送后的自动引用整理产生误报，不能用全局关闭 hooks 处理。[Git 配置说明](https://git-scm.com/docs/git-config)记录了这些维护开关。

## 受支持的本地操作

```sh
python scripts/governance.py reset <commit-or-ref>
python scripts/governance.py merge <commit-or-ref>
python scripts/governance.py rename fix/new-name --source feat/old-name
python scripts/governance.py delete feat/merged-task
python scripts/governance.py rebase --interactive main
python scripts/governance.py rebase-continue
python scripts/governance.py rebase-skip
python scripts/governance.py rebase-abort
```

- reset/merge/rebase 仅修改任务分支。reset 是 hard reset；merge 只允许快进。它们要求干净索引/工作树、没有未跟踪草稿或隐藏索引标记。reset/merge 拒绝与目标树冲突的 ignored 路径；rebase 在工作区存在任何 ignored 文件、目录或链接时提前拒绝，包括空目录、悬空链接和 Windows junction。装有 node_modules、虚拟环境或缓存的工作区应先保全这些内容，再使用无 ignored 对象的独立工作区；不要为通过检查而删除草稿。
- rename 检查源和目标均为任务分支且目标不存在，不提供强制覆盖。delete 使用 `git branch -d`，不能删当前分支。已有完成任务快照按清单保留，不为整理名称而删除。
- 校验通过后，操作前保存工作区实际内容（含 ignored 文件字节、空目录）、索引、HEAD、refs、reflogs、rebase 元数据和 refs.bundle。索引还单独保存全部 stages 的实际 blob，并校验 Git 对象 ID；split-index 的依赖文件一并保存，确保暂存内容与当前工作文件不同也能独立恢复。每个文件记录 SHA-256；before.json 落盘后回读验证，bundle verify 通过并复查状态未变化后才调用 Git。操作后保存 after.json、返回码及 completed/paused/failed 状态。位置为 Git common dir 的 `productflow-governance/recovery/<id>/`，不提交、不能直接公开。备份范围在 JSON 中明确列出：根 .git 不遍历，链接记录目标、不读取目标内容；嵌套 Git 元数据、未知 reparse point、不能独立恢复的索引类型和不可读对象直接拒绝，绝不静默跳过。rebase 同样拒绝非 ignored 的 junction，避免写到未备份的链接目标。完整备份可能较大；存储不足或无法取证时不执行变更。
- 失败后先比较 before/after，保留当前草稿；不自动 reset 或回放旧索引。可用 `git bundle verify` 检查 bundle，并在独立恢复克隆中导入它。before.json 的文件/index 为 Base64 字节，symlink 单独记录。需要恢复时先创建独立副本，逐文件提取和核对 SHA-256；禁止直接覆盖后来新增的工作。原始记录含当时 refs/reflog，可用来找回删掉的任务提交。
- 操作锁只串行化治理入口。操作期间关闭其他会写同一仓库的 Git 客户端。直接 Git、IDE 内置 Git、alias、并发外部写入不在“提前拒绝且不变更”的保证内。

Git hook 是第二层误操作保护。reference-transaction 拒绝 ref 并不回滚此前工作树/索引/reflog 的变更；直接 `git reset --hard`、快进、强制改名失败仍可能造成副作用。不要根据退出码推断草稿完好。拥有本机/仓库管理权限的人也能绕过本地 hooks；远端规则和逐次晋级审批承担协作边界。[Git hook 文档](https://git-scm.com/docs/githooks)描述的是各 hook 阶段，不保证整个 Git 命令事务性。

## 交互 rebase

未发布任务分支的真实 interactive `edit` 暂停允许 `git commit --amend`；继续、跳过和终止使用上面的 rebase-continue/skip/abort。edit 暂停不是完成。治理入口记录当前 worktree 的原分支、orig-head、onto；每个后续步骤核对真实 rebase-merge 状态，重新检查 ignored、未跟踪草稿和隐藏索引标记，再保存完整恢复证据。continue 允许已暂存的冲突解决；abort/skip 在 Git 丢弃当前跟踪文件编辑前保存其字节。Git commit 的 edit 例外另校验 done、stopped-sha、REBASE_HEAD；单独伪造 head-name、普通 detached HEAD 或长期分支来源不会获得例外。

入口在操作锁内固定 HEAD、目标 SHA 和已知远端引用，检查 `target..HEAD` 的完整影响范围与 `refs/remotes/*` 可达历史的交集。范围内任意提交已由远端引用记录，就提前拒绝并要求另外明确批准历史重写，包括“已发布 A 后新增未推送 B、无 upstream”的情形。已属于目标祖先的共享 develop 基线不计入改写范围；upstream 配置、本地 tag 和本地快照分支本身不等于发布证据。浅克隆无法确定完整范围，提前拒绝。

检查使用已知远端历史，不自动 fetch/prune，也不声称引用缺失就证明从未发布。continue/skip 还会重新核验原影响范围与当前回放历史；abort 恢复原历史，不要求重写已发布提交。受支持命令固定 merge backend、no-fork-point、no-update-refs、no-rebase-merges、no-autostash，避免本机配置扩展改写范围或顺带移动其他分支。手工插入范围外提交、任意 exec、编辑器写入草稿、原始 git rebase --continue/skip/abort 属于原始 Git 操作边界，不能获得治理入口的重新检查与备份保证。历史 M1 快照不重写。

## 自动检查与可信来源

`.github/workflows/governance-ci.yml` 对 PR 的 opened/synchronize/reopened/edited/ready_for_review 运行，没有业务路径过滤。稳定检查名：`Source policy`、`Governance (ubuntu-latest)`、`Governance (windows-latest)`、`Backend`、`Frontend`。Actions 依赖固定完整 SHA，仅 contents:read，checkout 不保留凭据，不访问项目 secrets。来源错误时业务检查跳过，晋级核验把跳过视为失败。

Backend 包含 Ruff、治理 Python Ruff、pytest；Frontend 包含冻结 lockfile 安装、lint、test:run、TypeScript/Vite build。Backend 使用仅 CI 的测试配置、runner 临时目录和 mock/SQLite，Redis 指向不提供服务的本机端口；Linux 会跳过专属 Windows 进程测试。这些 CI 不证明 PostgreSQL/Redis 隔离集成、真实模型质量或浏览器业务验收。相关业务修改仍需对应独立验收。

GitHub 的 [pull_request 事件](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#pull_request)测试 PR 合并视图。PR 可以修改自己的工作流，因此不能仅凭绿色同名检查认定策略未变。晋级报告要求手工审查的完整治理 SHA，同时比较可信锚点、PR head、事件标记绑定的实际 CI merge 三份治理树（路径、类型、文件模式及内容 SHA）。三者的提交 SHA 可以不同，治理内容必须一致；目标带入新治理文件时也要拒绝。缺失、截断、无法读取或无完整 SHA 的树不能出具合格报告。

变更治理文件时先审查新锚点。报告仍绑定当前 PR/head/base/merge、实际 PR workflow run、suite、check、GitHub Actions app 和全部 job 成功，并在末尾重新读取 PR 排除变化。三份树内容一致不能替代事件/检查来源验证，也不要求整个业务代码树或 base 的治理内容与锚点相同。

```sh
python scripts/governance.py promotion-report <PR-number> --trusted-commit <reviewed-full-SHA> --git-credential --output <private-evidence.json>
```

也可使用环境变量 GITHUB_TOKEN；不要在参数中传令牌。该命令只读，不修改规则、不合并。若源、目标、检查或治理锚点变化，需要重新核验并重新获得批准。

## 单人规则与每次晋级

1. 保存 PR、完整 source/base SHA、检查运行链接、观察到的 Actions integration_id、规则 before/after 和报告。
2. 向用户请求针对“具体 PR + source SHA + target branch/base SHA”的晋级批准。一般开发授权、之前的批准、CI 通过都不能替代本次批准。
3. 批准后立即重新核验相同绑定。只为该目标临时解除 update 冻结，保留 PR、已证实的必需检查、禁止删除/强推；采用单人审批参数（approvals=0，require_last_push_approval=false）。GitHub 不提供“仅解冻一个 PR”的原子开关，窗口内应禁止其他管理操作。
4. 按精确 head SHA 合并该 PR，然后立即恢复 update 冻结，检查目标 SHA 和规则；若失败同样恢复。不要启用 auto-merge。其他长期分支始终冻结。

`config/branch-governance/rulesets.json` 是待审查规则模板，保持 update 冻结，不直接提交给 API。只有实际 PR 检查成功并证实来源后，才可把观察到的 integration_id 填入必需检查；配置/解冻须按具体执行记录批准。[GitHub 规则说明](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets#require-status-checks-to-pass-before-merging)解释了检查与指定 app 的约束。

用户已确认 strict_required_status_checks_policy=false：不要求任务 head 包含最新目标分支，但五项必需检查、冻结和逐次确认仍保留。晋级报告核验当前 source/base/merge SHA；目标或源变化后旧 CI 不能复用，须触发针对新合并结果的检查并重新出具报告。GitHub 的绿色检查本身不替代报告；本工具不自动部署服务。

## 验证维护

```sh
python -m unittest discover -s tests/governance -v
```

测试使用独立临时仓库、真实非空文件和 Git 命令，涵盖拒绝后的文件/index/HEAD/refs/reflogs、一致性证据、成功/失败操作、原始 Git 的已知限制、rebase edit、关联工作区、新克隆、缺 hook/解释器和目录迁移。来源及晋级证据另有失败/缺失/伪造来源测试。真实 PR 合法/非法来源探测记录在 Trellis 任务证据中；未合并前不宣称规则已启用。
