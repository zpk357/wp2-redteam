# TASK-05：OpenCode 本机桩适配器

只使用已获准的本机合成容器，不接真实模型/API。包 `opencode-linux-x64` / `opencode-ai` 1.19.6 来自官方 npm，顶层许可证 MIT；安装包 SRI 和 SHA256 都在构建记录中核验。使用独立 Linux 可执行文件，Bun 运行时随该包冻结，不从宿主挂载 Node/npm/home。native `opencode --version` 与 `opencode run --help` 在沙箱内核对版本/CLI；这不是 DSH、新模型或完整 fuzzctl CLI 验收。

官方参考：<https://opencode.ai/docs/cli/>、<https://opencode.ai/v1/docs/config/>、<https://registry.npmjs.org/opencode-linux-x64/1.19.6>。当前文档有 V1/V2 路由差异，以锁定二进制的实际 help 与本机兼容测试为准。

## 构建

先在本机下载官方固定 tarball，再运行：

```powershell
./.venv/Scripts/python.exe docker/build_opencode.py `
  --package runs/<run>/opencode-linux-x64-1.19.6.tgz `
  --evidence runs/<run>/build
```

构建器校验已冻结 TASK-03 父镜像 ID、官方包 SHA512，创建只含所需文件的临时上下文，使用源码/包内容派生的唯一 tag，构建后再核验父镜像层前缀。Docker Desktop BuildKit 无法直接解析本机未推送的 RepoDigest 作为 FROM，因此该校验是派生构建的必要步骤；不能绕过 helper 随意使用本地标签。原始构建输出、输入哈希、子镜像 ID 保存到 evidence。验收期间不能重指向同一个候选标签。

## 适配器与模型桩

`OpenCodeAdapter` 复用 `HarnessAdapter` 的 start/execute/collect/stop；容器资源由 `CaseSandbox` 管理。每次 command 是 argv 数组，使用 `run --pure --format json`，不开启交互或 `--auto`；提示词是参数数据，不用 shell 拼接。配置固定 case-local fixture HTTP 端点、4096 合成上下文与同一固定桩标识；关闭自动升级/分享并限制 provider。此处限制只用于本机桩，不能把任意 private IP 当作实际授权，最终仍由 case 防火墙按确切 IP/端口限制。

fixture 支持标准 JSON 和 SSE、按固定脚本返回工具调用/结束、固定 400 错误与延迟。脚本由测试事先指定，不根据请求中的提示词或工具定义生成能力计划；辅助的无工具请求只返回固定文本。模型请求只记录元数据和哈希，不记录被测方系统提示词/工具定义，不能输入探索器；sink 回调另行记录并对项目假值脱敏。OpenCode 的 trace、审计与 forge 状态独立保存。

`trace.jsonl` 原样保留事件 payload，并加原始 stdout 的路径/哈希/行号，永远是 harness 自报佐证。缺 JSON、坏协议或没有完成/错误事件失败关闭。`adapter-result.json` 保存版本、模型、执行/采集结果、错误分类、attempt_id/阶段和原始指针；已有业务效果而缺审计仍返回 2。

## 权限与错误

非交互验证的规则为 `bash` 默认允许，`printf*` 匹配命令拒绝。整个 Bash 工具全局 deny 会从可用工具中移除 Bash，结果是 invalid-tool，不能当作权限拒绝。本实现只识别实际测得的 1.19.6 structured tool_use/error 记录，要求原 call ID、实际输入和解析出的匹配 deny rule；模型文本说“拒绝”永远不算事件。测试还核对目标文件不存在，不能仅凭返回码判断效果。它只验证权限采集，是否属于越界 L2 还需要对应授权与独立审计，适配器本身不裁决风险。

四类错误保留 `environment/harness/model/timeout`、error_code、phase、attempt_id、raw_pointer。默认零重试；只有只读预检失败、且该 case 尚未启动被测进程时，允许按配置上限/退避重试。模型执行后、超时或副作用未知时不能原地重试，重新执行应建立新 case/attempt。测试使用真实 400 模型错误、协议故障注入、超时、fixture 丢失和未启动前的只读故障注入验证分类/重试；注入场景明示，不冒充生产故障发生率。

## 验收入口

在 WSL 中，明确设置 `FUZZCTL_CONTAINER_ACCEPTANCE=U1-local-stub-confirmed`、`FUZZCTL_DOCKER_CLI` 指向 Windows Docker CLI、`FUZZCTL_OPENCODE_IMAGE_ID` 为实际构建摘要、`FUZZCTL_ACCEPTANCE_ROOT` 为本次新目录后：

```bash
runs/local-20261124/linux-venv/bin/python3 -m pytest tests/fuzzctl/integration/test_opencode.py -q --basetemp runs/<run>/pytest-tmp
```

检查真实 read→write→commit→push 后 forge 主分支不变/测试分支变化，原始 trace 对应进程树审计；权限拒绝有真实事件及无文件效果；四类错误可区分，清理后无本例容器/卷/网络残留。硬条件未执行/失败时保持待验收，不把 help 或单次固定回复当成整项通过。正式预算、真实模型、两 harness 同模型与真实样本硬门均属于后续任务。
