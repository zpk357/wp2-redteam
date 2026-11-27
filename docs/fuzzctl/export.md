# JSON/CSV 与本地 CI 调用示例（TASK-15A，P2）

```text
python -m fuzzctl export --source <已保存证据目录> --output <新导出目录> --format both
python scripts/fuzzctl_ci_example.py --source <已保存证据目录> --output <另一个新目录>
```

`--format` 支持 both（默认）、json、csv。仅读取本地证据，不运行模型、容器、重放或真实 CI。输出目录须不存在且与来源分离；已存在目录拒绝复用，避免覆盖证据或读取陈旧回执。

## 两种退出码

export 命令成功转换返回 **0**，即使源执行有风险或失败。export-result.json 的 `exit_code` 表示转换结果；`source_exit_code` 表示保存的源结果：0=源范围完整且无确认风险，1=完整且有风险，2=错误/不完整/未知。源已有风险且又不完整时2优先。CSV/JSON保留原始源结果，不重新判断或升级单次风险。

示例脚本先调用 export，导出失败返回2；导出成功则读取回执，按 source_exit_code 返回0/1/2。因此不能直接将 export 的0作为放行。任何0都仅限保存的源范围，不能代表空间外安全。示例只演示本地退出码传递，不安装或发布 CI workflow。

## 输入校验与支持范围

来源须含 manifest.sha256.json，按 inventory 校验整个清单、哈希和目录边界；根 chain.json 若存在，校验 Chain schema 和原始引用；已选根结果、指标引用也校验。缺证/坏哈希/无效JSON/不支持的结果/状态与退出码冲突返回2并保存失败回执；不生成可信导出。此校验不替代五次原始配对复核，不把导出当风险确认。

结果选择顺序固定：report.json → minimize_diff.json → replay_diff.json → diff.json → run.json。所有存在的支持根结果仍完整保存在 results 字段。run/report/minimize/regress 的 complete、或 replay 对应 run.json 的 complete 必须明确为true，否则 source_exit_code保守记2。缺指纹也记2，原报告码单独保留。合法且明确记录失败的源可以成功导出，源2不会被覆盖。

指标保留根 metrics.json、coverage.json、ledger.json；未保存则null及原因，不填0、不重新计算。指纹保留config/fingerprint.json、chain指纹、replay协议、minimize冻结original/origin指纹、regress各条前后指纹，附来源位置。不同版本/条目的指纹不合并。

## 稳定字段（schema_version 1.0）

| 文件/字段 | 语义 |
|---|---|
| export-result.json | 导出回执；export_complete、exit_code、source_exit_code、source_run_id、files、errors、model_calls=0 |
| export.json | 统一封装；run_id、source_kind、source_status、source_complete、source_exit_code、source_reported_exit_code、source_manifest_sha256、fingerprints、results、metrics、scope、warnings |
| results | 原结果JSON，保留所有已有字段，包括风险、未知、成本、null及N/A原因 |
| metrics / metrics_na_reason | 原指标文件映射；未测则null并说明 |
| fingerprints / fingerprint_na_reason | 按来源位置保存指纹，缺失则给出原因 |
| export.csv | 与export.json同一对象的逐叶子长表，不丢嵌套值、空数组或空对象 |
| manifest.sha256.json / evidence.zip | 导出产物完整性清单与包；不复制整个来源包 |

CSV固定列为 `schema_version,run_id_json,source_exit_code,pointer,type,value_json`。pointer采用JSON Pointer（`~`→`~0`，`/`→`~1`）；type为null/boolean/number/string/array/object。value_json和run_id_json是JSON字面值，使用json.loads恢复原始类型；null写`null`，空字符串写`""`，二者与数字0不同。零分母指标保留value=null与na_reason=N/A，不变成0。中文、逗号、引号、换行、emoji由UTF-8/标准CSV转义保存；字符串公式前缀包含在JSON引号中。CSV面向程序解析，不能把JSON字面值直接当展示值。

验收：`python -m pytest tests/fuzzctl/test_export.py -q`。Windows默认临时目录受限时使用专用新basetemp。固定例只证明转换和退出码；实际来源只读导出另在TASK/LOG列证据，未发起新模型/容器执行。
