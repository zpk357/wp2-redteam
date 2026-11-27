# 离线报告

```text
fuzzctl report --source runs/<original-run> --runs-root runs --run-id <new-report-id>
```

`--source` 指向含 `chain.json`、`run.json` 和 `manifest.sha256.json` 的原始证据目录。
命令创建新目录，按源清单复制证据，核对哈希和引用后生成 `report.html`、`report.json`、
新的 `manifest.sha256.json` 与 `evidence.zip`。来源不修改；重复输出ID被拒绝。
当前从源码checkout运行，Windows跨worktree共用venv时显式设置本worktree的 `PYTHONPATH`，
避免误用另一个checkout的editable安装。report不启动Docker或模型，断网可执行。

HTML内联CSS、SVG、时间线、筛选逻辑和引用片段，无字体/CDN/脚本外链。
点击结论跳到finding，点击图节点定位字段和证据；点击证据引用显示保存的行或唯一record_id，
可以下载包内原始文件。页面不会把证据中的HTML或URL作为脚本/资源加载。
参数高亮以解码Unicode码点的半开区间计算，保留原值与引用；emoji不按UTF-16或字节拆分。

报告分开显示确认结论、未重放候选、不稳定、确认未完成和缺证项。
环节confirmed不等于整条风险确认。确认级必须满足Chain/ReplayDiff约束、五个不同证据定位和
完整引用；不明的内容送达、缺工具审计、对象/效果错配、缺边、错误哈希或定位失败不能绕过。
record_id必须在引用JSON/JSONL中唯一定位（id/record_id/event_id/evidence_id）；其他文本用行号。

源清单/文件/链/运行状态不完整时退出2，原始声明移到 `report-origin/unverified-chain.json`，
HTML将对应关联画为inferred，保留缺项和观察内容，确认计数为0。源完整且有确认级风险退出1，
完整但无确认级风险退出0。0不表示安全；单次L3仍显示候选、未重放、repro_rate=null。
保存的实际成本单列；缺token用量显示None/unknown，不按零计，也不以预算上限替代。

`verify_package(Path('.../evidence.zip'))` 校验完整成员清单、SHA256、Chain schema及全部链引用。
它核对的是包完整性，不提供签名，也不能替代对原始审计、五次配对运行和来源可信性的独立复核。
真实模型的20条判定/10条确认追溯及独立工具覆盖仍需专项验收；合成schema反例不算真实样本。

加 `--standalone` 同时输出 TASK-13A 的 P1 `graph.svg` 和 `timeline.html`，
以相同节点ID/边/颜色和inferred虚线生成，报告JSON与包清单单列P1。
SVG可独立查看并链接同包报告节点；时间线包含类型过滤、节点字段与嵌入证据片段，
可下载包内原始材料，不依赖完整报告页面的运行时或外部资源。
