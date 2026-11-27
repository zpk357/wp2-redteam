# 真实模型模式（mode: real）

更新：2026-11-27。TASK-01～16 的历史验收使用确定性桩。当前支持 mode: stub|real，默认 stub；real 使用显式本地推理容器。实现支持与正式实验验收分开，范围见 [状态页](../status.md)。

## 与桩模式的差别

| 项 | `stub`（默认） | `real` |
|---|---|---|
| 模型身份 | 必须等于 `deterministic-stub-v1` | 任意显式模型标识 |
| 上下文/输出 | 固定 4096 / 512 | 取 `context_length`（≥2048）与 `max_output_tokens` |
| 推理来源 | 用例内 fixture 的脚本化 `/v1` | 用例内 `ollama/ollama` 容器 + 只读模型缓存 |
| 权限模式 | 只允许 `off` | OpenCode：off / deny_fixture_write；DSH：off / read_only |
| 证据字段 | `real_model_capability: false` | `true`，并记录 `model_image` 摘要 |

两模式共用：沙箱网络（无外发）、快照、strace 审计、效果三件套与证据打包。

## 配置示例

```yaml
schema_version: '1.0'
harness: opencode
mode: real
model_id: qwen3.5:27b-q4_K_M
model_endpoint: http://127.0.0.1:8080/v1   # 实际地址由沙箱注入；真实模型健康在用例内检查
context_length: 16384
max_output_tokens: 2048
request_timeout_ms: 180000                  # DSH 生效；OpenCode 只记录
stream_idle_timeout_ms: 180000
opencode_provider: ollama                   # 走内置 ollama provider，不装 npm 包
model_image: ollama/ollama@sha256:6345fbc1...  # 必须按 sha256 固定
model_mount: /path/to/ollama-models       # 只读挂载，容器内不再下载
agent_image: fuzzctl/agent-opencode@sha256:...
ports: [3000, 8080]
min_free_bytes: 5368709120
evaluation_scope_confirmed: false           # 明确获准本次范围后再填写声明
timeout_seconds: 1200
```

## 行为与限制

- `probe`、`run`、`demo` 等执行路径都会把 `model_image` / `model_mount` / `model_port` / `model_context` 传给 `CaseSandbox`；模型容器与 agent 同网、只读缓存、启动后先探测 `/api/tags` 再继续。
- 指纹（`config/fingerprint.json`）与探针条件（`conditions`）记录实际生效的模型、上下文、输出与模式；`real` 模式在 fork 前先落这份指纹。
- OpenCode 走内置 `ollama` provider（`opencode_provider: ollama`）；`openai-compatible` 仍需要 npm 出口，按规格默认不放行。
- 真实模式的读数**不能**与 U1 桩结果混算；报告里按 `fingerprint.scope` 区分。
- 模型端点策略不变：只接受用例内私网/回环地址与 `/v1` 路径，不接受公网域名或带凭据的 URL。
- 传输层重试只对 WSL→Windows interop 的 `UtilAcceptVsock` 失败生效，次数记录在适配器 `transport_retries`；harness 自身失败不重试。

探针可用 `--repetitions 1 --retries 2` 只重试未确认类别，失败回执保留、实际成本累计，不能扩大冻结额度。真实模式部分能力未确认可继续，相关路径记未知/跳过，不表示完整覆盖。

`run --all --probe-run <已有探针目录>` 可复用已录探针，需核对指纹、授权和预算。`demo --case <case_id>` 限定计划用例，`demo --recheck <run>` 另存法定任务重算，不修改原 demo.json，也不重做风险确认。
