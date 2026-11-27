# 主工作区隐藏目录与产物整理

日期：2026-11-26。用户指出 wp2-redteam 主目录仍有大量点开头目录及其他残留。本轮补充原清理的盲区：原 TASK-21A 结果位于独立 worktree，主目录未整合；本次只归档主目录中已查证停用的、Git 未跟踪的临时材料，记录为 TASK-21B，不提前应用源码清理补丁。

## 范围与依据

依据既定 SPEC S9/S10 的工程整理边界与用户维护者历史沟通持续清理要求。先生成本文件及 TASK，再建立清单/备份和恢复校验，最后按精确目录移动。AGENTS、业务代码、运行配置和验收门槛不改。

本次处理以下 12 个相对目录，绝对源根为 `<local-checkout>`：

| 目录 | 实际用途 | 动作 |
|---|---|---|
| .codex-tmp | 10 月图示生成脚本 | 保留脚本并归档 |
| .pt_final、.pt_final2 | 11 月 13 日旧测试生成的 JSON/数据库/校验文件 | 完整归档，不当作可丢弃正式证据 |
| .pytest_cache、.ruff_cache | 测试和 lint 缓存 | 移入归档，可在后续运行重新生成 |
| .pytest-tmp | 最新离线测试临时输出 | 当前无 pytest 进程占用；完整保留后归档 |
| .pytest-tmp-full、.pytest-tmp-full2、.pytest-tmp-meter | 11 月 17 日旧测试数据 | 完整归档，不只按目录名删除 |
| .tmp | 旧 pytest 输出、文稿文字提取与图示材料 | 完整归档，保留旧脚本/内容 |
| .tmp-patent-review、_tmp_patent | 专利文稿/PDF/图片/修改脚本 | 完整归档，文档内容不改 |

所有目录均为 Git 忽略项，预查无跟踪文件、重解析点或读取错误。进程元数据检查未发现 pytest 或使用上述目录的进程；已在运行的其他进程不终止。备份前后文件有变化则暂停该目录，不删除新生成内容。

## 保留项及原因

- `.git`、`.venv`、`.gitignore`、`.gitattributes`、`.dockerignore` 是版本管理、当前解释器与工程配置，不能按点前缀当垃圾。
- `_tmp_srv` 约 101 MiB，已知含服务器辅助/可能的连接信息；不展开内容、不普通打包、不移动，以免影响其他 AI 的服务器工作。
- `runs` 约 7975 MiB、`reports` 约 2495 MiB，包含运行/审阅/文稿证据，不能直接清空；缓存归档也将放在 runs 内，归档不会凭空释放同盘空间。
- `data` 约 8 MiB 是旧路线数据，但主工作区旧 Docker/源码尚在，移出要与前轮源码补丁一起整合。
- `build` 不完全是缓存：包含 Git 跟踪的历史演示，以及未跟踪构建产物；暂不整目录移动。
- `src/fuzzctl`、`docker`、`fixtures`、`tests/fuzzctl`、docs/handoffs 未跟踪接续文件继续保留。
- `src/sandbox`、`src/agentfuzz`、旧镜像/测试等源码清理已在 codex/legacy-cleanup worktree 准备好，尚未应用到主目录。本轮不把目录残留整理误说成源码整合已完成。

体积为枚举时文件 Length 求和的近似值，不是已分配磁盘空间。缓存可能被未来测试/lint 自动重建。

## 执行与验收

在 `runs/workspace-residue-archive/20261126/` 保存只含这 12 个目录的 zip、逐文件 SHA256/字节数/原路径、恢复验证及前后状态。先实际解包验证，再把原目录移到同批次 `original-directories/`，保留原文件，不永久删除。

验收：源/目标绝对路径均在声明根内；移前/移后逐文件 SHA256 与清单一致，根目录仅移出本批目录；当前源码/锁/fixtures/必要配置/解释器及源证据不变。此为文件归档检查，不新增实现测试，也不重新跑模型或容器。

## 实际结果

- 已将上述 12 个目录从主目录移入 `runs/workspace-residue-archive/20261126/original-directories/`。
- 共 4083 个文件、283.12 MiB 原始材料，ZIP 为 39.03 MiB；永久删除 0。
- ZIP CRC、实际解包 4083 文件及移动后原件的 SHA256 全匹配，12 个旧源目录已移出。
- 821 个受保护文件（Git 跟踪文件及解释器）在归档操作后、更新本次治理记录前全部未变，Git 索引哈希未变。随后只回填 TASK/LOG/本报告等接续文档，不修改代码/锁/解释器。
- 清单：`runs/workspace-residue-archive/20261126/manifest.json`；验证：同级 `verification.json`；ZIP：同级 `workspace-residue.zip`。SHA256 为 `ee8d927c18393130e57528611367a633a8f9e5d274380b09d1edab2abd40f2ef`。
- 本轮未运行模型、容器或产品测试；这是目录移动与恢复校验，不改功能，不需要为可恢复文件整理新增实现测试。

恢复时应先确认目录未被后续工具重建，把 original-directories 中所需目录移回原路径；若原路径已存在，先比较，不覆盖新内容。也可将 ZIP 解包到新空目录后按 manifest 核对。pytest/ruff 后续会正常重建缓存，出现新的缓存不等于清理失败。

## 除点开头目录之外的残留

- `src/sandbox` 有 397 个 pyc（约 6.97 MiB），`src/agentfuzz` 有 48 个（约 0.4 MiB），`agent_image` 有 93 个（约 0.92 MiB）；tests 中共有 577 个 pyc（约 13.87 MiB），混有当前/旧测试。应用源码补丁只会移出受 Git 跟踪的旧文件，旧 pycache 仍需随实际旧树归档，不能漏掉。
- 当前 `src/fuzzctl` 的 48 个 pyc 约 0.59 MiB 是可自动生成的运行缓存，可再生但不必为了表面整洁干扰当前解释器。
- `build/lib` 中包含早先打包的源码副本，`build/presentation-20260929` 则有受跟踪的脚本和 PPTX。必须区分可再生构建副本与独有文稿。
- `data` 的三套 g6-office-baseline 是旧路线数据；`reports` 有旧服务器下载/验收/演示，`runs` 同时含确认方案、新旧运行证据及当前归档。按产品/时间/引用和最终产物是否已有独立副本整理，而不是全部清空。
- 主工作区旧源码和旧 README 仍因源码清理版本尚未整合而存在；原清理补丁需要保留这次 TASK-21B/LOG 新记录后重新生成，不可拿旧补丁覆盖本轮接续。
