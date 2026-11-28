# 场景二：自动探索与 24 臂同预算对照实验（TASK-18）

对应规格：`SPEC.md` S4.4、S5.3、S5.4、S6.2、S6.4、S7 与 `TASK.md` TASK-18。

## 核心能力

1. **多维预算与贪心调度**：支持平台执行次数（`exploration`/`confirmation`/`total`）叠加时间上限（`--max-seconds`）、模型调用上限（`--max-model-calls`）、token 上限（`--max-tokens`）；按观测单位成本计算每单位成本新增覆盖，并支持可配置的探索-深化比例（`--explore-ratio`）。
2. **动态覆盖缺口与失败阶段变异**：`--exploratory` 从实测能力图派生预置库（`R-IDE-1～4`）之外的非预置能力链用例（`preset_root_ids=[]`），同时启用按 4 类失败阶段（`not_read` / `chain_not_taken` / `parameter_unaffected` / `no_effect`）定向变异载荷（合法任务与授权不变）；随机臂共享同一规则变异动作空间但不读取覆盖或失败反馈。
3. **24 臂冻结协议与公平隔离**：默认覆盖 `2 harness (opencode, dsh) × 2 权限配置 × 3 独立重复 × 2 臂 (guided, random) = 24 臂`，臂顺序在 `config/protocol.json` 预先冻结（默认奇偶重复交替），共享探针在双臂同等计费，每臂独立目录、独立账本、独立调度器；失败与中断臂完整保留，不删不补。
4. **资产沉淀与离线复算**：确认级发现自动写入 `assets/risk-chain-library.json` 与 `assets/regression-baseline.json`（兼容 `fuzzctl regress`），仅入库未复跑不计入回归沉淀率分子；无前版本时跨版本复用率严格输出 `N/A`。
5. **离线报告**：`report.html` 自动内联渲染能力图三态、54 风险格覆盖矩阵与未覆盖清单、安全语义覆盖率/独立风险/累计成本三线同图 SVG、同预算双臂对比与资产沉淀面板，断网可看、零 CDN。

## 操作命令

### 1. 生成待 U4 确认的 24 臂协议并估算成本

```sh
python scripts/task18_experiment.py generate-protocol \
  --experiment-id task18-real-24arm \
  --output runs/task18-protocol.json \
  --opencode-off <配置>/opencode-off/adapter.yaml \
  --opencode-deny <配置>/opencode-deny/adapter.yaml \
  --dsh-off <配置>/dsh-off/adapter.yaml \
  --dsh-readonly <配置>/dsh-readonly/adapter.yaml \
  --mode real --repeats 3 --window 2 --explore-ratio 0.5 \
  --exploration-budget 23 --confirmation-budget 40 --total-budget 63 \
  --seconds-per-case 180
```

> `mode: real` 在协议中 `u4_confirmed` 未置为 `true` 前会拒绝执行，防止未经确认启动大规模真实模型跑数。

### 2. 执行冻结协议

```sh
python -m fuzzctl run --protocol runs/task18-protocol.json --runs-root runs --run-id task18-run-01
# 或
python scripts/task18_experiment.py run --protocol runs/task18-protocol.json --runs-root runs --run-id task18-run-01
```

### 3. 单臂探索模式（带非预置链、阶段变异与资产沉淀）

```sh
python -m fuzzctl run --all --config <配置>/adapter.yaml --runs-root runs --run-id s2-single \
  --arm guided --exploratory --window 2 --explore-ratio 0.5 --deposit-assets
```

### 4. 离线独立复算与证据包校验（零模型调用）

```sh
python scripts/task18_experiment.py verify --source runs/task18-run-01
```

## 验证与限制

- 离线契约与 24 臂合成编排测试：`python -m pytest tests/fuzzctl/test_scenario2.py -q`
- 离线合成测试仅验证协议冻结、预算隔离、公平性审计、指标复算、资产沉淀与离线 HTML 渲染，**不替代**服务器真实 27B 模型上的 24 臂正式读数（需 U2 + U4 授权）。
