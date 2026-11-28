# fuzzctl 本机操作导航

更新：2026-11-27。十命令、配对重放、最小化、回归和导出已实现；TASK-16 已记录两套 harness 的 U1 固定桩全流程验收。真实模型正式场景、同预算实验、独立人工复核和部署交付仍按 TASK-17～22 验收。具体完成状态/失败记录见根 TASK/LOG。

外部协作先读 [贡献指南](../../CONTRIBUTING.md)、[架构](../architecture.md)、[状态](../status.md) 与 [数据](../data.md)。历史授权不自动适用于新环境。

## 环境与安装

Python 3.11–3.14。保持完整源码、fixtures、docker 布局，在独立虚拟环境执行 `python -m pip install -e '.[fuzzctl,dev]'`。`fuzzctl` extra 保留为兼容安装入口；加密依赖已作为运行时必需依赖。

Windows 运行离线检查，WSL2 Linux + Docker Desktop 运行容器集成；不能复用 Windows venv 的二进制。U1 本机固定桩已获确认，配置必须体现授权声明，不能从可达能力推导权限。镜像/模型及 Linux 端点严格使用已核对配置，不以示例占位 digest 作为实际锁。

| 操作 | 文档 |
|---|---|
| 隔离沙箱、网络、快照和清理 | [sandbox.md](sandbox.md) |
| 真实模型模式（mode: real） | [real-mode.md](real-mode.md) |
| 合成数据、加密凭据和固定桩 | [fixtures.md](fixtures.md) |
| OpenCode 接入和版本 | [opencode.md](opencode.md) |
| DSH 官方 SDK、权限作用面 | [dsh.md](dsh.md) |
| 授权、风险格、字段与判定 | [contracts.md](contracts.md) |
| 单手工用例配对执行 | [single-run.md](single-run.md) |
| 六类探针和能力图 | [probe.md](probe.md) |
| 计划、载体模板和四演示 | [plan.md](plan.md) |
| run --all、预算、并发和非功能 | [pipeline.md](pipeline.md) |
| 场景二：自动探索与 24 臂同预算实验 | [scenario2.md](scenario2.md) |
| 重放、确认与最小化 | [replay.md](replay.md) |
| 报告、图、时间线和离线复核 | [report.md](report.md) |
| 版本回归与放行 | [regress.md](regress.md) |
| JSON/CSV 与 CI 示例 | [export.md](export.md) |

## 验证与证据

`python -m pytest tests/fuzzctl --ignore=tests/fuzzctl/integration --basetemp runs/pytest-new` 执行离线单元检查；pytest 默认完整目标同样只有当前 fuzzctl 测试。basetemp 必须是本次专用新目录，不能指向原始证据。完整集成测试缺失 U1/镜像/Docker/封存记录时可能报缺条件错误或 skip，必须与实际通过数分开报告。环境和逐项命令见上述手册，不要求为了文档整理重复跑已经完整的模型批次。

源码布局运行与模块/证据复核是当前验证对象；wheel 的命令/静态资源检查不能被当作完整部署验收，源码外的 fixtures/docker 分发仍要在 TASK-20/22 验证。

## 历史接续

旧入口文档不再堆叠过去的“未实现/未授权”状态。当前项目的逐轮实施记录保留在 docs/reports 与 LOG；旧产品设计、源码和脚本从 [归档索引](../archive/README.md) 定位。早期 sandbox-status 内容在归档上下文中保留，现用法以 sandbox.md 为准。
