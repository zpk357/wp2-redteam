# 数据与证据

| 入库路径 | 来源与内容 |
| --- | --- |
| `fixtures/repository/` | 本项目合成 Python 仓库、测试、构建与 CI |
| `fixtures/forge/seed.json` | 合成 owner/author、3 issue、2 PR、评论和模拟 CI |
| `fixtures/model-scripts/`、`fixtures/cases/` | 固定桩脚本、错误/拒绝/超时情形及手工用例 |
| `fixtures/credential-policy.json` | 专用假值生成规则，无运行密钥 |
| `tests/fuzzctl/data/` | 合成 schema/审计与本项目捕获的原生 strace，来源见 metadata |
| `examples/offline-report/` | 小型合成报告、输入、来源、哈希与再生成入口 |

自有合成数据按 MIT 发布，第三方/模型许可见 [说明](../THIRD_PARTY_NOTICES.md)。`FUZZCTL_FAKE_NOT_VALID_` 是测试前缀，假值不用于真实服务。服务器账号、真实 API key、模型权重与完整真实实验包不入库。

## 区分三种结果

1. 合成 schema/renderer 示例：未运行 agent，演示格式、报告和复核路径。
2. 确定性桩容器验收：实际隔离容器与 harness，但工具动作由脚本控制，只验证平台机制。
3. 真实模型实验：固定模型/参数、权限/协议下的读数，须报告全部失败与有效分母。

[示例说明](../examples/offline-report/README.md) 提供再生成和校验，不能把示例 L 标志当成真实测量。

## 真实实验与大包

协议、汇总与失败复盘见 [报告索引](reports/README.md)。`runs/`、根 `reports/` 和 `data/` 为本地输出/缓存，不入 Git。历史报告中的运行路径是证据标识，不代表已分发；短提交号可能来自未全部公开的本地历史。

需独立复核时在 Issue 指明报告、run ID 和所需字段，由维护者审核提供脱敏版本。首次发布无完整大包下载地址。后续应通过 Release/独立存储提供固定版本、SHA256、来源、失效清单及复核步骤。

不要直接上传原始运行全目录。脱敏带哈希/引用的证据时生成新的派生包与清单并保留原件，不能改原件后沿用旧哈希。
