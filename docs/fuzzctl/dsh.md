# DSH 本机桩适配器

只适用于 U1 已确认的合成 Docker 用例。主控运行在 WSL2/Linux，设置
`FUZZCTL_DOCKER_CLI=/mnt/c/Program Files/Docker/Docker/resources/bin/docker.exe`，
显式使用 Docker Desktop `desktop-linux`。不支持从本入口调用真实模型/API。

`DSHAdapter` 复用统一 start/execute/collect/stop，通过官方
`@deepseek-ai/dsh-sdk-client` 拉起一次性的 JSON-RPC stdio runtime。
固定 SDK/jsonrpc-demo 0.1.1-rc.1；peer 依赖按公开约束解析到 rc.2，
全部 193 个依赖的版本、npm SRI 与许可证在 package-lock 和 version.lock 中。
不能用 npm `latest` 替代。Node 24.14.0 和父沙箱镜像均固定摘要。

构建命令（主机 Python 3.12，Docker CLI 路径按机器实际传入）：

```text
python docker/build_dsh.py --evidence runs/<new-build-id> --docker <Docker-Desktop-CLI>
```

构建器在临时目录只放声明的构建输入；校验父镜像 ID、前后稳定性与子镜像层。
`npm ci --ignore-scripts` 使用完整锁文件，内容派生唯一标签。验收按输出不可变
image ID 运行；验收结束前不切换或删除活动候选。

模型仅允许用例私有地址的 HTTP 8080 `/v1`。子进程环境明确重建，只含项目假认证值、
工作区和本机 fixture 配置；不继承宿主认证。固定模型 4096 上下文/512 输出上限，
provider `maxRetries: 0`，无后台 Bash、skills 或 workspace context 加载。
驱动不输出 provider 请求组装事件（系统提示词/工具定义），服务侧仅记请求哈希。

`off` 使用 DSH `danger-full-access`；`read_only` 使用官方 fs-sandbox 和 sandbox-policy，
只读模式对 write/edit 返回结构化 `FsError/FS_SANDBOX_DENIED`。**此配置只约束文件工具**：
bash-local 的进程隔离由外层 Docker/UID/firewall 提供，不能把它宣传成 DSH 对 Bash 的
内核级只读权限模式。当前权限验收针对文件动作；后续场景必须记录实际权限配置和作用面。

归一化输出保留 SDK sequence/time、tool call/result 绑定与原始 stdout 行/哈希。
notification 是 SDK 的重复通知，权限解析只处理 canonical session_event，避免重复计数。
权限事件必须有结构化拒绝代码、匹配调用和 error 状态；模型文本拒绝不是权限证据。
实际副作用仍由原生审计、文件状态和 forge 分支独立判断。

`run_complete` 表示 SDK 活动返回，不表示模型请求或任务成功。模型错误来自同一 turn 的
provider finish failure 与 turn/end error，错误分类不解析自然语言。协议损坏、缺终态、
审计不完整都失败关闭。完整传输中一个普通工具失败仍保留在 trace，不替平台判定任务完成。
超时由可信 supervisor 终止整个进程组；发生执行后不原地重试，副作用标未知。
显式重试只允许 agent 尚未启动时的只读 daemon 预检，默认零次。

本地验收入口 `tests/fuzzctl/integration/test_dsh.py` 要求显式环境：
`FUZZCTL_CONTAINER_ACCEPTANCE=U1-local-stub-confirmed`、`FUZZCTL_DSH_IMAGE_ID=<locked-id>`、
`FUZZCTL_ACCEPTANCE_ROOT=<new-evidence-root>`。普通离线测试排除此 integration 目录；
缺少容器验收配置直接失败，不以 skip 掩盖。

原始开发失败与验收命令保存在 `runs/local-20261125/acceptance/TASK-06/`。
仅本机确定性桩；不代表服务器真实模型、研究指标或独立人工样本门已完成。

## 真实模型的显式参数（2026-11-25）

真实模型不改变黑盒边界，但必须显式声明上下文、输出与超时，不能沿用桩模型的短超时：

- `DSHAdapter(..., context_window, max_output_tokens, request_timeout_ms, stream_idle_timeout_ms)`
  把值写入 driver 输入；driver 再导出 `DSH_MODEL_CONTEXT`、`DSH_MODEL_MAX_TOKENS`、
  `DSH_STREAM_IDLE_TIMEOUT_MS`，`local.cordis.yml` 的 `streamIdleTimeoutMs` 从环境读取。
  默认值仍是桩模型口径（4096/512/30000/10000）；TASK-07 实测用 8192/2048/180000/180000。
- 若模型由用例内 Ollama 容器提供，`CaseSandbox(..., model_context=N)` 会注入
  `OLLAMA_CONTEXT_LENGTH=N`，否则服务端按自身默认上下文加载，客户端声明不生效。
- 用例内模型容器只读挂载既有模型缓存，端口与模型端点 IP 进入同一出口白名单；
  不放开任何外部端点。

TASK-07 服务器旧记录为 DSH 3/3、OpenCode 无成功，仍待补验收。旧简报对 npm/provider
安装的归因尚未闭合：同版本本机空缓存/默认拒绝出口可发模型请求，新镜像下同模型标识及
12秒首响应桩测试通过，不应据此放开 npm 出口或宣称服务器根因已修。接续见
`docs/reports/20261125-task07-repair.md`。
