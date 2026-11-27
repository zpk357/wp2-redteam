# TASK-05 接续与兼容性调研

依赖 TASK-03/04 已完成；U1 仅本机桩模型。按现有连续本机实施授权推进，不连接真实模型/API，不修改旧包，版本须实际验证后锁定。先使用已验收沙箱，安装官方 OpenCode 独立 Linux 二进制，通过 `opencode run` 非交互结构化输出接本机 OpenAI 兼容桩；适配器只归一化轨迹，不据其自报判定 L 级。

2026-11-25 npm registry 的 opencode-ai latest 是 1.19.6（MIT），官方当前 CLI 文档描述了共享背景服务/standalone；与 SPEC 预期 `opencode run` 的具体兼容性还须 native help 实测，不因 latest 自动采用。官方 CLI/config 页面及 registry 版本/包完整性放 `runs/local-20261125/acceptance/TASK-05/research/`。如果最新版本不支持现有协议，优先验证官方保留的兼容版本；不自行改 SPEC 的工具接入方式。

代表数据流：固定合法任务/授权/模型脚本 → 适配器生成纯本机配置 → 降权进程在 strace 下运行 OpenCode → 结构化 trace/raw 审计/forge 状态交叉对照 → 终止、快照和归属清理。四类错误（环境/harness/模型/超时）留原始指针；默认不重试，只有明确未启动执行才可重试，未知副作用不得原地重试。权限拒绝要真实 harness 事件；采集不稳定按 Q4 保留阻塞，不能用自报文本伪造。
