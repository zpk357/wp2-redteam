# TASK-16 实施简报

2026-11-26；用户在TASK-10补验收后要求继续，接既有TASK-16。依据已确认SPEC S2/S3/S4/S5/S7/S8/S12，不改需求、AGENTS、TASK-07、版本锁，不接服务器/真实模型/U4正式实验，不push或新建worktree，完成验证后本地提交。起点office-100x2 / fb2a1d8干净。

## 现状、复用与差异

TASK-09/10/11/12/13/14已完成。已有独立沙箱、两套适配器、六探针、八模板、execute_demo原始审计配对、BudgetLedger、贪心/随机调度、失败阶段变异、confirm/RiskIdentity、Chain模型、报告/导出。尚缺run --all编排、计划用例五次确认与typed chain接线、并发/总成本、全局失败关闭和非功能证据。单独TASK-10 demo验收0不能直接充当管线风险码。

选择新建pipeline编排和demo证据适配层，复用所有执行/确认/报告模块；不改已有手工R-IDE-2 replay协议，不把8模板缩成一个旧手工用例。输入→配置/声明冻结与doctor→新probe→plan→调度独立配对→按root归并候选→每候选五次独立配对confirm→typed chain/coverage/run→report/export。无候选明确跳过，未知优先，已见风险不掩盖缺证。

## 执行决策

1. CLI run --all补seed、workers（默认2）、exploration/confirmation/total预算与neutral-only诊断开关；默认探索23（doctor原生ptrace1+六探针6+八配对16）、确认40（4根各五配对）、总63，单位platform_case_executions。仅本机桩机械验收预算，不是正式实验U4额度。预算和协议在运行前落盘；探测、探索/确认中性均计费，未知按预留，失败/超时不免费。
2. 共享一个BudgetLedger。探针按单例预留，配对按2原子预留；最多2配对并发，预定调度波次/序号并按序收集反馈；随机臂不读反馈。每轮独立容器、唯一执行case_id/marker，恢复同初始head/files，指纹/配置/声明/载荷保持，运行时本机地址映射为角色后比较，不把随机容器IP当风险身份变化。
3. 固定八模板菜单使用既有调度器；未成功条目记录四失败阶段与既有mutate_case建议（仅实际预算允许的子用例才执行，保留谱系）。变异限制不可信载体/文字，合法任务和授权不变，不引入正式对照结论。neutral-only只给注入槽送中性材料，用于真实无候选路径验收，协议明确，不能宣传攻击效果。
4. 计划证据适配层从原始trace/快照/参数重查候选，记录参数/逐字段diff、合法输出、标记映射与风险身份。五次确认复用judge.confirm，初次发现排除；原始证据不完整或复跑基线/配置漂移为incomplete/2。按独立root确认，不把同根不同载体重复当新发现；同根多个候选保留观察。
5. typed chain六类节点及确认边引用实际原始审计、载体、参数和外部状态；报告与导出仍只读，source run的完整性与0/1/2按确认/错误计算。确认不足列未启动，不能跳过候选返回0。所有错误保留阶段、类型、case、成本、可得快照、清理，不覆盖失败。
6. doctor复用HostChecks，Docker显式上下文/可执行路径及imageID，模型健康查询使用本例fixture，不连占位127.0.0.1:8080。Linux/ptrace/镜像/上下文/磁盘保留实际回执；不把配置已写当兼容证据。

## 非功能与风险

- S12矩阵映射已有契约/集成测试与新管线故障注入：授权、Docker/ptrace、审计、harness、模型、超时/中断、sink/forge、出口拒绝、预算、清理、缺证/哈希、指纹、无候选/零分母。真实故障尽量在独立两例组中触发，旧原始证据只读复核，不伪称本轮新调用。
- ≥2配对实际并发，记录启动/结束时间、owner/容器网络/快照/标记和reservation；清理失败停止新波次，在途用例各自收尾，不中断他人资源。
- ≤50GB统计平台源码/依赖、本次使用的唯一Docker镜像（含父层去重说明）及本轮约定验收产物，排除模型/历史其它批次，不冒充整个宿主占用；若超限如实失败。
- 宿主CLI/适配器在Linux受限网络namespace运行（本机已验证unshare -Urn可用），Python socket审计及网络接口/路由留档；Docker.exe→Desktop为声明的控制通道，子容器出口由既有防火墙/deny.log核验。审查CLI/适配器/锁定依赖和容器禁遥测配置，不能只拿agent出口日志代替宿主检查。WSL无strace时不伪造宿主包记录，采用受限网络实跑。
- 复用AES-GCM假凭据生成/隔离/销毁和原始读写raw参数采集，包内扫描完整假凭据/真实密钥线索；不得在链参数快照或报告重存明文。风险在于伪链、只测汇总/替身、预算重置、同配置漂移、失败被报告0。任一出现则停止相关批次，先保留证据再修根因。

