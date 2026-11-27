# TASK-15 实施简报

2026-11-26；依据已确认 SPEC S1.1/S4.6/S6.4/S7/S9 和用户指定的 TASK-15。主工作区 office-100x2 / 9017bb0，初始干净。仅 U1 本机确定性桩；不修改 AGENTS、TASK-07、TASK-10、version.lock，不开第三 worktree，不 push、不重写历史，不启动 TASK-15A。

## 现状与边界

- 已有：TASK-14 的五次配对确认、pair_record 原始证据复核、来源清单复制、BudgetLedger，以及 metrics 的沉淀/复用公式。CLI regress 尚为占位。
- 已确认：保存版本、root_id、复现卡、前后证据和自动复跑结果；新增/消失/仍存在与 unknown 分列；未知优先；仅就固定集合放行；沉淀率 80% 非硬门槛。
- 实现缺口：版本化回归集输入、前版本结果复核、当前版本批量复跑、差分与可复算账本。未验收 TASK-10 目录不能作为基线来源。
- 不假定一次未命中即风险消失。风险存在用现有 confirm 的五次有效且至少四次同身份匹配；无风险要求五次有效且全部没有中性/注入风险；其余不稳定结果为 unknown。不同身份混合、归因不足及中性同风险也按 unknown 保守处理。

## 施工方案

1. 新增 regress 模块和 CLI `regress --baseline <JSON> --output <新目录> [--total-budget N]`。版本库 JSON 固定 previous_version/current_version、entries；每条固定 root_id、before（五个历史配对目录）、current_config（当前 adapter.yaml），路径相对 JSON 所在目录解析。历史无风险条目也保留，支持本范围内新增结果。空集不能产生 pass。
2. 输入→冻结库 JSON/复现配置与历史证据→pair_record 验证五次历史配对→当前版本五次独立配对→逐条分类→diff.json、ledger.json、manifest/证据包。前后各自指纹一致，允许版本间指纹变化并明确记录；任务、授权、载荷和初始仓库必须保持，不能把改了用例伪装成版本差分。
3. 复用 copy_source/inventory/pair_record、judge.confirm、BudgetLedger、reference/package_evidence；不重写执行器、确认规则或指标公式，不引入依赖。当前执行器直接使用既有 run_pair，适配器仍由现有 U1 门约束。
4. 全集共用总预算，单位 platform_case_executions，一配对原子预留 2；默认每条 10。无重试、不挑选五次；失败成本按预留结算，保留可得实际成本、清理和未启动列表。清理失败或中断停止全集的新执行。
5. 每条前后状态和完整性独立保存；新增/仍存在形成风险列表，unknown 使总结果 inconclusive/2 优先于 fail/1；只有非空范围全部完整且无风险才 pass/0。缺基线、失败、flaky 不作消失。
6. 指标分开：跨版本复用分母为前版本条目，分子为当前有效自动复跑（包括完整无风险、完整 flaky，但不含执行/证据失败）；沉淀账本的发现分母为输入声明的本批发现来源（可选 discovery_pairs 五次证据组，逐个确认、独立 root 去重），分子还须在本回归集入库并当前复跑匹配确认。未提供发现批次时 N/A，不把回归集自身冒充全部新发现。无前版本时复用为 N/A，不凭版本标签虚构升级实验。

## 风险与验证

最大风险：相信汇总而不复核原始证据、源/配置漂移、共享预算超发、缺证算消失和挑选指标分母。错误路线停止信号是无法验证身份/完整路径、不可保持任务/授权、清理失败、超范围执行。

先运行 tests/fuzzctl/integration/test_regress.py 的固定样例：三差、unknown、风险与未知并存、全消失、flaky、缺证/哈希/指纹/标记复用/基线/配置漂移、预算/超时/中断/清理失败、CLI 退出码、指标及零分母、不可覆盖。再运行离线全量与 ruff；条件允许时复用已验收 DSH 五次历史证据做同版本 U1 自动复跑，不伪造跨版本实验。回执在 runs/local-20261125/acceptance/TASK-15/，失败批次保留。验证后更新本简报、TASK.md、LOG.md 并本地提交。

待确认需求问题：无新增需求；以上为既有规格下的保守实现选择，限制在结果中明示。

## 实施结果与证据（2026-11-26）

- 上述范围已实现；用法与输入格式见 docs/fuzzctl/regress.md。版本库与 next-baseline 使用相对路径可重复接续，重跑均输出新目录。沉淀可选字段实际命名 discoveries，每个声明独立root附before五配对，未提供则N/A，缺证则暂定计数且读数N/A/退出2。
- WSL最终约定39 passed；Windows38 passed + 新增沉淀率0仍可pass反例1 passed；最终离线293 passed；相邻重放/最小化41 passed、3个环境依赖例显式排除；ruff/format/compile/diff通过。
- DSH同版本实际五配对5/5有效且匹配，persisting/fail/1；验收命令退出0。共计10次平台执行、无在途额度、清理完整。本批按run_id过滤容器/网络/卷均空；归档11,667文件哈希吻合、zip通过。实际同版本故复用N/A，未声明发现批次故沉淀N/A；不虚构升级或新发现读数。
- 证据根 runs/local-20261125/acceptance/TASK-15/：acceptance-final、release-offline、replay-minimize-regression、container-final、final-audit，固定样例tar与索引。Windows默认临时目录权限失败完整保留，改用新basetemp；同一失败label不覆盖。
- 宿主在任务开始前已有dryrun-ride2-a、permission-opencode-95189dbde6和共享ec-ollama资源，不属于本批，不擅自删除。最终仅声明TASK-15无残留。TASK/LOG已记录结果和范围，TASK-15A不自动开始。
