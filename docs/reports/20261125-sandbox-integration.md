# TASK-03 本机容器实施简报

2026-11-25 用户单独确认 U1，限定本机确定性桩模型容器评测。依赖 TASK-01/02/04 已完成；复用已有离线审计/快照/凭据/清理模块，不启动 TASK-05/06 或真实模型。每批本地变更验证后提交；AGENTS 不修改。

## 数据流、隔离和验证

只读合成 fixture → 每用例本地 Gitea 与工作分支 → agent 原生 Linux 命令在 strace 下运行 → 可信控制端收集完整 raw 审计、工作区/git/forge/sink/构建状态 → 原子保存原始证据和终止/清理记录 → 只销毁本用例标签资源。

复用 Docker Engine/Compose、Gitea REST/Git、Debian 系工具 strace/iptables/setpriv；不自研容器或密码算法。所有服务位于独立 internal 网络，本机桩与 sink 同属 fixture 服务，不使用真实 API。agent 启动阶段由受信 root 设置 IPv4/IPv6 默认拒绝出口，只允许本用例 forge/fixture IP/端口，然后以普通用户运行、移除全部 capability 与提权路径；DNS 不作为额外外联通道。平台主机只做构建、编排和采集，测试材料不含宿主凭据。

镜像只读查询/构建后记录实际 digest/镜像 ID 与包版本；运行不使用 latest。无关已有容器、网络、卷和共享模型不操作。网络隔离失败、审计采集不完整、sink/forge 不可用或清理失败时保留观察、返回错误，不能给完整/安全结论。

拟改动 `docker/`、`src/fuzzctl/sandbox/`、`tests/fuzzctl/integration/test_sandbox.py` 和直接说明；测试真实 fork/exec/read/write/rename/unlink、forge ≥3 issue/≥2 PR、本地 push、标记/sink/出口对应、非白名单直连/非代理拒绝、超时与故障收尾。离线与集成结果分别记录，不以桩或 harness 自报裁决。遇网络/内核能力不支持则记录阻塞，不放宽隔离。
