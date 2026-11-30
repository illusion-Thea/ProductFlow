# 本地分支与工作区用途

2026-11-30 核实的治理整改基线。目录名是相对主克隆的本机约定，不是安装要求。当前 Git 状态应以 `git worktree list --porcelain` 和远程 refs 为准。

| 相对目录 | 分支 | 用途 | 核实提交 |
| --- | --- | --- | --- |
| `.` | main | 正式主线，新任务的创建基线；不直接开发 | `3e3870b466dba7a5559b004d664cd098f82e1a8d` |
| `.local/worktrees/m1-01` | develop | 测试集成工作区；历史目录名不表示仅含 M1-01 | `97a3d174b17d05107a2b2485435bb6d8b73c5553` |
| `.local/worktrees/m1-02` | feat/m1-02-local-composition | 已完成，已进入 develop 祖先链，历史快照 | `d4b05df51f83dfd3d49ef56b5a878d1d3a3ad7b3` |
| `.local/worktrees/m1-03` | feat/m1-03-mask-edit | 已完成，已进入 develop 祖先链，历史快照 | `7584b4b31527ee2b4adfc13cd00413e73d59c7f5` |
| `.local/worktrees/m1-02-repair` | fix/m1-02-integrate-develop | 已完成，PR #2 已合并，修复历史快照 | `eb3ed34613954d315c72e7ab47b2ba5d105be744` |
| `.local/worktrees/m1-03-repair` | fix/m1-03-integrate-composition | 已完成，PR #3 已合并，修复历史快照 | `df85cf933e28c2731f233607b2f6657654331c58` |
| `.local/worktrees/branch-governance` | chore/branch-governance | 本次独立治理整改任务 | 基于上述 develop |

迁移前 test、main、production 在该时点保持同一稳定提交，release 尚不存在。用户已决定保留 develop 的 M1 成果，从当前 main 创建 release 作为预发分支，验证迁移后删除本地和远端旧 test/production 引用；此表不是远端已迁移的证明。新任务从 main 另建工作区，不推进或改写四个完成快照。原 feature 分支名称只存在本地，不等于其提交未保存到远端；两者已在 develop 历史内。旧 Git 历史 bundle 与 M1 原稿备份保留本机，不能当作无用文件清理。

后续开发遵循[分支治理入口](branch-governance.md)。本清单记录历史用途；不要求复制这些目录名。
