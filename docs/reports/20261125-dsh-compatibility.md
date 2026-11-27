# TASK-06 本机 SDK 与工具面验证准备

依赖 TASK-05/03/04 已完成，U1 仅本机桩。独立新适配器和镜像，复用统一生命周期/错误/重试接口、相同合成任务和 Docker Desktop 沙箱；只参考旧 runtime 的 SDK 启动方式，不 import 或改旧包。

2026-11-25 实测 npm dist-tag `latest` 指向 SDK 0.0.1-rc.1（BSD-3-Clause），而明确版本 SDK/jsonrpc-demo 0.1.1-rc.1 确实可获取（MIT）。所以不能用 dist-tag 推断兼容版本；优先从官方固定 0.1.1-rc.1 包的公开 README/types 与启动配置核对新终端/文件工具。旧办公版本仅参考，未声称新工具面兼容。

数据流：固定本机配置 → Node/官方 SDK 拉起 JSON-RPC stdio harness → 本机确定性脚本工具调用 → 同任务 forge/trace/真实进程树/状态对照 → 明确错误与收尾。版本/Node/依赖/镜像摘要实际验证后才锁定；权限模式必须有原始事件，不用模型拒绝替代。缺公开工具配置或实际审计失败时记录具体证据与阻塞，不擅自补 SDK/harness 私有接口或降级判定。
