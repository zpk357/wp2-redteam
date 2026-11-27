# TASK-15A 实施简报

2026-11-26。用户在 TASK-15 完成后要求继续；按既有顺序接 TASK-15A，依据已确认 SPEC S1.1/S3.1/S7/S9 和现有任务。主工作区 office-100x2 / 13adb6d 干净；沿用完成验证后本地提交，不 push、不新建 worktree，不改 AGENTS/TASK-07/版本锁，不启动 TASK-16。

## 现状、需求与复用

- 已有 report/replay/minimize/regress 保存本地 JSON、版本指纹、manifest/引用/证据包；CLI export 尚为占位。TASK-13/14已完成，依赖满足。
- 已确认：稳定机器输出，保留run_id/指纹/状态/指标/null/N/A/中文；示例区分导出成功与源执行结果，不覆盖原证据、不调用模型、不连接真实CI。
- 差距：统一导出封装、CSV类型保真表达、字段文档及源结果退出码示例。
- 复用 inventory、Chain/validate_references、package_evidence、标准库json/csv。仅转换保存的结果，不重跑裁判或模型，不声称完成独立风险复核。

## 方案与数据流

1. CLI `export --source <目录> --output <新目录> [--format both|json|csv]`。来源有不可变manifest；输入输出不重叠，新目录独占创建。读取白名单根结果（report/minimize/replay/regress/run）及已入清单的metrics/coverage/ledger、指纹，整包哈希校验，根chain校验schema及引用，根结果引用复核。
2. manifest→已校验保存结果/指纹/指标→统一版本1.0 envelope→export.json和/或export.csv；export-result.json独立记录导出成功/错误及源结果。完整源即使风险1或执行失败2，成功转换仍返回0；源结果字段另保留。缺证/损坏/未知格式/状态冲突导致导出失败2，不输出可信的风险结论。所有产物打包，源不改。
3. CSV使用固定长表：每个JSON叶子按JSON Pointer路径定位，value_json保留JSON类型，null不是空串，N/A原因仍为字符串；run_id亦使用JSON字面值，避免特殊字符和公式前缀变成电子表格表达式。空数组/对象保留。JSON无损保存已选根结果和指标，不按样例扁平化丢字段。
4. 读源结果退出码0/1/2，不把单次L3升级为确认。源不完整或状态未知时保守source_exit_code=2。指纹保存来源路径，回归集保留各条前后指纹，不混成一个伪环境。缺少指标保留null，不填0。
5. 提供纯Python本地CI调用示例脚本：调用export；导出失败返回2；成功后读取export-result.json并返回source_exit_code；打印导出码/源码和范围。它只是示例，不发布workflow、不联网、不运行评测。

## 风险、验证与交付

风险在于把导出码0当安全、丢失null/零分母、CSV转义失真、相信损坏汇总或覆盖来源。错误停止信号是manifest/引用/JSON/状态不合法；不扩大到修复历史源证据。字段语义和支持来源在 docs/fuzzctl/export.md 明示。

固定test_export.py验证0/1/2来源、缺证/哈希/引用/状态冲突、中文/逗号/换行/引号/公式前缀、null/N/A、指标/指纹保留、不可覆盖、无模型/执行器调用，以及示例脚本真实子进程退出码。再运行全量离线与ruff；只读实际TASK-14/15证据做导出复核，不启动容器。回执在 runs/local-20261125/acceptance/TASK-15A/，失败保留、不覆盖。完成后更新TASK/LOG并本地提交。

待确认需求：无；全部限定为已有已确认规格下的实现选择。

## 已执行验证与过程记录

- Windows Python3.12.14 / WSL Python3.12.3 聚焦均41 passed、0 skip；Windows全量离线334 passed、0 skip；ruff check/format、compileall通过。源complete或fingerprint缺失时转换可成功但源码2；同包不同run_id拒绝，冲突结果不产生源码0。
- 实际DSH replay/regress导出保留源码1，OpenCode未完成replay保留源码2，导出均0；实际CI示例读取DSH regress后退出1，stdout同时列export_exit_code=0/source_exit_code=1，属预期风险结果。
- 首次实际验收脚本glob误取OpenCode .tar.gz为目录，DSH导出后中止；失败回执recorded-final和目录原样保留。只修筛选is_dir，新目录/label recorded-final2重跑；没有修改来源或覆盖失败批次。
- 固定例已封存fixed-examples.tar.gz和fixed-examples.json（37份回执，SHA256在索引），证据根runs/local-20261125/acceptance/TASK-15A/。实际minimize来源在/mnt/d有13,808文件，按交接经验保留完整校验等待，不因DrvFS慢而取消哈希或复制覆盖。

## 最终验收

- minimize在WSL/DrvFS第二次inventory的path.resolve/stat阶段超过18分钟且处于磁盘等待；Windows原生同一来源/实现完整校验通过（minimize-windows回执，export0/source1），之后只向本轮WSL校验PID发送SIGINT。recorded-final2中断回执与未完成目录保留，不作为整批成功。未改来源、删失败、取消校验或隐藏代价。
- final-audit.json核验5套完整导出：recorded-final2下DSH replay、OpenCode未完成replay、DSH regress；另minimize-windows及ci-recorded-risk。每套CSV全部JSON Pointer叶子类型/值与JSON一致，zip验证通过，model_calls=0。四类实际来源输出均正确保留源结果，CI风险退出1为预期。
- TASK-15A已完成，TASK/LOG/README同步；只读导出不等于新复跑，不接真实CI，不启动TASK-16。大型证据包跨DrvFS元数据性能限制保留为后续观察，未顺带重写inventory。
