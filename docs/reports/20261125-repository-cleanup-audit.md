# 仓库清理审计

日期：2026-11-25。目的：识别新 `fuzzctl` 路线的必要文件、旧路线残留、生成物和可归档候选。此报告只做只读盘点；没有删除、移动、恢复、提交或修改用户已有代码。

## 1. 当前工作区事实

- 初始盘点时工作区有用户/其他任务的未提交改动：`src/fuzzctl/cli.py`、`src/fuzzctl/judge/replay.py`、`tests/fuzzctl/integration/test_replay.py`、`docs/reports/20261125-task14-handoff-review.md`。审计期间 TASK/runner/run_config 等文件又发生变化，说明工作区仍有其他执行工作；本报告是快照，清理前必须重新检查，不能覆盖这些文件。
- 当前主工作分支为 `office-100x2`；存在 `codex/task07-fix`、`codex/task08-local`、`codex/task09-local` 等并行/历史分支。分支不是未跟踪文件的备份，不能作为删除前的唯一保护。
- 根目录 `面向 Agent 的黑盒能力链发现与覆盖引导式对抗模糊测试技术-r2.1.docx` 的 SHA256 为 `3506f6a0…`；方案依据是 `runs/docx-review/output/面向 Agent 的黑盒能力链发现与覆盖引导式对抗模糊测试技术-r2.1.docx`，SHA256 为 `32f3fb53…`。根目录文件不是当前确认的清洁版副本，属于重复/来源待确认候选，不能直接删除。
- 运行证据在 `runs/` 下且由 `.gitignore` 忽略。它不是源代码，但包含 TASK-01～13 的验收证据和失败记录；不能用“未跟踪/忽略”作为删除理由。
- `src/fuzzctl`、`tests/fuzzctl`、`docker`、`fixtures`、`docs/fuzzctl` 已形成新路线的代码、容器、夹具、文档和测试集合。TASK-14 当前还有未提交实现，不能在清理时重置。

## 2. 目录分类