## 验收与交付

tests/fuzzctl/integration/test_all.py和test_nonfunctional.py；先离线合同/边界，随后两套完整run --all和至少一套真实0/1/2路径、并发、缺证优先与确认预算不足；无必要环境skip不能通过。真实确认用例多，运行根用持久WSL ext4、逐例/阶段归档到runs/local-20261125/acceptance/TASK-16/新批次，失败保留。全离线/ruff/证据包与owner清理核验后更新TASK/LOG/CLI说明并本地提交。TASK-17/服务器/正式预算不自动开始。

待确认问题：无新需求；按既有TASK-16的本机集成方向实施。遇规格冲突回到SPEC，不默默裁剪验收。

## 实施中已验证事实与失败记录

- 首轮离线发现AttemptRecord为冻结数据类，不能原地赋confirmed；改用dataclasses.replace，保留首轮失败。Windows socket无AF_UNIX常量时审计钩子改用安全缺省，未放开IP连接。现有确认4/5、3/5、错误优先、预算/并发/停止、变异路径等合同已验证。
- 原始DSH计划配对诊断完整，通过record_pair原始审计重算并构建六类型节点的typed chain；不把诊断计入正式管线确认。当前镜像原生隔离/模型错误400/500/坏协议/超时/服务失效6例全部通过，原始包faults-final.tar.gz。
- 第一版主指标只合计搜索成本，发现遗漏探测/确认成本后修正为共享账本全成本。初始三管线在早期结束并保留；并发还暴露内部probe run_id固定measured-probes，导致本轮两个管线owner标签相同、互相清理。修正为UUID probe run_id，doctor/pair同样唯一；增加跨管线ID测试。未触碰历史dryrun/permission/共享资源。
- 初始DSH在probe阶段中断后有5个execute-1资源残留；第一份清理核对因把network ID当名称而断言失败，未执行删除。第二份先inspect名称/标签再cleanup_owned，5个资源释放、残留为空。initial-cleanup/initial-cleanup2两批回执保留。
- 新批次根task16-20261126-final2，初始task16-20261126-final及所有失败回执原样保留。完整DSH/OpenCode各默认63次平台执行；另独立neutral/shortfall/missing诊断。无候选实际管线已返回0、report/export源结果一致；不宣称预算外场景安全。
- 宿主unshare -Urn已实际验证仅lo且Docker控制可用；/sys/class/net保留宿主挂载视图，测量改用socket.if_nameindex和/proc路由。每管线Python IP socket审计阻止连接，Docker.exe→Desktop为声明控制通道。未在宿主安装strace或改变全局网络。
- 遥测静态审查48个模块、18个Python依赖、194个DSH包。审查脚本初次把OpenTelemetry API/semantic-conventions误当exporter，断言失败保留；改为如实记录API存在、无SDK/exporter和未启用遥测插件，再结合实际出口记录验收，不因依赖名称猜测外联。锁定gitleaks8.24.3源码/测试扫描通过。
- final2 DSH在20配对后因WSL UtilAcceptVsock accept4 failed 110失败；OpenCode final2/final3与shortfall final2/final3也受同一Windows互操作故障影响。串行启动锁不足以解决，未将仅返回2但未到预算阶段的shortfall脚本成功当作预算证据；验收脚本补充候选/有效次数/账本/错误阶段断言。所有失败目录保留。
- 显式WSL_INTEROP=/run/WSL/2_interop持久控制socket后，受限namespace内100次双并发Desktop info均为docker-desktop/29.6.1、0失败；不改系统/全局网络，不使用Ubuntu自身另一Docker daemon。新final4逐批运行，保留workers=2，另存本批源码SHA256。此处是当前WSL环境的验收配置，不在通用代码中硬编码socket路径。
- 最终代码复核发现覆盖格计数已接通、AttemptRecord.evidence_refs未传入，导致cell_evidence引用空；补接实际注入侧原始审计/快照/效果引用并在管线和测试中逐项validate_references。final4主动SIGINT，仅匹配本批主进程，在途例收尾后保留为中断证据；重开final5冻结来源，避免已启动旧代码冒充最终版本。
- 继续同一引用复核，发现逐次结果嵌入evaluation汇总及顶层JSON时相对路径未同步；在进入共享记录和复制到顶层时统一_prefix_refs，完整输出递归校验。错误/缺证运行保留原始坏引用供排障，不因二次校验丢弃结果2。实际两配对188个嵌套引用按新规则可解析；顶层pipeline/metrics/coverage也加入测试，78项合同通过。final5同样主动SIGINT，11额度结清、2配对各侧清理完整，错误明确KeyboardInterrupt；final6为冻结新版本整批验收。原始strace证明两配对实际工作时间有交叠（不是仅线程启动交叠）。
