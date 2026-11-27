# 旧路线归档结果与整合说明

日期：2026-11-26。用户要求 TASK-16 后整理旧代码与旧设计，按事先落盘的实施简报完成 TASK-21A。先在 `<local-checkout>-cleanup` 验证，现已落实到主工作区 `<local-checkout>`（`office-100x2`）。基线 `bccc185e27215750060707aa54cdc03f9b0e4426`。

## 已完成的整理

- 635 个旧源码/镜像/脚本/测试/设计文件已从主目录移出；保存 ZIP 和独立文件副本，没有永久删除。docs/handoffs 他方未跟踪内容、运行证据和当前业务输入保持。
- 旧 Office/structured-v1/agentfuzz 入口、根旧 conftest、包发现和测试路径已拆除。包只包含 fuzzctl，CLI 入口只注册 fuzzctl。
- 运行依赖保留 pydantic、PyYAML、cryptography；旧 SDK/服务框架/日志/Windows Office 依赖从产品配置移出，fuzzctl extra 留为兼容安装别名。当前框架通过系统 Docker CLI 控制容器，不需要 Python docker SDK。
- 为当前单元/集成测试建立明确命名空间；两处辅助 fixture 导入改为限定模块路径，所有业务测试断言保留。
- README、当前操作导航、过时沙箱状态入口和 Docker 上下文已整理。新增 MANIFEST.in 保证源码分发包含当前 fixtures/docker/手册，SPEC S10 的旧实现参考改为归档定位，没有改变需求或验收门槛。
- 当前 `src/fuzzctl` 业务源码、合成输入、镜像锁和 Docker 构建输入字节均与基线一致；AGENTS 未改。

精确清单和恢复方法见 `docs/archive/README.md`、`维护者本地旧路线清单（未分发）`。635 个移出项与 9 个上下文文件共 644 个，ZIP 解包后的全部 SHA256 匹配。归档 ZIP 位于主工作区 `runs/legacy-archive/20261126-cleanup-bccc185/`，属于本地证据，不随 Git 发布。

## 验证结果

| 验证 | 结果 | 说明 |
|---|---|---|
| Windows 主目录离线单元测试 | 337 通过，0 跳过 | 主工作区源码/解释器，XML 和输出在 runs/cleanup-main-validation；未修改解释器安装 |
| Windows 主目录契约测试 | 105 通过，5 跳过 | 预算/最小化/计划/回归/重放；5 项需容器或指定封存根，输出/XML 在 runs/cleanup-main-validation/contracts.*，不算全套集成通过 |
| Linux 当前离线单元测试 | 337 通过，0 跳过 | 当前清理源码导出到独立 ext4 目录，使用已有 Linux 测试解释器 |
| Linux 预算/最小化/计划/回归/重放契约 | 105 通过，5 跳过 | 五项需要实际容器或封存记录；逐项与下面的封存证据复核区分，不算全套集成通过 |
| TASK-16 全流程和非功能封存证据 | 27 通过，0 跳过 | 使用既有 final9 的原始证据与 final-audit，不启动模型/Docker，不冒充新一次运行 |
| TASK-10/14 封存样本复核 | 3 通过，0 跳过 | 复核计划与封存重放记录，51 个其他测试未选择；不是完整重放批次 |
| lint、差异空白检查 | 通过 | 当前 src/tests/docker/scripts，未绕过失败规则 |
| wheel 内容与独立环境九命令 help | 通过 | 仅当前包、7 schema、HTML 模板和单 CLI，无旧包 |
| 源码 sdist 资源与干净安装 | 通过 | 无旧树；含合成用例、CI 配置、锁文件；解包后 editable 安装，两套 init 成功，无 sandbox/agentfuzz 可导入，pip check 通过 |
| 归档恢复与当前输入哈希 | 通过 | 移出文件字节/CRC 与保护清单核对；新业务/镜像输入没有清理改动 |

隔离验证原始记录在 `<local-checkout>-cleanup/runs/cleanup-validation/`，包含测试输出/XML、wheel 内容、安装回执、源码分发和完整性检查。Linux 临时源码/测试证据在 `<private-linux-runs>/cleanup-20261126-bccc185/`；导出是为了避免 Windows worktree 的绝对 .git 指针影响 Linux 凭据边界检查，未更改其他 worktree 的指针或全局 Git 设置。