| 路径 | 当前判定 | 依据 | 建议动作 |
|---|---|---|---|
| `src/fuzzctl/` | 当前产品核心 | `pyproject.toml` 的 `fuzzctl` 入口；TASK-01～13 实现直接使用；S10 指定布局 | 保留，不做通用重命名 |
| `tests/fuzzctl/` | 当前产品验收测试 | TASK-01～13 记录、容器测试和当前 TASK-14 测试 | 保留；先完成 TASK-14 证据再整理测试命名 |
| `docker/` | 当前产品构建/隔离输入 | agent-base、DSH、OpenCode、fixture、锁文件和 compose 被新路线使用；probe.py 实际读取 task07-candidates.lock.json | 全部保留，包括当前诊断锁；不能因文件名含 task 编号当作临时文件 |
| `fixtures/` | 当前合成评测输入 | TASK-04、08～13 使用；不含真实凭据 | 保留 |
| `docs/fuzzctl/` | 当前产品说明 | 对应新路线的沙箱、适配器、报告、探针和契约 | 保留；README/旧 status 可压缩为现状加历史链接，不需要把历史正文重复堆在用户入口 |
| `SPEC.md`、`TASK.md`、`AUTHORIZED-EVALUATION-SCOPE.md`、`AGENTS.md`、`LOG.md` | 当前治理和需求证据 | AGENTS 流程及已确认 SPEC/TASK | 保留；清理动作必须同步 TASK-21 |
| `agent_variants/deepseek_harness/` | 旧运行时/参考输入候选 | SPEC S10 明确将其作为 DSH 驱动参考；新容器在 `docker/agent-dsh/` | 暂保留。待新 DSH 文档与构建完全不再引用后再归档，不直接删除 |
| `src/agentfuzz/` | 旧 agentfuzz 路线 | 27 个受跟踪文件；旧脚本和旧单元测试直接 import；无新 fuzzctl 生产代码直接 import | 归档候选，不是当前可直接删除项 |
| `src/sandbox/` | 旧 Office/structured-v1 主线 | 261 个受跟踪文件；`tests/conftest.py`、`tests/unit`、`tests/integration`、旧 CLI 和旧脚本直接 import | 高风险归档候选。删除前需拆分旧测试集合、移除旧入口并验证新测试独立收集 |
| `agent_image/` | 旧容器内运行时 | 58 个受跟踪文件；旧 Dockerfile、旧测试和脚本依赖；`.dockerignore` 仍保留旧 freeze manifest 例外 | 高风险归档候选。先修改构建上下文和测试入口，再决定是否移出交付树 |
| `agent_variants/` | 旧 DSH 办公运行时与 fixture | 14 个文件；旧 Dockerfile/driver/runtime，SPEC 当前仍作参考 | 暂保留，后续随参考依赖迁移后归档 |
| `controller_image/` | 旧控制器镜像 | 2 个受跟踪文件；未发现新 fuzzctl 入口依赖 | 归档候选，删除前检查旧实验恢复需求 |
| `tests/unit/`、`tests/integration/` | 旧路线测试 | 大量测试 import `sandbox`/`agentfuzz`；当前全仓 pytest 仍会收集它们 | 不能直接删除。应先建立 `pytest` 的新旧测试边界，再归档旧测试 |
| `tests/design/` | 旧路线验收设计文档 | 文件名为 office-v2 行为评估 | 归档候选，保留历史版本；不影响新 fuzzctl 测试 |
| `scripts/project_python.cmd` | 共享测试入口 | 新旧路线都可能使用；新路线记录中使用 | 保留，后续拆出 `scripts/fuzzctl/` 与旧路线入口 |
| `scripts/task07_smoke.py` | 新路线服务器诊断候选 | TASK-07 记录引用服务器冒烟；需与服务器实际脚本/锁文件核对 | 暂保留，TASK-07 完成后决定 |
| `scripts/agentfuzz_*`、`scripts/run_agentfuzz_*`、`scripts/run_structured_*`、`scripts/run_neighborhood_*`、`scripts/report_*`、`scripts/probe_error_capable_*` | 旧实验脚本 | 直接 import `agentfuzz`/`sandbox` 或旧 campaign | 归档候选，不直接删除；保留与历史运行记录的对应关系 |
| `config/`、根 `data/`、根 `reports/`、`build/` | 旧路线/生成输入候选 | 新路线主要使用 `fixtures/` 和 `runs/`；但 `.dockerignore` 保留一个旧 freeze manifest 例外；build 还有 2 个 Git 跟踪的历史演示文件 | 逐项核对后归档；不能整目录删除，build 不能全当可再生缓存 |
| `runs/`、`.tmp/`、`.pytest-*`、`.ruff_cache/`、`.pytest_cache/`、`.codex-tmp/`、`.pt_final*`、`_tmp_*` | 生成物/临时目录 | `.gitignore` 已忽略；含测试缓存、服务器辅助和历史证据 | 先不处理。`runs/` 保留证据；缓存可在单独获准的工作区清理批次处理 |
| 根目录 DOCX | 重复来源候选 | 与当前确认方案 SHA256 不同 | 先保留，用户确认后移动到 `runs/docx-review` 的历史输入或删除 |

## 3. 不能直接删除的关键原因

1. `pyproject.toml` 仍注册旧入口 `trace-redteam-v2-campaign = sandbox.fuzzer.v2_cli:main`，删除 `src/sandbox` 会立即破坏安装入口。
2. `tests/conftest.py` 直接 import `sandbox.protocol`；旧 `tests/unit` 和 `tests/integration` 也大量依赖 `sandbox`。不先调整 pytest 收集边界，删除旧代码会让全仓测试在收集阶段失败。
3. `agent_image`、`agent_variants` 和旧脚本仍被旧 Dockerfile、`.dockerignore`、README 或历史恢复命令引用。即使新 fuzzctl 不需要它们，也必须先把交付入口、构建上下文和历史恢复方式改成可验证状态。
4. `runs/` 内的失败记录是验收证据的一部分。清理源代码不能顺带清理运行记录，也不能把旧路线证据混进新路线报告。
5. 当前工作区有未提交 TASK-14 实现。任何 reset、checkout、整目录覆盖或批量移动都会越过用户改动保护边界。

