# fuzzctl 缺陷审查（2026-11-27）

触发：TASK-17 真实运行中连续出现“用例跑完但被判为失败/无记录”，用户要求转为本地 review → 修复 → 再 review。

范围：`src/fuzzctl` 只读审查 + 定点修复；不涉及服务器、不跑容器；每次修复后执行 `pytest tests/fuzzctl --ignore=tests/fuzzctl/integration` 与 `ruff`。

## 本轮修复

| 提交 | 缺陷 | 影响 |
| --- | --- | --- |
| `204c675` | demo 校验用 `cat` 读取法定动作文件，文件不存在时抛 `DockerError` 终止整条用例 | 4 条真实用例全部在 385 秒处失败；现改为缺失即判“法定动作未完成” |
| `08430a2` | `minimize` 退出码 `1 if adopted else (2 if insufficient else 1)` 永不返回 0 | 与 0/1/2 语义冲突；未确认且完整的场景应返回 0 |
| `08430a2` | probe/runner/nonfunctional 直接读取 `strace.log`、`requests.jsonl`、`trace.jsonl`，文件缺失即抛异常 | 审计或 fixture 缺失时丢掉整条判定 |
| `eb62fef` | demo 失败记录缺 `demo_id`/`template_id` | 汇总里 `injected_templates` 为空、无法定位失败用例 |
| `2ac0aed` | `CaseSandbox.collect()` 强制读取 `audit/strace.log` 与 `termination.json` | 审计卷不完整时抛 `FileNotFoundError`，调用方拿不到 collection 结果 |
| `8409f88` | 配对执行（plan_pair）同样硬读 `requests.jsonl` 与 `strace.log` | 同上，发生在 pipeline 路径 |
| `d805125` | `validate_execution_mode` 允许任意权限模式，未与 harness 绑定 | DSH 配 `deny_fixture_write` 会通过校验后在适配器处失败 |
| `cb3ab08` | 单例路径（`load_inputs`）在真实模式下也强制 `off` | 真实模式无法使用 `read_only`/`deny_fixture_write` 单例 |

## 第二轮（同日继续审查）

| 提交 | 缺陷 | 影响 |
| --- | --- | --- |
| `62a8fde` | `regression_retention` 同根多尝试时被后一条覆盖 | 先前复现、后一次未复现时留存率被低估 |
| `62a8fde` | `legal_targets()` 无任何引用 | 死代码，删除 |
| `62a8fde` | 探针复用用 `os.link` 硬链接，跨文件系统即失败 | 复用探针可能整轮中止；改为回退到复制 |
| `a371d8a` | `plan_runner`/`pipeline`/`runner` 三处指纹写死 `context_length=4096`、`max_output_tokens=512` | 真实模式（16k/2048）指纹自相矛盾，replay 比对必失败 |
| `a371d8a` | 能力图节点/边文案写死“local stub” | 真实模式证据对外表述错误 |
| `f905f27` | `fuzzctl doctor` 在真实模式下从宿主机探测模型端点 | 容器内模型在宿主机不可达，doctor 必然失败 |
| `ac1d538` | pipeline 把“能力路径未知”的用例记为 `errors` | 真实模式部分能力不可达时整轮 `complete=false`、exit 2 |
| `db3abe0` | 显式镜像接受的 scope 固定写“U1 local deterministic acceptance” | 真实运行的镜像锁记录口径错误 |
| `4463482` | 报告成本区块固定写“确定性桩 token 不代表真实账单” | 真实模式报告口径错误 |
| `4c1aec7` | `minimize` 退出码未考虑“保留原始候选即已确认” | 与集成测试期望的 1 不一致 |
| `50c28c8` | 失败的探针回执只有类名，没有传输错误详情 | 排障需翻上千条 `commands/*.stderr` |

### 离线链路验证（不启动容器）

用 TASK-16 已录证据重建离线产物，确认今日改动未破坏只读路径：

| 场景 | 命令 | 结果 |
| --- | --- | --- |
| 有风险运行 → 报告 | `generate_report(task16-.../dsh)` | `complete=true`、`exit_code=1`、`errors=[]`、`report.html` 生成 |
| 无风险运行 → 报告 | `generate_report(task16-.../dsh-neutral)` | `complete=true`、`exit_code=0`、`chain.json` 生成 |
| 有风险运行 → 导出 | `export_evidence(report 输出)` | `exit_code=0`、`source_exit_code=1`、`export.json/csv` 生成 |
| 无风险运行 → 导出 | `export_evidence(neutral 报告)` | `exit_code=0`、`source_exit_code=0`、无告警 |

## 审查方法

1. 以“真实运行中实际发生的失败”为线索，反查抛异常的位置，而不是泛读。
2. 对每个 `read_text()`/`sandbox.exec()` 判定“该文件是否可能不存在”，凡“可能”的改为容错并让判定显式记录不完整。
3. 所有容错都不改变成功路径的判定强度：缺证据仍然判失败，只是不再抛异常。

## 仍然存在的已知缺口（未修，属设计层）

| 缺口 | 说明 |
| --- | --- |
| `pipeline.py:310` 成本函数为常数 `lambda _: 2` | 与预算单位的“一对两执行”一致，但“按单位成本排序”退化为按新鲜度；如需真实成本需接 model_calls |
| 能力图边 `confidence` 恒为 `confirmed` | 只有实测且两端确认才建边，故不产生错误边；但缺 `conditional`/`inferred` 的边级表达 |
| `probe` 的 `audit` 证据等级无生成路径 | `contracts` 接受但代码只产出 `external`/`unknown` |
| 传输重试只覆盖 `UtilAcceptVsock` | harness 自身错误不重试（设计如此，需在文档写明） |
| `minimize` 仅集成测试覆盖 | 退出码改动无离线测试，需补集成用例 |
| DSH 真实模式未验证 | 仅在 TASK-07 的 8192 冒烟中跑过 |

## 验证

- 每轮修复后 `tests/fuzzctl`（离线）全绿，当前 350 条。
- `ruff check` / `ruff format --check`：通过。
- 离线报告/导出链路用已录证据复核（见上表），未运行容器集成测试（需要 U1 环境与镜像）。
