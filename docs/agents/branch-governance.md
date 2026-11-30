# 分支治理与单人晋级

适用于 `illusion-Thea/ProductFlow`。长期分支顺序：任务分支（`feat/`、`fix/`、`chore/`、`docs/`、`wip/`）→ `develop` → `test` → `main` → `production`。工作区只隔离源码，不自动隔离数据库、端口、队列和存储。机器路径、令牌、运行日志、恢复资料不提交。

## 开始开发

先确认当前目录、分支及状态；根工作区的 main 用于稳定对照。每个新任务从远程最新 develop 创建自己的分支和工作区，读取新工作区的 AGENTS 和 Trellis 规范。

需要 Git 和稳定的 Python 3.12+，不需要后端虚拟环境。以下命令在已审查的治理源码工作区执行；Windows 可将 `python` 替换为实际解释器路径。

```sh
python scripts/governance.py install
python scripts/governance.py doctor
python scripts/governance.py start-task feat/example ../ProductFlow-example
```

首次克隆尚未包含治理工具的旧稳定分支时，先检出已审查的治理提交，再安装；不要将“克隆成功”当成 hooks 已安装。安装仅修改该仓库的 local config，所有关联 worktree 共用安装。安装源复制到 Git common dir 的 `productflow-governance/installs/`；生成的 wrapper 可含本机解释器绝对路径，版本库源码没有这些路径。旧安装及此前 hooksPath/push.default 保留在 manifest，便于审计及人工回退。安装后每次受支持变更入口都运行 doctor。

更换目录、重建解释器、缺失 hook 或修改治理源码后重新运行 install/doctor。解释器缺失时已有 hook 通常失败；hook 目录缺失时直接 Git 会静默跳过。doctor 将两种情况都报告为故障。不要使用全局 safe.directory=*、全局 hooksPath 或业务服务环境来修复安装。

安装器同时设置本仓库 `maintenance.pack-refs.enabled=false` 和 `gc.packRefs=false`，并记录旧值。pack-refs 清除松散引用时可能被保护 hook 识别为删除；不能据此放行一般删除。对象 GC 仍可使用；显式 pack-refs/prune 不属于受支持维护入口。此限制避免提交/推送后的自动引用整理产生误报，不能用全局关闭 hooks 处理。[Git 配置说明](https://git-scm.com/docs/git-config)记录了这些维护开关。

## 受支持的本地操作

```sh
python scripts/governance.py reset <commit-or-ref>
python scripts/governance.py merge <commit-or-ref>
python scripts/governance.py rename fix/new-name --source feat/old-name
python scripts/governance.py delete feat/merged-task
python scripts/governance.py rebase --interactive develop
```

- reset/merge/rebase 仅修改任务分支。reset 是 hard reset；merge 只允许快进。它们要求干净索引/工作树、没有未跟踪草稿或隐藏索引标记，并拒绝会覆盖的 ignored 路径。
- rename 检查源和目标均为任务分支且目标不存在，不提供强制覆盖。delete 使用 `git branch -d`，不能删当前分支。已有完成任务快照按清单保留，不为整理名称而删除。
- 校验通过后，操作前保存真实文件字节、索引、HEAD、refs、reflogs 和 refs.bundle；操作后保存 after.json 与返回码。位置为 Git common dir 的 `productflow-governance/recovery/<id>/`，不提交、不能直接公开。存储不足或无法取证时不执行变更。
- 失败后先比较 before/after，保留当前草稿；不自动 reset 或回放旧索引。可用 `git bundle verify` 检查 bundle，并在独立恢复克隆中导入它。before.json 的文件/index 为 Base64 字节，symlink 单独记录。需要恢复时先创建独立副本，逐文件提取和核对 SHA-256；禁止直接覆盖后来新增的工作。原始记录含当时 refs/reflog，可用来找回删掉的任务提交。
- 操作锁只串行化治理入口。操作期间关闭其他会写同一仓库的 Git 客户端。直接 Git、IDE 内置 Git、alias、并发外部写入不在“提前拒绝且不变更”的保证内。

Git hook 是第二层误操作保护。reference-transaction 拒绝 ref 并不回滚此前工作树/索引/reflog 的变更；直接 `git reset --hard`、快进、强制改名失败仍可能造成副作用。不要根据退出码推断草稿完好。拥有本机/仓库管理权限的人也能绕过本地 hooks；远端规则和逐次晋级审批承担协作边界。[Git hook 文档](https://git-scm.com/docs/githooks)描述的是各 hook 阶段，不保证整个 Git 命令事务性。

## 交互 rebase

未发布任务分支的真实 interactive `edit` 暂停允许 `git commit --amend` 和 `git rebase --continue`。校验使用当前 worktree 的 rebase-merge、原分支、orig-head、onto、done、stopped-sha、REBASE_HEAD；单独伪造 head-name、普通 detached HEAD 或长期分支来源不会获得例外。已发布/有远程追踪的分支重写历史需要另外明确批准，受支持入口默认拒绝。历史 M1 快照不重写。

## 自动检查与可信来源

`.github/workflows/governance-ci.yml` 对 PR 的 opened/synchronize/reopened/edited/ready_for_review 运行，没有业务路径过滤。稳定检查名：`Source policy`、`Governance (ubuntu-latest)`、`Governance (windows-latest)`、`Backend`、`Frontend`。Actions 依赖固定完整 SHA，仅 contents:read，checkout 不保留凭据，不访问项目 secrets。来源错误时业务检查跳过，晋级核验把跳过视为失败。

Backend 包含 Ruff、治理 Python Ruff、pytest；Frontend 包含冻结 lockfile 安装、lint、test:run、TypeScript/Vite build。Backend 使用仅 CI 的测试配置、runner 临时目录和 mock/SQLite，Redis 指向不提供服务的本机端口；Linux 会跳过专属 Windows 进程测试。这些 CI 不证明 PostgreSQL/Redis 隔离集成、真实模型质量或浏览器业务验收。相关业务修改仍需对应独立验收。

GitHub 的 [pull_request 事件](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#pull_request)测试 PR 合并视图。PR 可以修改自己的工作流，因此不能仅凭绿色同名检查认定策略未变。晋级报告要求手工审查的完整治理 SHA，核对工作流/策略/测试源树；变更这些文件时先审查新锚点。报告同时绑定当前 PR/head/base、实际 PR workflow run、suite、check、GitHub Actions app 和全部 job 成功；缺失、失败、跳过、来源不符或旧目标结果都拒绝。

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

## 验证维护

```sh
python -m unittest discover -s tests/governance -v
```

测试使用独立临时仓库、真实非空文件和 Git 命令，涵盖拒绝后的文件/index/HEAD/refs/reflogs、一致性证据、成功/失败操作、原始 Git 的已知限制、rebase edit、关联工作区、新克隆、缺 hook/解释器和目录迁移。来源及晋级证据另有失败/缺失/伪造来源测试。真实 PR 合法/非法来源探测记录在 Trellis 任务证据中；未合并前不宣称规则已启用。