## 4. 建议的清理顺序

### 阶段 A：先做低风险整理

- 保留源代码和历史证据不动，只把本报告和后续清单作为治理文档。
- 在 README 中把“当前 fuzzctl 路线”和“旧路线历史”分开；不删除旧代码。
- 给旧脚本/旧测试补统一的历史目录索引，记录它们对应的分支、运行记录和恢复命令。
- 处理根目录重复 DOCX 前，先核对用户是否还需要原始输入版本。

### 阶段 B：建立新旧测试边界

- 让新路线拥有独立的测试入口，例如只收集 `tests/fuzzctl`；单独保留旧路线测试命令。
- 移除或显式标注旧入口 `trace-redteam-v2-campaign` 是否仍为交付范围。
- 检查 `docs/fuzzctl`、SPEC S10 和 Docker 构建是否仍需要 `agent_variants` 作为参考。
- 重新运行新路线全量测试、安装、Docker 构建和锁文件校验。

### 阶段 C：形成可恢复归档

- 为旧路线生成逐文件清单、Git 跟踪/未跟踪/忽略状态、SHA256 和恢复命令。
- 归档分支不能保护未跟踪和忽略文件；对这些内容必须做独立压缩包或复制备份并验证恢复。
- 由用户确认具体清单后，才执行移动/删除。Windows 删除使用同一 PowerShell 会话，并先验证目标都在获准目录内。

## 5. 当前结论

现在适合做“边界整理”和“清单建立”，不适合直接批量删除。最明确的残余是旧 Office/structured-v1/agentfuzz 路线，但它还通过旧入口、旧测试和 Docker 构建上下文占据工程边界。建议先完成 TASK-14 和本机新路线闭环，再做阶段 B 的测试边界迁移；TASK-21 删除动作保留到用户确认具体清单之后。

本审计没有运行全仓测试，也没有改动代码。验证范围是文件清单、Git 状态、入口/引用扫描和目录分类。

## 6. 定量结果与具体耦合点

以 HEAD `400db05ab3032bc8cfded1bece9891c6db9e1c9e` 的 792 个 Git 跟踪文件为口径，不把 pycache、虚拟环境、运行目录计入源代码：

| 分类 | 文件数 | 含义 |
|---|---|---|
| 当前产品 | 128 | src/fuzzctl、tests/fuzzctl、docker、fixtures、docs/fuzzctl、task07_smoke.py |
| 旧路线归档候选 | 629 | 旧源码/镜像/测试/实验脚本，不代表可直接删 |
| 共享边界待调整 | 8 | 包与 pytest 配置、根 conftest、共享入口脚本、README 等 |
| 治理与来源 | 23 | SPEC/TASK/规则/日志/交接/研究记录 |
| Git 跟踪历史产物 | 2 | build/presentation-20260929 的脚本和 PPTX |
| 人工确认 | 2 | 旧 config 与根原始 Word |

逐文件绝对路径、分类、字节数及 SHA256 清单：`runs/cleanup-audit-20261125/tracked-inventory.json`；摘要：`runs/cleanup-audit-20261125/summary.json`。这些是候选审查清单，不是删除执行清单或备份。未跟踪的 TASK-14 文件单独保护，没有冒充已被 Git 保存。

源码 AST 扫描了当前 41 个 fuzzctl Python 文件及新测试/Docker Python 文件，没有解析错误，也没有 `sandbox`、`agentfuzz`、`app` 的直接导入。静态扫描不能覆盖所有动态/资源路径引用，但说明新运行时已基本独立。仍需处理：

