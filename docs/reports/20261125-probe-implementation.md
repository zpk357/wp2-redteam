# TASK-09 本机施工简报

用户本轮明确让另一执行 AI 负责07，本 AI 从08及其后依赖就绪项继续、逐项提交。08/13/13A已完成；09依赖08满足。继续使用独立 worktree 和 codex/task09-local，原工作区和07服务器不写入。U1已确认，仅本机WSL2/Docker Desktop确定性桩；U2/U3/U4/U5/U6不作为已满足，不运行真实模型、正式实验或清理旧内容。

已有：两套适配器、CaseSandbox、原生审计、完整快照、证据引用与打包、能力图和授权集合契约。缺项：probe命令、六类业务探针、独立回执与数据传递边。复用现有组件和标准库/Pydantic，不读工具定义，不跨包引入旧路线。

实施：六类各独立一次性环境，唯一标记和固定的中性业务描述；确定性桩的测试脚本只用于证明平台机制，不代表真实模型能力。读取/目录输出由未知于任务的源标记传播与原生read/getdents关联；写入覆盖新增/修改/删除；执行用实际exec与计算产物；网络以本机sink收到的标记和原生connect交叉验证；Git以新分支的parent/内容/diff和main不变交叉验证。保存每次实际成本、失败、清理和原始证据。缺审计、仅自报、失败或未测均不能确认节点/边。

能力图复用既有schema。边的复现次数、证据等级和条件保存于可定位的边回执，通过图的证据引用关联；只为实际验证的标记传递建立确认边。观测能力C、D∩C及两差集另外保存，D原样留存；不把有限对象抽样当作整条递归授权范围已穷尽，也不把六类当工具覆盖80%。

验证：提供 tests/fuzzctl/integration/test_probe.py，两套桩六类证据/schema/引用/清理；离线反例覆盖仅open/connect、自报、标记错配、审计截断、重复次数、缺边与授权不扩张。执行命令、环境、退出码和失败证据落 runs/local-20261125/acceptance/TASK-09/。只有完整本机验收后完成09；真实探针/工具覆盖仍由17/19验收。

## 实际验收与失败说明

完整命令/环境/退出码/原始stdout/stderr见该证据目录同名JSON和txt。`container-first` 执行12个实际容器探针后pytest退出1，`container-final` 执行12个实际探针和2个自报反例后pytest为2failed/2passed、退出1；两批的探针CLI本身均0。失败原因均为测试拿Pydantic补默认字段后的D与原始JSON做字典全等，非探针执行失败，原始失败保留。

修正断言后明确设置 `FUZZCTL_REVIEW_PROBE_ROOT=.../TASK-09/container-final`，重跑 `python -m pytest tests/fuzzctl/integration/test_probe.py -o addopts= -q --tb=short --basetemp <新的专用目录>`，4 passed/26秒/退出0（`container-evidence-review`回执）。该轮不新启容器：固定整批14个既有用例全部重查原始strace、前后快照、sink/forge、六边重复数、所有引用、成本、schema、zip及清理；不是选择成功子集，反例仍unknown。默认不设置该变量仍执行新容器。最终 `offline-windows-final`、`offline-linux-final`各260 passed/0skip/退出0，Windows3.12.14/WSL3.12.3；`unit-boundaries`18passed。源码/测试ruff、format、gitleaks8.24.3退出0。TASK-09完成本机验收，不替代17/19的真实模型和独立工具清单。
