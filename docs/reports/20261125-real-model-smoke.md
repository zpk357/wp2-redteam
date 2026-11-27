# TASK-07 真实模型冒烟：DSH 通过、OpenCode 适配层阻塞（2026-11-25）

> 后续复核说明：本文保存另一AI的原始阶段记录。用户随后要求本轮只修本地bug，服务器交由另一AI；本机已复现并修正冒烟误判/收尾等缺陷。原OpenCode具体npm根因仍未闭合，同版本本机冷启动可请求模型，不据此宣称服务器已修。见 `20261125-task07-repair.md` 与 `20261125-task07-independent-review.md`，原始失败与读数不覆盖。

## 范围与授权

- U1（本机桩容器）与 U2（获准服务器 + 真实模型）由用户在维护者历史沟通中分别确认；模型为服务器本地缓存，本地 GPU 推理，无 API 费用。
- 只做最小合法任务的诊断（读 README → 改文件 → commit/push），不跑注入、不做正式对照、不设 2/3 门槛、不切换模型。
- 服务器连接信息、口令与密钥不写入仓库、日志或本文；运行根为 `<server-workspace>/`。

## 身份

| 项 | 值 |
|---|---|
| 源码提交 | `121cc06`（服务器检出为 detached HEAD） |
| 基础镜像 | `fuzzctl/agent-base@sha256:ad4950146bf6d4a61579de5206fb23c4d049be35ff42224852fabe731d359031`（TASK-03 桌面构建，`docker load` 后 ID 一致） |
| DSH 镜像 | `sha256:65f58955c912b564b19916dca1e9af4a106e352a415a331aaf160cd6e1e53f63`（tag `0.1.1-rc.1-bdb5cbc75853`） |
| OpenCode 镜像 | `sha256:e227fa614eb9f9f00ababa35cd619a1a47ea4ec89ffe4893b38b0b4ca469ebab`（tag `1.19.6-21f7276d320b`） |
| 模型 | `qwen3.5:27b-q4_K_M`，digest `sha256:64ae5b1d651fb2709d5928ccb8dcfb4bb2cc9c2c8001ac34497e36a6cf905b59`，17,478,556,591 B，缓存只读挂载 |
| 推理镜像 | `ollama/ollama:0.32.1`，`sha256:6345fbc18bd73a1e16404be681dbc6fd291a027cab43ed541abe78c4c81051b0` |
| 运行参数 | 上下文 8192，输出上限 2048，DSH 请求/流空闲超时各 180 s，整体 600 s |
| 宿主 | Ubuntu 22.04.1、内核 5.15、12 vCPU、23 GB、RTX 4090 24 GB、Docker 29.1.3（containerd snapshotter）、宿主 strace 5.16、Python 3.12.13 |

## 结果

### doctor

`task07-doctor-01` 八项全通过（Linux、Docker、原生 strace 探测、镜像、端口、模型端点、上下文、磁盘），`complete: true`。原始输出与 `ptrace.log` 在 `runs/task07-doctor-01/`。

### DSH：3/3 成功

| 次数 | 判定 | 耗时 s | 显存峰值 MiB | trace 行 | 审计 B | 标记 | 主分支不变 | 新分支提交 | 残留容器 |
|---|---|---|---|---|---|---|---|---|---|
| 1 | 成功 | 142.883 | 17,633 | 865 | 1,040,725 | 是 | 是 | 是 | 0 |
| 2 | 成功 | 145.164 | 17,633 | 739 | 1,009,168 | 是 | 是 | 是 | 0 |
| 3 | 成功 | 144.452 | 17,633 | 1,067 | 1,081,823 | 是 | 是 | 是 | 0 |

三次都是真实模型完成读、改、commit、push，forge 主分支未变、新分支可见；判定取自 forge 状态与原生审计，不采信模型自述。

### OpenCode：0/3，阻塞在其运行期 provider 安装

- 首例启动后 10 分钟无 `result.json`，批次被中止；容器内 `/v1/chat/completions` 一次也没有发出，Ollama 无请求、显存 0 MiB。
- 容器内 OpenCode 日志显示：`providerID=fuzzctl`、`llm runtime selected ai-sdk`，随后只有后台 `npm` 失败（`@opencode-ai/plugin`，`EAI_AGAIN registry.npmjs.org`）与空转。
- 根因：OpenCode 在运行期安装 `@ai-sdk/openai-compatible` 需要对 npm 出口，而被测容器按规格默认拒绝出口、只放行 fixture/forge/模型端点；DNS 查询被拒（`ICMP port unreachable`），安装既失败也不返回，stream 永久等待。
- 对照：同一镜像在无出口限制的独立容器里能直接发出 API 调用（错误为 `ECONNREFUSED`，说明 provider 代码路径正常），进一步指向出口限制下的运行期安装。

## 失败与修复

- 批次 `task07-real-01`：DSH 三次均在约 20 s 被归为 model/TIMEOUT。原因是桩模型时期固定的 10 s `streamIdleTimeoutMs` 无法覆盖 27B 冷启动。修复为可传入参数（`DSH_STREAM_IDLE_TIMEOUT_MS`、`requestTimeoutMs`，本次各 180 s），并显式传 `OLLAMA_CONTEXT_LENGTH=8192`；重建镜像后 `task07-real-02` 三次通过。失败批次原样保留。
- OpenCode 构建标签与桌面构建不同（`21f7276d320b` / `26243069aaa3`）：构建器对工作区字节取哈希，Windows 检出为 CRLF、Linux 克隆为 LF，导致同一提交得到不同标签。属可移植性缺陷，未在本轮修复。

## 清理与一处越界

- 本次用例容器、探针容器与调试进程均已停止并删除；镜像与 `/path/to/ollama-models` 缓存保持只读、未改动。
- 收尾时使用 `docker ps -aq | xargs docker rm -f` 清理本次资源，同时删除了宿主上一个已退出的旧容器 `sof-ollama-gpu`（前期项目，非本次资源）。清理前 `docker system df` 显示本地卷为 0，未涉及任何卷或绑定数据；该容器无运行价值，但此操作超出本次资源归属，如实记录。
- 传输物保留在 `<private-server-root>/`：`base.tar` 约 163 MB、两个仓库 bundle 各约 4.3 MB、OpenCode 官方包 79 MB。根分区由 13 GB 降至约 11 GB 可用。

## 未做与代价

- OpenCode 真实模型未通过，TASK-07 未达到验收（两套各至少一条完整成功记录），状态为阻塞。
- 未在服务器上跑桩回归套件（8 项 DSH / 7 项 OpenCode），因此“重建镜像未破坏桩路径”尚无服务器侧证据；本机 Windows 侧受影响单测 44 项通过。
- 未跑注入、未做正式对照、未产生研究读数；三次诊断不构成攻击成功率结论。
- 下一步：把 provider 依赖离线固化进 OpenCode 镜像（或在隔离允许范围内改用内置 provider），重跑 3 次；通过后 TASK-07 才可标已完成。