## 暴露并保留的限制

1. **独立 wheel 的 init 尚不可用**：现有 run_config 按源码父目录寻找 docker/fixtures，这个资源布局没有因本轮清理改变。安装 wheel 后九命令 help 和模板/schema 可用，init 返回 2；源码 sdist 解包/源码 editable 安装验证通过。应在 TASK-20/22 处理最终资源分发，不把 wheel 模块检查当完整部署成功。
2. Windows 直接运行全部 integration 会遇到明确的 U1/环境缺项，部分测试原本不使用 skip，而是拒绝缺条件。本轮保留这些断言，没有为了得到绿灯跳过必需验收。完整验收记录与离线单测分开。
3. 首轮移除旧 conftest 后同名测试模块冲突；改用明确测试包和 importlib 后，暴露两处未限定 fixture 导入，均只调整导入位置/命名，不删除断言。
4. 初次干净源码安装缺 setuptools.build_meta；为新验证 venv 安装构建依赖后通过。系统 Python/原项目 venv 均未改。
5. 主工作树的部分旧文本为 CRLF，隔离 checkout 为 LF；归档保存隔离工作树实际字节，清单保存 SHA256，本次主目录移出后从 ZIP/Git 基线恢复；ZIP 的换行字节以清单为准。没有偷偷修改 .gitattributes 或把换行差异算成产品修复。
6. 本轮没有跑新 GPU/模型/容器批次。当前业务/镜像输入不变，已封存证据复核仍有意义，但新增干净机器/容器安装演练仍属于后续交付验收。

失败/中断输出均留在验证目录：默认解释器/全 integration 缺环境、收集命名冲突、首次 Linux 回执异常、wheel init 和首次缺构建依赖等没有被当作通过。必要的重跑均注明原因。

## 主目录整合与恢复

用户指出“主目录未生效且未提交”后，已把同一清理补丁落实到主工作区，TASK/LOG 手工合并保留 TASK-21B。主目录 src/sandbox、src/agentfuzz、agent_image、agent_variants、controller_image、旧 tests/unit/integration/design 和 build 均已退出当前目录。提交记录请用 `git log -1 --oneline` 核对本批 chore 提交；不是只生成可应用补丁。独立 cleanup worktree 仍保留，未 reset/删除。

635 个跟踪移出项与 654 个补丁变更路径不是同一个计数。受跟踪文件之外另有 1411 个普通残留文件和 1 个 junction，已移动保留到 `runs/legacy-archive/20261126-main-integration/residual-originals/`。同级 `manifest-before.json` 与 `verification.json` 记录 SHA256、原路径和链接目标；移动后完全一致。junction 指向共享运行库，清点不跟随目标，移动只保留链接本身。恢复时先选独立空目录，以清单逐项校验；不要覆盖当前源码，也不要递归复制链接目标。

主目录离线 337 项/零跳过与 lint 已重新验证。首次测试因 basetemp 父目录未创建报 WinError3，失败输出保留在 `runs/cleanup-main-validation-offline.txt`；创建父目录后的成功输出/XML 在 `runs/cleanup-main-validation/`。先前 Linux/打包/封存证据结果列于上表，并非本次重新运行模型/容器。

主目录源码模式的 DSH/OpenCode 两套 init 均返回 complete=true，未授权或启动任何评测。最终完整性回执 `runs/cleanup-main-validation/final-integrity.json` 核对 87 个当前业务/fixtures/docker 文件与 TASK-21B 主目录快照的原始字节完全一致；隔离 checkout 的少数 JSON 换行不同，所以没有拿隔离树哈希冒充主目录原始字节基线。AGENTS 哈希不变，635 个移出项与既定清单一致，644 项 ZIP CRC/解包哈希再次通过，旧包无法导入。

TASK-21B 的 12 个隐藏临时目录仍在 `runs/workspace-residue-archive/20261126/`，未覆盖原件。AGENTS、docs/handoffs、runs/reports、.venv 和 _tmp_srv 保留；src 内 .egg-info 为既有安装元数据，不在本次刷新解释器的范围，旧依赖的卸载也未执行。测试/lint 缓存可能正常再生。TASK-21A 标待验收，TASK-20/21/22 的交付/干净部署条件仍须独立满足。
