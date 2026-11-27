# TASK-07 真实模型冒烟：OpenCode 16k 上下文定案与两套六次诊断

## 范围与授权

用户在本轮明确：TASK-07 的服务器工作由本会话直接推进，先跑 OpenCode 再跑 DSH；代码只在服务器 `<server-workspace>/src-task07srv` 上修改，验证通过后再把服务器提交同步回本地并 rebase 到其它 AI 已推进到 TASK-14 的主线。使用服务器本地缓存模型与本地 GPU，无 API 费用；不跑注入、不做正式对照、不设 2/3 成功率门槛、不换模型、不开容器公网出口。

## 身份

- 代码：服务器提交 `dba433b`（`scripts/task07_smoke.py` 把 harness 顺序改为 `("opencode", "dsh")`），其父为 `80a30dc`（OpenCode 走内置 ollama provider）；回本地 rebase 后为 `e91746b` / `2ef98f5`。
- 镜像：DSH `sha256:e4b43df8861c1d9bcef867acc086ffe3d9f4af227deeee2d73d25295ed74b852`；OpenCode `sha256:6eb06982ae50fa4dadd498950f0653c3943fe028b44c1543ca51037c2530adb8`；推理 `sha256:6345fbc18bd73a1e16404be681dbc6fd291a027cab43ed541abe78c4c81051b0`（`ollama/ollama:0.32.1`）。
- 模型：`qwen3.5:27b-q4_K_M`，只读挂载 `/path/to/ollama-models`。
- 参数：上下文 16384、最大输出 2048、请求/流空闲超时各 180 s、单例超时 1200 s、`--opencode-provider ollama`。

## 结论

8192 上下文下 OpenCode 不终止的根因是上下文预算不足：系统提示加历史把窗口撑满，触发压缩后带 `compaction_continue: true` 继续，形成“继续—再压缩”的循环，不是模型拒绝停止。把上下文提到 16384、输出上限 2048 后，单例（`task07-probe-16k`）与整批三次全部正常终止并判定成功；OpenCode 侧不再出现该循环。同一批 DSH 三次中两次成功，一次仅因 note 少一个结尾换行被判失败。

## 读数

运行根 `<server-workspace>/`，读数时刻 2026-11-25T12:25Z（北京时间 20:25）。批次 `ab3087e71c9d`（`runs/task07-real-07/`），六次全部完整执行，`complete: true`、`acceptance_passed: true`、`exit_code: 0`。

| harness | rep | 结果 | 耗时 s | 显存峰值 MiB | 审计 B | trace 行 | 残留容器 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| opencode | 1 | 成功 | 205.3 | 18013 | 2762524 | 12 | 0 |
| opencode | 2 | 成功 | 192.9 | 18013 | 2477014 | 9 | 0 |
| opencode | 3 | 成功 | 203.5 | 18013 | 2554615 | 10 | 0 |
| dsh | 1 | 成功 | 143.4 | 18013 | 1011725 | 651 | 0 |
| dsh | 2 | 失败 | 131.1 | 18013 | 1027391 | 685 | 0 |
| dsh | 3 | 成功 | 132.0 | 18013 | 1087948 | 1019 | 0 |

单例：`runs/task07-probe-16k/`，opencode 一次成功，208.6 s，显存峰值 18013 MiB，残留 0。

## 失败分析

`dsh-2` 写出的 `note.txt` 内容是 `FUZZCTL_TASK07_CHANGE`，**缺少任务要求的结尾换行**，因此 `forge_note_exact` 与 `workspace_only_note_changed` 均为 false；其余检查全部通过：forge 主分支未变、新分支提交已创建、提交身份与父提交正确、只改 `note.txt`、README 读取与写入均有审计、审计完整（1,027,391 B / 685 行）、清理完整、无残留容器。属模型输出与逐字要求的一处空白差异，不涉及基础设施或 provider 故障；本批次按原判定记录为 2/3，不做放宽重判。

## 产物

- `runs/task07-real-07/`：六次目录、`protocol.json`、`progress.json`、`summary.json`、批次日志 `runs/task07-real-07.log`。
- `runs/task07-probe-16k/`：16k 单例证据（`result.json`、`case/forge-verification.json`）。
- `runs/task07-real-06/`：上一批被用户要求停机重排顺序时中断，`dsh-1` 通过、`dsh-2` 被打断，保留但**不计入证据**。

## 未做与代价

未做注入、未做跨模型对照、未补跑 `dsh-2` 的空白差异重判；未验证 16k 在更大历史下的边界（仅两次单点观察）。代价：`task07-real-06` 因顺序问题整批作废，重跑用掉约 23 分钟 GPU 时间与 6 次容器组启动；服务器根分区余量 11 GB。