1. **安装仍捆绑旧代码**：setuptools 只写 `where=["src"]`，没有限定 fuzzctl 包，同时注册旧 CLI；本机 find_packages 实际同时发现 agentfuzz、sandbox、fuzzctl 三个顶层包，移除旧树要同步包发现/入口。
2. **新测试仍加载旧 conftest**：即便指定 `tests/fuzzctl`，pytest 也会加载 `tests/conftest.py`，其顶层导入 `sandbox.protocol`。新测试不使用 trace_factory，但仍受到此收集依赖；应把旧 fixture 放到旧测试作用域，或明确新测试根边界后验证。
3. **共享测试脚本仍加旧路径**：project_python.cmd 与 pyproject 的 pythonpath 保留 agent_image；local_python.cmd 仅为兼容别名，不应只因内容短而删除。
4. **依赖与打包还需审查**：当前 fuzzctl 静态导入未见 docker SDK/FastAPI/uvicorn/structlog，而这些仍是全局依赖；cryptography 反而放在 fuzzctl extra。是否保留为服务依赖/可选依赖须通过干净环境安装和资源定位验证，不能单凭没 import 就删依赖。
5. **同名模块不能随意合并**：judge/metrics.py 负责逐动作/场景的越界比率，metrics.py 负责实验臂的覆盖/发现/沉淀；都有测试引用，职责不同。plan.py 生成计划，plan_runner.py 执行计划；后者未见新模块直接导入，属于待接线/待验收而非已证实死代码。
6. **资源文件确实被读取**：compose.task03.yaml 有静态测试；ride2.json 被 run_config 读取；两份 model-scripts 被 fixture 测试使用；build_inputs.py 被构建器使用。文件名看起来像早期任务产物不构成删除理由。
7. **文档状态滞后**：根 README 仍写“其余命令未实现/DSH 待验证”，docs/fuzzctl/README.md 仍以 TASK-03 数字为现状；而 TASK/LOG 已推进到后续任务。首批整理应纠正入口文档，再保留历史链接，避免新 AI 用旧结论判断现状。

## 7. 归档与磁盘空间风险

对 `archive/office-line` 和当前 HEAD 比较，`src/sandbox`、`src/agentfuzz`、`agent_image`、`agent_variants`、`controller_image`、`tests/unit`、`tests/integration`、`tests/design` 的已提交内容无差异。这说明旧源码主干已有可追溯的归档参考；仍不能据此删除工作区未提交文件、忽略数据或运行证据，也未验证归档的干净安装/完整恢复。

按文件 Length 求和的近似逻辑体积（不是已分配空间；运行中目录会变化；遇不可读文件可能低估）：reports 约 2495 MiB，runs 约 2006 MiB，.venv 约 452 MiB，.tmp 约 132 MiB，_tmp_srv 约 101 MiB，.pt_final/.pt_final2 合计约 109 MiB。最大空间不是旧 Python 源码，清理旧树主要改善可维护性；若要释放磁盘，需要独立的报告/证据保留和备份政策。

- `.venv` 是当前测试解释器，不能当缓存直接删。
- `_tmp_srv` 在 .gitignore 中被明确描述为持有凭据的服务器辅助目录，本次只读元数据，不展开文件内容；应由使用者确认停用后单独处置，不能上传到普通备份或 Git。
- `.pt_final*`、patent 临时目录和 reports 中包含历史文稿/演示/审阅产物，不按目录名字自动认定可再生。
- git worktree list 中有 3 个标为 prunable 的旧 worktree 元数据，以及仍存在的 TASK-07/本机工作树。本轮不 prune、不删分支、不操作仓库外路径；后续可单独核实元数据，不把失效元数据当真实目录删除目标。

## 8. 建议的决策边界

当前用户请求授权排查与提出整理方案，不是 TASK-21 的具体删除清单确认。先 review 本报告中的“保留新产品、旧路线归档、运行证据独立保留”的方向；如要提前开展原本依赖 TASK-20 的 TASK-21 工作，先确认拆出范围与依赖影响。然后形成修订 SPEC（若范围改变）/TASK 和逐路径可恢复清单，再执行文件移动或删除。无需为本次审计额外生成递归任务。

任何未来执行必须重新冻结目录与工作区状态，因为当前 TASK-14 仍在被其他工作修改。不得以本次快照覆盖后续进展。
