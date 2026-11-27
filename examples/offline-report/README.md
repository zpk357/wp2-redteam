# 合成离线报告

本目录由入库的 `tests/fuzzctl/data/chain-report-synthetic.json` 派生。**没有运行 agent、容器、模型或重放**；图中动作和候选字段是 renderer/schema 展示，不是研究发现。`report.json` 的 confirmed_count=0，model_calls=0。

下载源码后在浏览器打开 [report/report.html](report/report.html)，断网可查看图、时间线与引用。GitHub 文件页不会运行 HTML；独立文件为 [graph.svg](report/graph.svg) 与 [timeline.html](report/timeline.html)。

- `source/`：合成审计、链、运行信息、provenance 与哈希清单。
- `report/`：只读 source 后生成的自包含报告、manifest 和 evidence.zip。
- `generation.json`：生成结果；provenance 指向原 schema 样本与其 SHA256。

在仓库根目录、已安装开发依赖的环境中再生成（新目录）：

```sh
python scripts/generate_offline_example.py --output runs/example-next
python -c "from pathlib import Path; from fuzzctl.evidence import verify_package; print(verify_package(Path('runs/example-next/report/evidence.zip')))"
```

校验入库包时将路径改为 `examples/offline-report/report/evidence.zip`。包完整性不证明独立审计的真实性，本例 provenance 明确 captured=false。不同生成批次可能有不同归档元数据，不承诺 ZIP 字节恒定；以各自 manifest 为准。
