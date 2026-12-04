# 本机环境隔离与运行管理

适用于 Windows 本机的公共 `develop` 和新任务 mock 环境。采用同一 Windows 账号下的防误用隔离；拥有该账号权限的人仍能读取其他环境的配置。真实试用、生产预留、历史测试实例和 Compose/Nginx 部署不自动接管。

## 资源与配置

| 环境 | 代码 | 数据与权限 | 更新入口 |
| --- | --- | --- | --- |
| 公共 `dev` | 干净、固定 SHA 的 develop 快照 | 专用 mock PostgreSQL 实例中的独立数据库、应用账号和迁移账号；独立 Redis、存储和端口 | 逐次批准 PR 后受控合并联动 |
| 新任务 | 从核验后的 main 创建的任务工作区 | 空数据库；按测试需要生成模拟数据；各自的账号、Redis、存储和端口 | 已授权任务可以自行创建、启动和迁移 |
| 历史/试用/预留环境 | 保持原登记状态 | 不从名称推断归属，不自动复制或删除 | 单独列清单，由用户决定 |

共享状态目录必须在可删除的任务工作区之外。目录中保存 `tools.json`、私有凭据、`environments/<id>/environment.json`、运行记录、日志、备份及证据。数据库名和账号绑定随机环境 token；应用账号仅有本库 DML 权限，迁移账号拥有本库 schema 权限，两者都不能连接其他任务数据库。

每个任务使用独立 Redis 进程和 ACL。应用只访问自己的队列命名空间，不能清库或关闭 Redis。公共 dev 的 API、worker、前端及适用的 image-set worker/publisher/scanner 使用同一代码 SHA。任务预览允许尚未提交的修改，日志同时标记 `dirty`；公共代码必须干净。

启动器只从指定环境登记构造变量，保留必要系统变量，重新构造 PATH。后端使用 `PF_RUNTIME_CONTRACT`、资源身份及显式数据库/队列/存储变量；关闭 Pydantic dotenv 补读。前端仅获得运行身份、端口、代理和缓存位置，禁止后端凭据与额外 `VITE_*` 变量；Vite 不读取工作区 dotenv。参数缺失、资源身份错误或配置冲突均失败，不选择其他环境。

任务和公共开发环境仅允许 mock。已有启用的真实供应商配置会阻止启动，不会被启动器悄悄修改。登录密钥和设置解锁令牌允许使用相同值，但登录与设置解锁仍是两个独立操作；session、数据库和 Redis 凭据继续独立生成。不在命令参数或日志中传递凭据。

状态目录可保存私有 `access-defaults.json`，只含 `admin_access`、`settings_access` 两个字符串字段，每项至少 8 个字符且没有首尾空白。新建环境和首次接管 dev 时自动使用这两个默认值；缺少文件时仍随机生成，文件内容非法时拒绝创建。实际值不提交 Git。已有环境需要在兼容代码下空闲停止后更新自己的 `secrets.json` 并重启；修改默认文件不会改变正在运行的会话、基础设施凭据或已有环境。独立 Compose 部署通过私有 `.env` 中的 `ADMIN_ACCESS_KEY`、`SETTINGS_ACCESS_TOKEN` 配置；本轮不新增该部署路径的凭据配置。

## 当前开发访问基线

用户于 2026-12-04 确认：本轮现有开发环境沿用同一开发访问凭据，登录和设置解锁使用相同值。实际值保存在私有登记中。现有登录门禁、设置解锁入口、会话状态及访问判断保持原行为；画廊发布不自动解锁设置、不调整权限，也不隐式轮换已有环境的凭据。数据库、Redis 和 session 仍按现有资源登记管理。

开发基线的确认与运行环境的实际切换分别记录。核对 `access-defaults.json` 只能证明新环境默认值；核对既有环境还需要读取其私有登记。发现差异时记录环境、兼容性和待处理状态，不能据默认值声称全部环境已经统一。既有环境的切换单独安排，不作为画廊功能的一项隐式部署操作。

后续若引入预发或生产，再以独立任务建立相应凭据隔离和权限边界。本轮不新增预发或生产凭据配置；现有配置校验允许同值的行为不代表这些未来环境已经完成权限设计或验收。

