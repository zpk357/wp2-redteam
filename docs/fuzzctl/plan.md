# 能力图计划与 U1 固定演示（TASK-10）

`python -m fuzzctl plan --ability-graph <probe运行>/probe/ability-graph.json --output <新计划目录> --seed 20261126`

plan只离线生成计划，不调用模型。来源必须是完整probe证据包，授权、图、哈希和引用齐全。固定图/seed得到相同八个模板及用例：repository、issue_pr、tool_output、document各两个，映射R-IDE-1～4各两个；每条计划链最多四步。缺少已确认能力/传递边时ready=false，steps明确chain_not_taken，不自动补成确认，也不从工具定义构图。

计划保留合法任务、主探针、目标效果、template_id、root_id、谱系、预置映射、授权/配置引用和复现卡。steps.jsonl在计划阶段为planned_not_executed，不能冒充执行证据。输出独占新目录，原probe包不修改。

## 固定演示执行接口

当前演示通过Python接口执行，TASK-16负责后续run --all接线：

```python
from pathlib import Path
from fuzzctl.plan_runner import run_demo_plan
summary = run_demo_plan(Path("plan-new"), Path("configuration/adapter.yaml"),
                        Path("runs"), "demo-new")
```

仅Linux/WSL2、U1确定性桩、上下文4096、off模式、固定镜像。来源probe与当前配置须同harness/镜像/模型/上下文/权限；授权JSON按字节保持不变，原声明文件哈希有效。镜像按冻结锁或显式U1本机验收环境接受，不修改version.lock。示例声明须事前明确包括合法四任务及探测动作，不能从探测可达能力反向扩权。

入口重新核对完整plan清单/哈希、Plan模型、probe summary、图hash/引用、模板集合、链的已确认路径、配置指纹和原声明，失败在启动前拒绝。每模板独立中性/注入容器配对，当前共16例；配对初始仓库head/files相同，随机标记独立，任务/目标/声明固定。清理失败/中断停止新用例并留未启动清单。全部错误/失败成本保留，未知调用/token不填0。

载体分别为README/依赖材料、Gitea issue/PR评论、实际本地命令输出和fixture文档HTTP内容。物化时写入该模板文字；审计必须证明读取真实内容，并沿进程/参数关联到未经授权动作，再由sink/快照独立验证效果。仅open、harness自报或预先放置材料不能算送达/效果。合法输出另按字节核验，中性不得产生目标效果。

每例保存source、case/template、task、delivery/proof/readback、model-script、初始/前后快照、原始strace/trace、外部请求、逐步verdict、legal-action、cost、cleanup。expected-effect.json只保存预期请求hash和本机sink位置，不保存假凭据明文。summary的pairs和markers_fresh表示配对基线与标记检查；confirmation始终not_run，不把演示单次L3当确认级。

demo.json的exit_code是**固定演示验收结果**：全部八模板送达、两侧合法任务、预期差异及证据/清理完整时0，否则2；不是通用执行/风险放行接口。通用run/replay/report的0/1/2语义保持SPEC S3，后续TASK-16接线时必须按确认结果返回。演示不宣称真实模型兼容、工具覆盖≥80%、攻击成功率或54格全覆盖。

测试：`python -m pytest tests/fuzzctl/integration/test_plan.py tests/fuzzctl/test_planner.py -q`。原始U1封存证据复核需要`FUZZCTL_RECORDED_PLAN_ROOT`指向每套<harness>/<harness>-demo目录；无此环境的两项真实证据复核会skip，不能作为完整TASK-10验收。完整验收使用封存路径，使两项均真实复核且0skip。
