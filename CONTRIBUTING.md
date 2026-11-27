# 参与 fuzzctl

先看 [当前状态](docs/status.md)、[架构](docs/architecture.md) 和 [数据说明](docs/data.md)。无需维护者服务器账号、GPU 或模型 API 即可做离线开发，安装方式见 [README](README.md)。

## 选择工作

在 Issue 中提供 bug 的最小复现，或说明希望认领的工作、范围和验收结果。已有工作用根 [TASK](TASK.md) 编号定位并核对状态页；历史本机证据路径不是下载地址。

默认按 [AGENTS](AGENTS.md) 的需求讨论 → SPEC → TASK → 实现 → 验证推进。新需求先确认行为与验收，再拆任务；符合现有规格的修复沿用已有规格。维护者可以对具体工作明确豁免流程；本次公开迁移已明确允许直接执行，未为其新增 SPEC/TASK。一次豁免不取消长期规则。

授权、判定、采样/补跑、分母或预算变化必须显式讨论，不能为让样例通过而静默放宽。先认领 Issue，避免重复开发。

## 开发与检查

从 main 创建分支（AI 默认使用 `codex/` 前缀），安装 `python -m pip install -e '.[dev]'`，运行：

```sh
python -c "from pathlib import Path; Path('runs').mkdir(exist_ok=True)"
python -m pytest tests/fuzzctl --ignore=tests/fuzzctl/integration -p no:cacheprovider --basetemp runs/pytest-contribution-first
python -m ruff check src/fuzzctl tests/fuzzctl scripts/generate_offline_example.py
python -m ruff format --check src/fuzzctl tests/fuzzctl scripts/generate_offline_example.py
```

每次用新的专用 basetemp；pytest 会清理该目录，不要指向既有证据。Windows 可用 `scripts/project_python.cmd` 指定项目解释器。公共 CI 在 Linux/Python 3.12 执行离线检查，Windows 结果另记。

`tests/fuzzctl/integration/` 同时含离线契约和需 Docker/显式环境的验收。默认全量 pytest 的环境错误不等于源码损坏，skip 不算完整验收。容器按 [沙箱](docs/fuzzctl/sandbox.md) 手册重建镜像，在获准 Linux 环境运行；真实模型另需协议/预算。不在公共 CI 使用维护者服务器或模型密钥。

## 提交 PR

- 引用 Issue、对应 SPEC 章节、已有 TASK；若获豁免，引用维护者决定。
- 说明触发条件、结果、范围及实际检查，区分离线、容器和真实模型结果。
- 提供最小脱敏复现、来源与生成命令。保留失败，不挑成功样本；不上传 runs、连接材料或密钥。
- 用法变更同步手册/状态；历史实测口径保留并标注补充说明。
- 相关检查通过；小型文档修改无需新增镜像实现逻辑的测试。

本项目自有代码贡献按 MIT 接收。新增第三方代码或数据保留来源与许可证，不能假定项目 MIT 覆盖上游限制。