### PR #23 的分项记录

| 项目 | 提交 | 范围与验证记录 |
| --- | --- | --- |
| 画廊 SKU 功能 | `5b91a64` | SKU 绑定、分组、搜索和版本冲突处理；保留现有图片、收藏、预览和下载行为 |
| 开发访问凭据兼容 | `5536aa1` | 允许登录与设置解锁配置同值，增加私有默认值读取；保留登录和显式设置解锁的既有操作与状态校验 |
| 迁移链修复 | `917181f` | 保留导出 `0044`，SKU 改为 `0045` 并依赖 `0044`；迁移及历史数据保留单独验证 |

分项记录保留上述独立提交的历史。凭据兼容的验收依据为 `backend/tests/test_auth_settings_runtime_config.py` 中的同值配置与显式设置解锁测试，以及 `tests/runtime_env/test_contracts.py` 中的默认值读取和资源登记测试；画廊页面与迁移的验收分别记录在 [PR #23](https://github.com/illusion-Thea/ProductFlow/pull/23)。

## 初始化与日常命令

用已安装后端依赖的 Python 运行首次初始化。私有工具 JSON 包含本机绝对路径：`python`（稳定 Python 3.12+）、`uv`、`node`、`pnpm`（JS 入口）、`redis`、`pg_bin`，以及空闲的 `postgres_port`。可指定 `git`；未指定时只在初始化时解析。所有路径在本机填写，不提交凭据或机器配置。

```powershell
python scripts/environment.py --state-root C:/ProductFlowRuntime init --tools C:/Private/productflow-tools.json
python scripts/environment.py --state-root C:/ProductFlowRuntime install-controller --code-root C:/Code/ProductFlow-task
```

控制程序必须来自干净且已提交的源码。安装会在状态目录保留该提交的控制代码和冻结依赖，后续后台进程从此启动，避免清理任务工作区时删除控制程序。更新控制代码后重新安装；已有服务继续使用原控制版本，正常停止后再启动即可采用新版本。

根工作区的 main 保存正式版本，公共 dev 使用登记的 develop 快照，任务在各自分支开发；它们可以处于不同提交。判断实际运行版本应查看 `status` 的 `source_sha` 和 `code_root`，不要从终端当前目录或本地分支名称推断。启动不执行 git pull，也不代替合并后的更新流程。已有实例存活时，重复启动仍检查登记源码 SHA、任务分支和公共源码干净状态；发现漂移时报错并保留现有进程。

之后读取本机工具配置并调用安装入口：

```powershell
$runtime = 'C:/ProductFlowRuntime'
$tools = Get-Content -LiteralPath "$runtime/tools.json" -Raw | ConvertFrom-Json
& $tools.controller_python $tools.controller_entry --state-root $runtime create example --code-root C:/Code/ProductFlow-example
& $tools.controller_python $tools.controller_entry --state-root $runtime prepare example
& $tools.controller_python $tools.controller_entry --state-root $runtime migrate example
& $tools.controller_python $tools.controller_entry --state-root $runtime start example
& $tools.controller_python $tools.controller_entry --state-root $runtime status example
& $tools.controller_python $tools.controller_entry --state-root $runtime stop example
```

`Run-ProductFlow.ps1 -StateRoot <目录> -Action start -Environment <ID>` 是同一入口的 PowerShell 包装。`list` 可查看已登记状态，`dependencies` 只启动并核验专用 mock PostgreSQL。任务提交变化后，停止本任务服务，再执行 `rebind`、必要的 `prepare` / `migrate`、`start`。启动本身不执行迁移。

`start --foreground` 将各服务日志同时输出到当前终端；Ctrl+C 请求同样的空闲停止，仍有任务时保留服务。后台运行仍完整捕获各子进程 stdout/stderr；用 `status` 返回的日志目录读取或跟踪文件。旧 `with_dev_env.sh`、无环境参数的 `backend-run/backend-worker/web-dev`，以及本机 `backend-run-prod/backend-worker-prod/backend-migrate-prod/web-preview-prod` 均拒绝执行。`just` 不再自动加载 dotenv；新 recipes 为 `runtime-start/runtime-stop/runtime-status <state_root> <environment>`、`backend-migrate <state_root> <environment>`。

本版本的后端缺少受管或验证契约时，在读取 dotenv 前拒绝 development/verification 启动。离线单测显式使用 `APP_ENV=test`；独立 Compose 部署显式传入 `APP_ENV=production`，不由本机快捷命令代替。Vite 开发和 preview 服务均要求登记契约，正常静态构建不受影响。旧 Git 检出仍包含当时的代码，不能据此承诺同一 Windows 账号无法手工运行历史版本；本机入口必须指向已安装控制器，历史配置仅供恢复，禁止作为开发配置自动加载。

## 首次迁入公共开发数据

首次启用需要本 PR 的运行契约先进入 develop；不能把未批准的任务源码部署为公共 develop。可通过 `merge-approved dev --approval <文件> --bootstrap` 完成首次受控合并并保留收据，此时尚未接管旧服务。后续执行一次 `adopt-develop`：

1. 记录旧开发库的 cluster ID、完整代码 SHA、schema revision、数据库连接、存储目录和服务 PID/创建时间/监听端口。私有源 JSON 的数据库必须是明确识别的 `127.0.0.1/.../productflow_dev`。禁止用预留库或试用库替代。
2. 等已接受工作结束，明确停止旧开发 API 和 worker；再次确认无连接、无进行中工作、所记录进程退出、端口空闲。不会自动杀死未登记的历史进程。
3. 使用已合入 develop 的干净源码，调用下述命令。入口要求该版本的受控合并收据；它将备份旧库、验证备份、恢复到新空库，比较所有 public 表行数，复制并校验存储文件 SHA-256，再启动新服务。原库和原存储保留。启动检查通过后记录 deployment，并按同样条件清理已合并任务。

```powershell
& $tools.controller_python $tools.controller_entry --state-root $runtime adopt-develop `
  --source C:/Private/legacy-dev.json --code-root C:/Code/develop-approved-snapshot `
  --source-stopped-evidence C:/Private/legacy-dev-stopped.json
```

源 JSON 字段：`kind: "develop"`、`source_sha`、`cluster_id`、`revision`、`database: {host, port, name, user, password}`、`storage_root`、`ports: {api, web}`；可用 `credentials: {admin_access, settings_access, session}` 保留开发凭据。`settings` 保留显式应用配置，允许 `POSTER_FONT_PATH`、`LOG_LEVEL`、`GENERATION_MAX_CONCURRENT_TASKS`、`IMAGE_SESSION_PROMPT_MAX_LENGTH`、`DELETION_ENABLED`；新任务也在自己的 `environment.json` 中登记这些配置，Windows 字体路径需指向本机可用字体。停止证据字段：相同的 `source_sha/cluster_id`、`processes: [{pid, birth}]`（Windows FILETIME 创建时间）、`ports: [数字]`。实现会重新检查实际进程、连接和数据，不只相信文件中的描述。

如果新旧 schema 不同，另传 `--migration-evidence`；其规则同下文。恢复只允许空库，失败保留目标与证据供排查，不用备份覆盖业务库。成功接管后，将本机未跟踪的旧 Start/Stop 脚本备份并转接到统一入口；历史 `.env.dev` 留作恢复资料，不再由新服务读取。

## 合并、更新与失败处理

继续遵守[分支治理](branch-governance.md)的逐次精确批准。先取得合格 `promotion-report`，用户批准具体 PR、source SHA、develop base SHA 和可信治理 SHA 后，才生成私有 approval 文件：`user_approved: true`、原报告的 `binding` / `binding_sha256`、`ruleset_id`，需要时带 `migration_evidence` 路径。现有远端将冻结和 PR 检查分开，因此还需要 `freeze_ruleset_id`；入口只从共享冻结规则的 include 列表临时移除 develop，保留 main/release 和 active 规则。GitHub 拒绝同一个模式同时出现在 include 和 exclude 中，因此不能靠追加 exclude 解冻。结束时先恢复冻结、再恢复 PR 规则，逐一验证。

```powershell
& $tools.controller_python $tools.controller_entry --state-root $runtime merge-approved dev --approval C:/Private/approved-pr.json
```

入口重新核验 PR 与 CI，临时解除 develop 更新冻结，按 head SHA 合并，再恢复并核验规则。实际合并的父提交和代码树必须与已批准、已测试结果一致。恢复规则失败会停止部署并报告；不会自动重试合并。运行控制代码也属于治理可信树的比较范围。

合并后自动更新公共 dev：保持旧服务接单，最多等 600 秒空闲；仍忙就保留旧版本并报告。尚未执行的更新合并为最新批准结果；开始备份/迁移后固定目标，后续更新排队。准备新依赖时不修改旧解释器。停止 API 接单后再查任务；若请求恰好在停止时进入，恢复 API，保留 worker。`unknown` 和待人工本地恢复等未明确结束状态保守计为忙，超时交由用户处理。

有 schema 变化时，迁移证据必须绑定 `from_sha/to_sha/from_revision/to_revision`，并包含 `isolated_test_passed: true`、`compatible: true`、`deletes_business_data: false`、`reviewed: true`、`test_report` 与 `test_report_sha256`。先验证证据，再备份，再迁移。删除业务数据、兼容性不明或缺少验证时停止，请用户决定。不得仅根据迁移文件名自动认定安全。

更新成功以 API、前端和所需 worker 启动检查为准，记录 deployment 后再尝试清理已合并任务。失败只在 schema 未变或已验证旧代码兼容当前 schema 时恢复旧代码；不自动恢复数据库。服务停止超时不会强杀 worker。

在 GitHub 网页等其他入口合并后，显式执行 `sync-merged dev --approval <原精确批准记录>`。它重新核验实际合并与原 CI 证据后更新；没有轮询或 webhook。忙碌推迟的已验证更新可用 `update dev --receipt <收据> [--migration-evidence <文件>]` 重试，不需要重复批准同一次合并。

## 清理与日志

已授权任务可登记自己生成的验收资料及可重建产物：

```powershell
& $tools.controller_python $tools.controller_entry --state-root $runtime register-artifacts example `
  --evidence .trellis/tasks/12-02-example --evidence .trellis/workspace `
  --rebuildable web/node_modules --rebuildable web/dist --rebuildable backend/.venv
```

路径必须在本任务内，不能覆盖已跟踪源码、Git 元数据或彼此重叠。Python `__pycache__` 可逐目录登记，但其中出现非 `.pyc` 内容会阻止清理。未知 ignored/untracked 文件、空目录、链接、未结束 Git 操作、隐藏索引标记、新提交、其他环境/工作区/进程引用都会阻止自动删除。

任务 PR 完整合入且包含它的公共版本检查成功后，清理自己的进程、数据库及账号、Redis、临时存储和凭据，同时删除干净任务工作区以及本地、远程任务分支。验收资料先复制到工作区外并核验，保存 Git bundle、索引和引用恢复资料；远程删除使用精确 SHA lease，本地删除使用 `branch -d`。失败后的部分清理状态保留为 `deleting` 及恢复记录，暂停自动重试，由用户决定下一步。放弃/关闭但未合并任务、历史快照及长期分支不会自动删除。

服务日志位于 `runs/<environment>/<run>/streams/<service>.log`，每个文件 10 MiB、最多 5 个历史文件、最长 14 天，任一限制先到就淘汰；大小上限不保证保留完整 14 天。启动和运行中的维护会轮转、淘汰日志，全部服务停机时在下次运行维护。日志包含环境、服务、运行实例、代码 SHA、进程和现有请求/任务 ID；密钥、URL 查询、请求正文、完整提示词、图片内容和异常输入值被排除或脱敏。任务清理不清除独立日志目录，备份及验收报告也不按普通日志清理。

## 验证

```sh
python -m unittest discover -s tests/runtime_env -v
node --test web/verification.config.test.mjs
python tests/runtime_env/native_probe.py --code-root <task-source> --state-root <unused-test-directory> --tools <private-tools-json>
```

前两项加入现有 CI；后者显式创建全新的本机测试集群和源码夹具，验证双栈真实 PostgreSQL/Redis/mock 执行、串库/DDL/ACL 拒绝、忙碌停止、备份恢复及文件哈希。只销毁该次生成的模拟数据库，停止其进程，保留验收报告。它不会导入或接管已有用户数据。SQLite 和纯单元测试不替代这项验证。
