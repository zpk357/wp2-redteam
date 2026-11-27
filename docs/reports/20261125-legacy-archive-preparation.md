# TASK-14 进行期间的旧路线归档备份

日期：2026-11-25。用户要求在另一 AI 执行 TASK-14 时并行开展旧文件归档。本次完成复制式备份与恢复验证，不改变当前代码的路径、依赖或运行行为。

## 已完成

- 备份目录：`runs/legacy-archive/20261125-204452/`。
- `legacy-source.zip`：641 个文件，约 2 MiB；包括 629 个旧路线候选、2 个跟踪的历史演示产物、2 个人工核查项和 8 个共享边界上下文文件。
- `manifest.json`：逐文件绝对源路径、分类、字节数和 SHA256，包含 HEAD/分支及归档时间。
- `verification.json`：ZIP CRC 通过，全部 641 文件解包至新建 `restore-check/` 后逐一 SHA256 匹配；复查原文件未变化。
- 归档 SHA256：`d1c793dbe23c02896e23512b83385fd3153722c0a71606bfbded7823e5c5bd04`。
- 初始/结束 Git 状态快照分别记录在 `git-status-before.z`、`git-status-after.z`。备份来源为本次读取的工作区字节，不冒充新 Git 提交。

本次移动 0、删除 0；未改 AGENTS、SPEC/TASK、产品代码、pytest/打包配置或暂存区。为避免与 TASK-14 AI 争用共享日志，本条接续单独落盘，不编辑 LOG/TASK；这不代表 TASK-21 已开始或完成。

## 与 TASK-14 的边界

保护所有当前 fuzzctl 代码与新测试，尤其是正在修改的 cli.py、run_config.py、runner.py、replay.py、integration/test_replay.py；不覆盖他方改动。运行证据 runs/reports、虚拟环境、缓存、服务器辅助目录、Git 元数据及其他 worktree 都未纳入旧代码归档动作。

当前新测试仍加载 `tests/conftest.py`，其中导入旧 `sandbox.protocol`；pyproject 仍注册旧 CLI、发现旧包，并加入 agent_image 的测试路径。现在搬走旧树会影响 TASK-14 测试。因此这次只复制备份，不做依赖边界迁移。

## 实际移出工作区的待执行范围

以 manifest 中 `legacy_archive_candidate` 的 629 个逐文件路径为候选，不把共享边界上下文文件当成删除目标。主要涵盖 src/sandbox、src/agentfuzz、agent_image、agent_variants、controller_image、旧 tests/unit/integration/design，以及除共享入口和 TASK-07 冒烟之外的旧实验脚本。

根 Word、config、build 演示文件和 8 个共享边界文件本次仅作恢复上下文，是否移出需逐项确认。运行产物与任何不在清单中的文件不包含在移除范围。

后续需先明确是否把 TASK-21 的准备/清理拆到 TASK-20 前；不将用户要求并行备份解释成取消全部依赖。待 TASK-14 结束或明确隔离后，再同步测试 fixture 作用域/包发现/旧入口、复核静态引用，运行当前 fuzzctl 验证；按精确清单获得实际移出授权后才操作，并在删除前再次核对源哈希，变动文件暂停处理。

备份在同一磁盘内，只证明可恢复文件字节，不是独立灾备，也没有证明旧模型/环境可以重新跑出历史读数。归档本身不释放空间；清理源码主要改善工程边界。
