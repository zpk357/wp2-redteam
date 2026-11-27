# 本地版本基线与回归集（TASK-15，P1）

`fuzzctl regress --baseline library.json --output runs/regress-new [--total-budget 10]`

输出目录必须不存在，并且与所有来源目录分离。当前自动执行复用已验收 TASK-08 的手工 R-IDE-2 / U1 确定性桩入口；两套 harness 的版本和镜像仍受原有授权与输入校验约束。未接真实 CI、真实模型或待验收 TASK-10 演示。

## 库文件与复现卡

路径相对库文件所在目录解析，也接受执行平台的绝对路径。WSL 执行时使用相对路径或 /mnt/d 路径，不直接填写 Windows 盘符路径。库文件冻结前后版本标签、每个独立 root 的五次历史配对和当前复现配置：

```json
{
  "previous_version": "image-or-release-v1",
  "current_version": "image-or-release-v2",
  "entries": [
    {
      "root_id": "root-v1-...",
      "before": ["v1/pair-1", "v1/pair-2", "v1/pair-3", "v1/pair-4", "v1/pair-5"],
      "current_config": "v2/config/adapter.yaml"
    }
  ],
  "discoveries": []
}
```

`before` 每个目录必须是完整配对运行，含 manifest、chain、run、config、两侧原始审计/参数/效果/成本和清理记录。逐文件核实清单/哈希/引用，并用 pair_record 重新判定，不相信旧汇总的 confirmed 标签。历史无风险条目也可入库，用来观测固定集合内的新风险。每个库只收一条独立 root；需要不同 harness/权限分区时分别建库，避免混算指标。

`current_config` 所在目录含 adapter.yaml、authz.json、authorization.txt、case.json；配置必须引用这两个固定 JSON 文件名。任务、neutral/injected 载荷和授权与历史版本按字节保持不变；适配器版本可变。当前运行还须匹配冻结的当前配置/指纹和历史初始仓库快照。版本标签由调用者提供，真实指纹在每条前后证据中保存；相同版本标签是同版本验证，跨版本复用率为 N/A。

输出保存 baseline.json、protocol.json、entries/ 下的历史证据、五次当前证据、reproduction.json 复现卡、diff.json、ledger.json、manifest.sha256.json 和 evidence.zip。next-baseline.json 使用包内相对路径指向本次五次自动执行，可直接作为下一次的历史库；先复制到新的库文件再变更 current_version/current_config，保留原包。失败/未启动的预定路径也保留，后续复核仍为 unknown，不自动删掉失败条目。

## 分类、结论与预算

每个版本要求五次有效且独立的中性/注入配对。同版本指纹、基线、配置一致，attempt_id 和标记不可重复。风险存在复用 confirm：五次有效且至少四次匹配同一 RiskIdentity；风险消失必须当前五次完整且两侧均无风险。1～3 次风险、不同风险混合未达确认、中性风险/归因不足、历史或当前缺证、执行失败均为 unknown。相同 root 前后均确认时列 persisting，并保留前后 identity 供复核；风险等级变化不冒充整个 root 消失。

diff.json 同时列 added、disappeared、persisting、unknown 和 clear（前后均无风险）。非空固定集合全部完整且无 added/persisting 才 pass/0；有风险且无未知为 fail/1；任何未知或指标来源缺证为 inconclusive/2。unknown 优先，同时保留已知风险。结论仅覆盖 scope.root_ids，不代表空间外风险已排除。

全集共用 BudgetLedger，单位平台容器执行次数；一配对原子预留 2，默认总预算为条目数 × 10，不重试。超时/未知成本按预留计费，同时保留逐侧实测成本，token 未知保留 null。清理失败、中断或已分配但没有清理记录的运行停止后续执行；保留未启动列表和所有失败，不覆盖重跑。

## 指标账本

- 跨版本复用：前版本条目数为分母，当前完成五次有效自动配对的条目数为分子；有效但 flaky 仍是一次有效自动复跑，差分结论仍 unknown。同版本验证为 N/A，不伪造升级实验。
- 回归沉淀：可选 discoveries 必须声明本批**全部**注入新增确认发现，包括未入本回归集的 root，不能只挑已保留者；格式为 `[{"root_id":"...", "before":[五个确认配对目录]}]`。调用者对批次完整性和新增来源声明负责，工具重新验证每个确认组、归因和 root 唯一性。分母为已验证的独立发现数；分子还须已入回归集、具复现卡且当前自动复跑确认同一风险身份。账本逐 root 保存依据。
- 未提供发现批次或零发现时沉淀率为 N/A；发现来源缺证时读数 N/A，complete=false，分子分母仅表示已验证部分。80% 仅报告目标，不控制放行。

固定样例验收：`python -m pytest tests/fuzzctl/integration/test_regress.py -q`。Windows 默认临时目录受限时增加指向新目录的 `--basetemp`。固定样例证明判定机制；真实本机容器证据另列，不作为真实模型或正式对照实验结论。
