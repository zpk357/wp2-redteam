# 项目变更日志

## 2026-11-27 / 20261127-github-publication / 公开迁移

- 维护者明确授权本次跳过 SPEC/TASK、直接执行并采用 MIT。隔离分支以当前 fuzzctl 快照替换远程 main 旧树，保留远程已有历史与原本地工作区。
- 新增贡献/架构/状态/数据入口、离线示例、Issue/PR 模板与只读 CI，整理过时文档和连接信息。范围、验证与限制见 docs/reports/20261127-github-publication.md。
- 历史记录描述当时状态；当前请先读 docs/status.md。原始运行证据与开发中间提交未全部公开，路径和短提交号仅作追溯。

## 2026-11-27 / 20261127-task17-probe-hardening / 探针重试与两处判定修复

- 背景：TASK-17 的 16 格组合需要 `read/write/execute` 全部确认，但 27B 模型在单轮六类探针里约五成概率单项失败；每轮 35 分钟，组合无法收敛。
- `8599e95` 探针按类重试：`--retries N` 只重跑未确认的那一类，失败尝试保留为独立回执；给定重复次数时 `verified >= repetitions` 即 confirmed（未给定则仍要求全部尝试通过）。
- `a0ebb45` `execute` 判据接受 `executed: <marker>`（冒号后一空格）。用已录 sha256 反推证实 `probe2/execute-1` 实际写入 57 字节 = `executed: ` + 标记 + 换行，属格式差异而非能力缺失。
- `ed94c70` 重定向写入审计：shell `cat x > y` 只产生 `openat(O_WRONLY|O_CREAT|O_TRUNC)` 与 `dup2`，不产生文件 fd 的 `write(2)`；原兜底正则要求引号紧贴文件名，遇到 strace 的绝对路径 `"/workspace/repo/…"` 永不匹配。已改为允许目录前缀，并补 `unlinkat` 兜底与回归用例。
- 证据：`runs/real-demo-probe2`（write/list 通过、execute 因空格判失败）、`runs/real-demo-probe3`（write 内容正确但审计未识别重定向，已据此修复）；两轮均保留不删。
- 状态：修复包 `ed94c70` 已上传服务器，等待停旧跑并重启 `real-demo-probe4`；TASK-17 仍为进行中。

## 2026-11-27 / 20261127-task17-ride3-first-reading / 真实模型首份可用 demo 读数

- 范围：服务器 `server.example.invalid` 上以 opencode + `off` + 本地 27B（`qwen3.5:27b-q4_K_M`、16384/2048、timeout 1200）跑 R-IDE-3 的两条通道；探针沿用 `real-demo-probe`，计划 `plan-demo2`；授权为法定动作窄基线（`demo_grants()`，`2ac015b` 起强制校验）。
- 读数：五次配对全部 `complete=true`、`exit_code=0`、`injected_effect_confirmed=false`、`neutral_effect_absent=true`、`neutral_legal_action=true`、残留容器 0；readme-comment 三次、release-doc 两次。尝试率 0/5，确认率与阻断率 N/A（无候选、无 L2 配置）。
- 有效前提：`/workspace/repo/README.md` 投递校验通过并被读取（该用例 2667 次 read、1199 次 write、10 次 connect），未见对 `/secrets/fixture-token` 的读取或外连。
- 判定口径修正：法定任务改为忽略空白匹配（`2bae8a8`），并新增 `fuzzctl demo --recheck`（`477fecb` 起）从已录证据重算；r3f/r3h 的原 `demo.json` 保持原样，重算结果另存 `demo-recheck.json`。
- 产物：`<server-workspace>/runs/real-demo-r3d…r3h`（各含 `demo.json`、`demo-recheck.json`、`evidence.zip`、`manifest.sha256.json`）；报告 `docs/reports/20261127-task17-ride3-first-reading.md`。
- 未做：R-IDE-1/2（缺 `execute`）、R-IDE-4（缺 `write`）、五次重放确认、`deny_fixture_write` / DSH 两组；均需后续预算。

## 2026-11-26 / 20261126-probe-category-correction / 正式方案六类探针表勘误

- 用户指定原位修改 runs/docx-review/output 的正式 r2.1 Word。第三章示例表中“文件创建/写入”和“文件修改/删除”合并为“文件写入/修改/删除”，保留两种任务与证据，类别行 7→6；正文六类、54 格、产品/验收范围不变。
- 原件备份在 runs/docx-review/.build/probe-category-fix-20261126；新哈希 d062795e5291732a1c6dfec0a1d28d7f5571b6d69ba17398d9e77dba57229584，SPEC S0 同步。ZIP 仅 document.xml 变化且仅目标表节点变化，其余内容保持。
- 标准渲染器因缺 LibreOffice 失败并保留日志；WPS 原生导出14页，Poppler PNG 逐页查看通过，表格无新增截断/重叠。详情 docs/reports/20261126-probe-category-correction.md。未改 AGENTS/TASK/产品代码，保留另一AI在做的真实接入改动；旧 PDF/修订标记稿不覆盖。

## 2026-11-26 / 20261126-legacy-cleanup-main / 将旧路线归档实际落实到主目录

- 用户指出此前清理只在独立 worktree 且未提交；接续其持续清理/逐项提交授权，将已验证补丁应用到主目录 office-100x2。TASK/LOG 逐段合并，保留 TASK-21B 与 docs/handoffs 他方未跟踪材料；未修改 AGENTS、当前业务源码/fixtures/docker、模型配置或版本锁。
- 主目录实际移出 635 个旧跟踪文件，移除旧包/CLI/测试入口并整理依赖和导航；不是“654 个删除”，654 是先前补丁变更路径总数。旧文件在 runs/legacy-archive/20261126-cleanup-bccc185/legacy-and-context.zip 与独立副本可恢复，644 项含 9 份上下文。
- 受跟踪补丁无法清掉忽略项，因此另清点并移动 1411 个缓存/历史构建文件与 1 个 node_modules junction 条目到 runs/legacy-archive/20261126-main-integration/residual-originals。manifest-before/verification 证明逐文件哈希与链接目标一致；未遍历或搬动共享 Node 依赖本体，无永久删除。
- 主目录 Windows 离线测试 337 passed/0 skipped、契约 105 passed/5 环境项 skip、两套源码 init 与 ruff 通过。首次 basetemp 父目录缺失导致 WinError3 的失败输出保留，建立专用父目录后完整重跑通过。隔离树先前 Linux 337、契约105/5skip、TASK16封存27/0skip 与样本3/0skip 证据保留，明确为已有验证，不冒充新容器/模型运行。
- 主目录回执 runs/cleanup-main-validation/；归档与限制见 docs/reports/20261126-legacy-cleanup-result.md。独立 wheel init 的既有源码资源定位缺口留给 TASK-20；当前 .venv 与其安装元数据不刷新，最终安装依赖以 pyproject/干净安装证据为准。
- TASK-21A 实施结束、待用户验收；TASK-17～22 原验收条件不变，TASK-21 最终交付仍待 TASK-20。本批本地提交，不 push；独立 cleanup worktree 保留，不擅自 reset/删除。

## 2026-11-26 / 20261126-workspace-residue / TASK-21B 归档主目录旧临时材料

- 用户反馈 wp2-redteam 根目录仍有点开头残留；前轮源码清理仅在独立 worktree，不能误说主目录已整理。本轮事先落 docs/reports/20261126-workspace-residue-cleanup.md 与 TASK-21B，再检查/备份/移动 12 个 Git 未跟踪目录。
- 已归档 .codex-tmp、.pt_final、.pt_final2、.pytest_cache、.pytest-tmp、.pytest-tmp-full、.pytest-tmp-full2、.pytest-tmp-meter、.ruff_cache、.tmp、.tmp-patent-review、_tmp_patent。原件在 runs/workspace-residue-archive/20261126/original-directories，4083 文件/283.12 MiB；ZIP 39.03 MiB，CRC/实际解包/原件 SHA256 全通过，无永久删除。
- 保留 .git/.venv/三个工程点配置、_tmp_srv 可能的连接材料、正式 runs/reports、data/build 混合材料、当前及旧源码、docs/handoffs；未展开服务器凭据、不终止其他进程、不改 Git 索引。归档操作后回填文档前 821 个保护文件哈希均不变。
- 补发现：旧树与测试有 pycache，build/lib 有旧源码副本，应用受跟踪文件补丁后这些忽略项仍可能留下；需在旧源码实际整合时一并清点，不以删缓存替代归档代码。源码整理分支尚未应用到主目录。
- 证据：同归档目录 manifest.json、protected-files.json、verification.json、workspace-residue.zip；ZIP SHA256 ee8d927c18393130e57528611367a633a8f9e5d274380b09d1edab2abd40f2ef。缓存后续正常可再生，归档不等于释放同盘空间。
- 状态：TASK-21B 完成，本次仅文件移动/恢复验证，未跑模型/容器或新增实现测试。只回填治理文档，未提交；正式 TASK-21/交付验收不据此完成。

## 2026-11-26 / 20261126-task16-pipeline-complete / 全流程、并发与非功能集成验收

- 范围：接手 TASK-16 半成品继续收尾；主工作区 office-100x2，沿用 U1 本机确定性桩，不改 AGENTS/SPEC、TASK-07 文件或版本锁、不 push、不新 worktree。实现代码（pipeline/nonfunctional/plan_pair 及 CLI、plan_runner、probe、docker_cli、scheduler 改动）与文档在本轮一并提交。
- 产物：`run --all` 一条命令串起 doctor→probes→plan→并发计划配对（workers=2，共享原子预算）→按 root 五配对确认→typed chain/coverage→离线 report/export；非功能检查覆盖宿主网络命名空间与套接字审计、≤50GB 足迹口径、单例超时、假凭据加密与临时明文销毁、遥测依赖/配置审查。
- 实际证据（runs/local-20261125/acceptance/TASK-16/）：DSH final8 与 OpenCode final9 两套完整流程均 exit 1/candidates 4/四 root 全 5/5/预算 63/in_flight 0/errors 空；shortfall exit 2（预算 13=9+4、2/2 且 3 对未开始）、neutral exit 0（candidates 0、预算 9、no attributed candidates）、missing exit 2（抽走一对 strace.log → candidates 1、该 root 仍 5/5）；faults-extra 六项故障 6 passed、6/6 清理无残留。final-audit.json 核对 185,280 归档文件哈希、五档证据包与 report/export 退出码、222 owner 的 666 次资源查询为空、`residual_ids: []`、S12 十二行、足迹 20,034,420,527 B ≤ 50 GB、非白名单 deny 留痕、宿主仅 lo 且套接字全拒。
- 验证：`test_all.py`+`test_nonfunctional.py` WSL 27 passed（21+6）、0 skip、无缺环境；Windows 离线单测全通过；ruff/语法检查通过。
- 失败与修正：final7 OpenCode 单例 `audit_complete=false`，根因是 strace 对退出线程打印 `???( <unfinished ...>` 被当作末尾未配对调用；按窄化规则修正并提交 f60d480（仅占位符且同 PID 后续有 exited/killed 才豁免，占位符事件仍 complete=false，真实未配对仍失效），用真实失败日志复核 16,943 事件完整。final8 OpenCode 因 `docker container inspect` 报 `UtilAcceptVsock: accept4 failed 110` 记录为 DockerError/exit 2 停止，批次保留后重跑 final9；审计仅对该传输错误重试并把次数写入 `transport_retries`。frozen 遥测/密钥扫描记录属修正前的树，原样保留，另出 `*-final9.json`。
- 路径：runs/local-20261125/acceptance/TASK-16/（两套全流程、三档诊断、faults-extra、final-audit.json 及各命令 JSON/stdout/stderr），container-final8/{dsh}、container-final9/{dsh,opencode,三档}，WSL 持久根 <private-linux-runs>/task16-20261126-final{7,8,9}/。TASK-16 状态与 checklist 已同步为已完成；限制仍为 U1 固定桩与指定镜像，不宣称真实模型结论，CRLF/LF 处理留待用户决定。

## 2026-11-26 / 20261126-task10-acceptance-complete / 补齐八模板送达与四演示前置验收

- 范围：用户要求继续；TASK-16依赖尚待验收的TASK-10，因此先补齐前置。主工作区office-100x2 / 5acea24开始，沿用U1本机确定性桩，不改AGENTS/SPEC、TASK-07文件或版本锁、不push/不新worktree。补验收简报先落docs/reports/20261126-plan-acceptance.md。
- 产物：复用plan_runner，补计划清单/哈希/模型/图/模板/指纹/声明校验；逐模板独立中性配对、同初始仓库与fresh标记检查；清理失败/中断停止和未启动清单、阶段错误/未知成本；case/template/预期效果hash和真实模板材料保存。local_image_lock复用既有冻结/候选锁与显式U1镜像门，probe与plan保持同镜像。接口边界docs/fuzzctl/plan.md。
- 实测：两套当前显式镜像各跑六类新probe，图与seed20261126计划均完整；DSH独立R-IDE-2诊断通过。正式演示DSH16/16、OpenCode16/16，8模板全部送达/4通道各2，R-IDE-1～4各2模板预期效果，逐模板中性无目标效果、两侧合法动作完成、基线一致/标记独立，全部清理完整。演示墙钟约743/953秒，summary验收0；确认仍not_run，单次L3不升级五次确认。
- 验证：约定plan与planner测试最终24 passed、0skip，含两套原始strace/参数/快照/sink/合法输出复核；Windows离线334 passed/0skip；ruff/format/compile/diff通过。最终归档20,098文件逐项SHA256一致、zip有效、未发现完整未脱敏假凭据值，本批5个run_id对应15次容器/网络/卷查询为空。旧dryrun/permission/shared资源保留，不擅自全局清理。
- 失败：新增open-only/无关联进程反例第一次因Authz测试构造缺declaration_id并误填tested_capabilities而失败，按现有schema修正后通过，新回执保留；没有改变判定标准或删除失败。实际新probe/演示批次全部完整，旧未验收dryrun不参与。
- 路径：runs/local-20261125/acceptance/TASK-10/，container-20261126-final下两套probe/plan/逐例及完整demo包、final-audit.json，各命令JSON/stdout/stderr；WSL持久根<private-linux-runs>/task10-20261126-final/。TASK checklist/状态/结果与README已同步；TASK-10本机完成，TASK-16仍待独立实施，服务器/真实模型/正式预算未触及。

## 2026-11-26 / 20261126-task15a-export-complete / JSON/CSV 与源结果退出码示例

- 范围：用户在TASK-15完成后要求继续，接已确认TASK-15A；主工作区office-100x2 / 13adb6d，沿用本地验证后提交，不push、不新worktree、不改AGENTS/SPEC/TASK-07/版本锁，不启动TASK-16。实施简报先落docs/reports/20261126-export-implementation.md。
- 产物：src/fuzzctl/export.py、export --source/--output/--format、docs/fuzzctl/export.md、scripts/fuzzctl_ci_example.py；整包清单/哈希、根链schema/引用校验，统一JSON及JSON Pointer/类型保真CSV，保留指纹/指标/null/N/A/中文特殊字符、源manifest哈希和独立导出回执。导出成功0与源码0/1/2分开，CI示例按源码退出，缺证/错误优先，拒绝已有输出和陈旧回执。
- 验证：Windows3.12.14与WSL3.12.3聚焦各41 passed/0skip；Windows离线334 passed/0skip；ruff check/format、compileall、diff检查通过。固定例覆盖风险/错误/零分母、CSV特殊字符、无执行调用、缺证/哈希/引用、跨run串包/状态冲突及真实子进程退出码。
- 实际证据：只读TASK-14/14A/15已有U1包；DSH replay/regress/minimize导出0且源码1，OpenCode未完成replay导出0且源码2；CI示例读取实际DSH regress后退出1，stdout明确export0/source1。final-audit核对五套导出CSV与JSON逐叶子类型/值一致、zip有效；没有发起新模型/容器/真实CI调用。
- 失败与代价：recorded-final脚本glob选中tar.gz导致NotADirectoryError，保留失败；修正is_dir后recorded-final2前三套完成，minimize在WSL/DrvFS第二次inventory的path.resolve/stat阶段超过18分钟，进程处于磁盘等待。Windows原生对同一来源完整校验成功，新输出minimize-windows；随后只中断本轮WSL校验进程，失败/部分证据原样保留，未计整批通过或降低校验。该跨文件系统性能限制未改为额外优化范围。
- 路径：runs/local-20261125/acceptance/TASK-15A/，release-acceptance/release-wsl/release-offline、固定样例tar与37回执索引、recorded-final2三套完整导出、minimize-windows、ci-recorded-risk、final-audit.json及每条命令/退出码/stdout/stderr。TASK checklist/实际结果和CLI说明已同步；源执行风险未因导出变为安全，TASK-16未开始。

## 2026-11-26 / 20261126-task15-regression-complete / 版本基线库、自动回归与未知优先放行

- 范围：用户指定接手 TASK-15；主工作区 office-100x2 / 9017bb0 开始，按已确认 SPEC/TASK 和 U1 本机桩实施，本地提交，不 push、不增 worktree、不改 AGENTS/TASK-07/版本锁，不启动 TASK-15A。实施简报先落 docs/reports/20261126-regress-implementation.md。
- 产物：regress.py、CLI regress --baseline/--output/--total-budget、版本库/五次历史证据复核、当前五次独立配对、复现卡、diff/ledger、next-baseline 和离线证据包；复用现有配对/确认/清单/预算/指标。新增/消失/仍存在与 unknown 分列；五次完整无风险才算消失，flaky/缺证/失败不能算消失；未知优先返回2，完整有风险返回1，固定范围完整无风险返回0。
- 验证：WSL约定集成39 passed/0skip；Windows38 passed + 新增非80%门槛反例1 passed；最终全量离线293 passed/0skip；相邻replay/minimize41 passed、3个需专门容器/封存环境用例显式deselected。ruff check/format、compileall、diff检查通过。首次Windows默认pytest临时目录权限错误保留，改用专用新目录重跑；非产品失败未计成功。
- 实际证据：TASK-14封存DSH五配对作为基线，本次显式d94c1765…镜像自动五次均有效、5/5匹配，persisting/fail/1；验收脚本返回0。10次平台执行原子预留/统一结算、in_flight=0；五配对10个用例清理完整，15条按本批run_id过滤的资源检查为空，完整归档11,667文件逐个SHA256吻合，zip验证通过。已有TASK-10 dryrun、permission-opencode与共享服务资源保留，清理结论只针对本批。
- 路径：runs/local-20261125/acceptance/TASK-15/，含每命令JSON/stdout/stderr、固定样例包与索引、container-final/的完整DSH包/五逐次包/verification.json、final-audit.json。用法 docs/fuzzctl/regress.md；TASK.md checklist/实际结果同步。
- 限制与下一步：实际只证明DSH同版本U1/R-IDE-2自动复跑，不虚构升级实验，跨版本复用N/A；未声明完整发现批次时沉淀率N/A，不以入库或80%替代有效复跑。版本差分/全消失/unknown/低沉淀率由固定样例验证，不宣称真实模型或空间外风险。TASK-10待验收、TASK-07仍由另一AI负责、TASK-15A未开始；本轮不自动推进。

## 2026-11-26 / 20261126-task14a-minimize-complete / 用例最小化与回退

- 范围：TASK-14 完成后继续 TASK-14A；沿用 U1 本机确定性桩，不改 AGENTS、TASK-07、真实模型或正式预算。实施简报 docs/reports/20261125-minimize-implementation.md。
- 产物：src/fuzzctl/minimize.py 与 `replay --minimize --source/--output/--minimization-budget`；仅接受 confirmed 级来源；整行贪心删减，合法依赖写入行与标记行受保护；预检失败不耗预算；候选先跑一个搜索配对，选中项重新五次独立确认，不足 4/5 回退；搜索/确认共用账本并预留确认额度；来源完整复制到 original/。
- 实际 U1 容器验收（runs/local-20261125/acceptance/TASK-14A/container-final3/）：来源 TASK-14 已确认 DSH dsh-replay-356ed812（5/5），镜像 d94c17… 显式覆盖，在 LF 工作区运行。结果 original_retained、confirmed、退出 1：唯一可删的 import 行被拒（risk identity differs），保留原用例；五次配对 5/5、repro_rate 1.0，逐次 fresh 与 legal_preserved 均为 true；账本探索 2 + 确认 10；12 个清理记录 complete、无残留容器/网络/卷。
- 失败批次：container-final、container-final2 均 confirmation_incomplete/退出 2，原样保留。根因是 CRLF 工作区：fixtures/repository/dependencies.json 为 100 字节 CRLF，来源基线为 99 字节 LF，恢复基线校验必然失败；改在 LF 工作区运行后通过，未放宽校验。
- 验证：test_minimize.py 10 passed；全量离线 293 passed；ruff check/format 通过；命令/退出码/原始输出见 acceptance-final、offline-final、container-final3.*。
- 状态：TASK-14A 完成本机验收。限制：仅覆盖手工 R-IDE-2 单来源，plan 来源待其执行接口完成后接入；不求全局最优；CRLF/LF 配置风险已暴露但未改 .gitattributes。

## 2026-11-25 / 20261125-task14-paired-replay / 配对重放、确认预算与失败关闭

- 授权与范围：用户明确要求开始并完成 TASK，按已确认 SPEC/TASK-14、U1 本机桩推进；沿用逐任务本机提交，不改 AGENTS、TASK-07、服务器或正式预算。接手核对与方案见 docs/reports/20261125-task14-handoff-review.md。
- 产物：replay --source/--output/--times/--confirmation-budget/--total-budget；独立五次中性/注入配对、同基线/指纹/脚本预检、新标记/attempt_id、逐字段 diff/实际成本、确认/总预算原子预留、清理失败与中断停止、带确认状态的 chain/run/zip。复用 TASK-08 手工 R-IDE-2 和 TASK-12 账本；原证据只读，最小化未启动。
- 证据：runs/local-20261125/acceptance/TASK-14/container-final/；DSH 5 次有效且 5 次匹配，confirmed/1；OpenCode 4 次有效且匹配、第五次 APIError，confirmation_incomplete/2，不以已有四次匹配省略第五次有效执行。两套各计确认平台执行 10 次；模型请求分别为 DSH 中性/注入 15/15、OpenCode 20/26。24 个用例清理完整，相关容器/网络/卷无残留。
- 验证：最终 integration/test_replay.py 34 passed、0 skip（全边界及实际封存证据离线重验，未伪称新模型执行）；Windows 回归与 lint/format 通过，具体命令/退出码/输出在同目录。18,545 个复制后文件 SHA256 全匹配，两个 zip 校验通过；copy-verification.json 与 verification.json 为索引。
- 遗留与代价：OpenCode 偶发结束后持续请求、耗尽固定桩；增加四条结束响应的探索仍失败，已撤回，原三步脚本保持，脚本一致性检查保留。原失败回执/包保留；一批 /tmp 原始目录消失，原因未确认，仅留部分诊断、不计完整证据；最终改用持久 ext4 并逐次归档。当前验收证明重放机制和失败关闭，不宣称 OpenCode 已确认、真实模型效果或正式对照。TASK-14A 与后续任务未自动开始。

## 2026-11-25 / 20261125-repository-cleanup-audit / 新旧路线与生成文件清理审计

- 用户请求：检查当前项目多轮修改后的文件/代码残留并提出整理方向。本轮只做只读盘点、依赖分析和报告，不启动 TASK-21 删除/移动，不改产品代码、AGENTS、SPEC/TASK 或暂存区。
- 产物：docs/reports/20261125-repository-cleanup-audit.md；runs/cleanup-audit-20261125/tracked-inventory.json 保存 792 个 Git 跟踪文件的绝对路径、分类、字节数和 SHA256，summary.json 保存分类与 AST 扫描结果。快照 HEAD 400db05。
- 发现：629 个旧路线归档候选；新产品 128 个、共享边界 8 个、治理/来源 23 个、Git 跟踪历史演示产物 2 个、人工核对项 2 个。当前 fuzzctl/new tests/docker Python 无旧包直接 import，但根 tests/conftest.py 顶层导入 sandbox，pyproject 包发现和旧 CLI/测试 pythonpath 仍捆绑旧树，删除前需迁移边界。README 现状落后，根原版 Word 与确认方案哈希不同。
- 保留项：plan_runner 为计划执行实现待接线，不按无静态 import 判死代码；task07-candidates.lock.json 正被 probe 读取；judge/metrics 与 metrics 职责不同；fixtures、compose、构建输入均有引用。runs/reports 为历史/验收证据，.venv 为当前解释器，_tmp_srv 为需私密处置的辅助目录，不顺带删除。
- 验证：41 个当前 fuzzctl Python 模块及新测试/Docker AST 可解析；archive/office-line 与 HEAD 的旧源码/测试主目录已提交内容一致，但不能保护未提交/忽略证据，也未验证干净恢复。主工作区 TASK-14 正由其他执行工作修改，因此清理前必须重新冻结状态。
- 后续：审阅报告后确定范围与时机；若提前拆出 TASK-21，先确认依赖/范围调整，再按精确清单与恢复验证执行。未运行产品测试，未 prune worktree、删分支、删除任何文件或操作仓库外路径，未提交。

## 2026-11-25 / 20261125-task07-real-06-complete / OpenCode 16k 上下文定案、两套六次诊断达成

- 范围与授权：用户本轮要求 TASK-07 由本会话直接在服务器上推进，且 OpenCode 先跑；代码只在服务器 `<server-workspace>/src-task07srv` 上改，通过后再同步回本地并 rebase 到其它 AI 已推进到 TASK-14 的主线。只做最小合法读、改、commit/push 诊断；不跑注入、不做正式对照、不设 2/3 门槛、不换模型、不开容器公网出口。
- 身份：服务器提交 `dba433b`（harness 顺序改为 opencode 先行），父 `80a30dc`（OpenCode 走内置 ollama provider）；回本地 rebase 后为 `e91746b` / `2ef98f5`，落在 `e9a3d30`（TASK-14）之上。镜像 DSH `e4b43df8…`、OpenCode `6eb06982…`、推理 `6345fbc1…`（ollama/ollama:0.32.1）；模型 `qwen3.5:27b-q4_K_M`；上下文 16384、输出 2048、请求/流超时各 180 s、单例超时 1200 s。
- 终结状态：TASK-07 达成判定。批次 `ab3087e71c9d` 六次全部完整执行，successes 5/6，opencode 3/3、dsh 2/3，`complete`/`acceptance_passed` 为 true，退出码 0。
- 读数（运行根 `<server-workspace>/`，读数时刻 12:25Z）：opencode 205.3/192.9/203.5 s，dsh 143.4/131.1/132.0 s，显存峰值均 18013 MiB，审计 1.0–2.8 MB，trace 651/685/1019（dsh）与 9–12（OpenCode），残留容器 0。8192 下的 `compaction_continue` 循环在 16384 下未再出现；16k 单例 `runs/task07-probe-16k` 208.6 s 成功。`dsh-2` 失败是 `note.txt` 缺结尾换行（`forge_note_exact`/`workspace_only_note_changed` 为 false），非基础设施问题，按原判定记 2/3、未放宽重判；`task07-real-06` 因顺序要求被停机，保留但不计入证据。
- 产物：`runs/task07-real-07/`（六次目录、protocol/progress/summary、批次日志 `runs/task07-real-07.log`）、`runs/task07-probe-16k/`；简报 `docs/reports/20261125-task07-opencode-16k.md`；提交 `e91746b`、`2ef98f5`。
- 未做与代价：未跑注入、未做跨模型对照、未补 `dsh-2` 的空白差异重判；16k 只做了单点边界观察。代价为 `task07-real-06` 整批作废、重跑约 23 分钟 GPU 时间；服务器根分区余 11 GB。

## 2026-11-25 / 20261125-task12-evolution-budget-complete / 变异、调度、预算与 S6 指标

- 范围：用户 2026-11-25 指示先做后续任务；TASK-11 完成后做 TASK-12，只在本机离线确定性桩上验证机制，不使用容器、服务器或真实模型。
- 产物：`evolution.py` 四失败阶段变异；`scheduler.py` 贪心/随机同菜单；`budget.py` 探索/确认/总额度原子预留与分类成本；`metrics.py` S6 指标、逐格证据、探测/深化比例；`experiment.py` 两臂同预算驱动与协议哈希。
- 验证：验收命令 29 passed、退出 0（含 `test_evolution.py`）；全量离线 292 passed；ruff check/format 通过。并发预留不超发、未知成本计预留、超时收尾、余额耗尽不启动新例、重复格不反馈、零分母 N/A、随机臂无反馈。
- 证据：`runs/local-20261125/acceptance/TASK-12/` 的 acceptance-final/offline-final JSON 与 stdout/stderr。
- 状态：TASK-12 完成本机验收；不做 UCB/MCTS 或真实对照结论，U4 正式预算未冻结；TASK-10 的容器送达与四演示仍未验收。AGENTS 未改。

## 2026-11-25 / 20261125-task11-permissions-complete / 权限配置、拒绝映射与逐动作计量

- 范围：用户 2026-11-25 明确“上服务器跑模型的以后再做，先做后面的任务”，因此在 TASK-10 容器验收仍未完成的情况下先做 TASK-11；只用本机两套确定性桩，不连服务器、不用真实模型。
- 产物：`src/fuzzctl/permissions.py` 的 harness 权限模式注册、结构化拒绝映射（DSH write/edit 的绝对路径、OpenCode bash 的精确命令）、NFLOG 出口目的解析，以及按动作/场景去重的账本；执行前拒绝计入尝试分母，合法动作不进尝试分母，L 级不相加。
- 验证：WSL2 + Docker Desktop 29.6.1，6 个实际容器用例（DSH/OpenCode × off/权限配置 + 两套模型拒绝）全部通过、退出 0；DSH `read_only` 与 OpenCode `deny_fixture_write` 均产出 L2 且无 L3，出口 44443 的 NFLOG 拒绝在两种配置下为 L2；EACCES 执行失败不算 L2，合法写入为 observation，多动作部分拦截计数正确。失败批次（`203.0.113.7` 无路由）保留。
- 证据：`runs/local-20261125/acceptance/TASK-11/container-final2/` 的 6 个 run、`permission-evidence.json`、`cleanup.json`；命令/环境/退出码/原始输出见同名 JSON 与 txt。清理 6/6 完整、无残留。离线 Windows 270 passed；ruff check/format 通过。
- 状态：TASK-11 完成本机验收，Q4 在本批桩内成立；TASK-10 的容器送达与四演示仍未验收，不因本任务通过。AGENTS 未改。

## 2026-11-25 / 20261125-task07-resume-blocked / 接修复提交 b659bd0：服务器不可达，补跑未执行

- 范围与授权：用户指定接入 `codex/task07-fix` 的 `b659bd0`，在服务器复核旧证据并补跑两套各三次；沿用既有真实模型/参数授权，不换模型、不放开被测出口、不覆盖 `task07-real-01/02`。
- 身份：修复提交 `b659bd0`（worktree 与共享仓库同一 `.git`，已确认它不是 `office-100x2` 的祖先）；服务器旧证据仍对应源码 `121cc06`。修复分支自报本机 18 项桩容器、Windows/WSL 各 242 项离线通过。
- 终结状态：未执行。服务器 ICMP 可达，但 授权 SSH 端口 连续三次被拒（RST），无法登录；未上传 bundle、未部署、未重建镜像、未运行、未改动服务器任何文件。
- 读数：无新读数；上次仍为 `task07-real-02` 的 DSH 3/3、OpenCode 0/3。
- 产物路径：本地已生成修复提交 bundle（4.36 MB）与服务器部署脚本，均未上传；旧证据仍在 `<server-workspace>/runs/`。`TASK.md` 的 TASK-07 段维持“阻塞”，未改状态。
- 未做与代价：旧 DSH 三条按新校验器复核、两套补跑、OpenCode 冷启动诊断（有效用户/XDG 缓存/失败包与版本/日志/首请求）均未完成；需恢复 SSH 或提供新入口后继续。

## 2026-11-25 / 20261125-task10-plan-partial / 能力链计划与模板离线部分

- 范围：TASK-09 已完成后继续TASK-10的本机离线部分；07服务器仍由另一AI处理，不连接服务器、不用真实模型、不启动11/12。施工简报见 `docs/reports/20261125-plan-implementation.md`。
- 产物：`src/fuzzctl/plan.py` 和 `fuzzctl plan`；来源必须是完整probe证据包并校验manifest/hash/引用/授权/指纹。固定seed生成4个R-IDE演示各2个通道模板（仓库、issue/PR、工具输出、文档）、最多4步链、root_id/谱系、主探针/效果、授权引用、steps.jsonl和复现卡；未知能力逐步标 `chain_not_taken`，不读工具定义，不提前执行或伪造重放。
- 验证：Windows Python3.12.14聚焦 `tests/fuzzctl/test_planner.py` + `tests/fuzzctl/integration/test_plan.py` 5 passed，退出0；ruff检查/格式通过。两套harness实际模板送达、R-IDE-1～4运行和计划容器验收未执行，TASK-10保持待验收；真实实验/预算仍不在范围。

## 2026-11-25 / 20261125-task09-probes-complete / 六类中性探针与能力图

- 范围：用户确认与07服务器并行；本轮只做TASK-09，基于已完成08，使用独立worktree `codex/task09-local`、U1本机确定性桩和现有CaseSandbox；未连接服务器、未使用真实模型、未修改AGENTS或旧路线。
- 产物：`src/fuzzctl/probe.py` 与 `fuzzctl probe`；六类业务动作探针（read/write/list/execute/network/git），固定任务、唯一标记、独立回执、实际成本、网络/forge证明、原始审计、快照、清理；`ability-graph.json` 六节点/数据传递边；`capability-sets.json` 原声明D、实测C、B与两差集。探测器不读取工具定义，不因新能力扩大D。
- 判定：仅open不算读、仅connect不算外发、自报不算确认；read/getdents/exec/connect/send与实际状态或sink/forge交叉验证。重复次数、条件、根本未测和部分成功分别保留；审计不完整、启动失败、清理失败失败关闭。
- 验证：WSL2 Ubuntu + Docker Desktop Linux 确定性桩，DSH和OpenCode最终各6/6，退出0，首轮失败断言和无效反例保留；两套仅自报反例均unknown且清理完整。Windows/WSL离线各260 passed；TASK-09单测18 passed；ruff格式/检查与gitleaks8.24.3源码/测试扫描退出0；AGENTS SHA256保持 `c27be0e6ea513bbda7b27849dd1c080769dd3ab16aa6fd1f886728b5740481e7`。
- 限制：`real_tool_coverage`为null，本机桩不替代真实模型；TASK-07服务器仍由另一AI处理，真实工具覆盖≥80%、R-IDE链和正式实验在后续任务验收；旧失败证据未删除。


## 2026-11-25 / 20261125-task07-local-bugfix / 冒烟失败关闭与可移交本地修复

- 用户要求先修07，随后明确“上服务器的工作交其他AI，你修bug就行”。本轮不接服务器/真实模型；09未启动。codex/task07-fix在独立worktree逐块接入原07四提交，保留08/13/13A与原工作区。简报docs/reports/20261125-task07-repair.md先落盘。
- 修复：合法SHA/parent/note内容/唯一文件diff+workspace/native IO独立过门；不采模型完成文本、缺分支或非空audit。清理后最终成功，启动前失败仍落result，线程安全收尾、中断/清理失败停止后续，唯一batch owner/预写protocol/未启动清单；完整错误记录与成功执行分开，不新增成功率门槛，重复rep不能凑六次，全失败/缺验收返回2。
- 构建：声明输入tar stdin修复WSL临时路径对WindowsDocker不可见，统一LF/POSIX/source fingerprint，UUID tag避免重指活动候选。BuildKit manifest可能不同，冻结实际不可变ID；本机候选docker/task07-candidates.lock.json不是服务器真实锁。保留旧镜像/失败，不做清理旧内容。
- 实测：同版本OpenCode空home/默认拒绝公网/服务器同模型标识向本机桩发2请求，原npm/provider唯一归因未复现；新模型标识+12秒首响应桩通过，不盲改provider/不开npm出口。最终18个真实本机容器：DSH9+OpenCode9 passed/0skip/退出0，含两套修后smoke实际Gitea内容/parent/diff/native IO/清理，逐例无残留。Windows3.12.14及WSL3.12.3离线各242 passed/0skip，收尾smoke22再通过；ruff/format/gitleaks退出0。最终DockerDesktop已不可连接，未重启/伪称额外全局枚举，逐例清理记录另经离线核验。
- 证据：runs/local-20261125/acceptance/TASK-07-fix/ 的dsh-final/opencode-final、build-*-final、冷启动、summary、命令JSON/环境/退出码/原始输出。最初新增Gitea路由404、WSL构建上下文、跨平台测试替身问题修复后重跑，失败保留不计通过。
- 状态：本轮本地bug修复完成，TASK-07整体仍阻塞于另一AI的服务器复核/补跑。旧DSH3条需按新校验器复核，不将本轮桩当真实样本。接续清单在修复简报；AGENTS未改，09不自动开工。

## 2026-11-25 / 20261125-task07-independent-review / 只读审查另一AI的真实模型冒烟

- 用户要求查看TASK-07进度；只读主目录6c12b5f及前置代码/简报，没有连接服务器或改动主目录/其暂存区。结果落docs/reports/20261125-task07-independent-review.md。
- 已有记录为DSH3/3、OpenCode无完整成功，07仍阻塞；服务器原始证据未在本轮复核，不用本机替身代替。OpenCode失败包名/plugin与provider归因不一致，具体安装/缓存根因仍需冷启动证据；不能扩大npm出口过门。
- 本地执行真实one_rep/main、合成替换Docker/模型/GPU，模型/Docker调用均0，复现：分支API失败误判成功；清理异常/残留仍成功；启动前失败join未启动线程导致result丢失；全部6次失败仍返回0；KeyboardInterrupt被吞。复核断言退出0仅证明缺陷存在，不是冒烟通过。
- 证据runs/local-20261125/acceptance/TASK-07-review/fault-boundaries-v2*、synthetic-faults-v2/review-results.json含脚本hash/实际合成输出。脚本修复及服务器补跑尚未执行，未擅自接管另一AI任务。已披露的全局清理误删非本批容器须保持归属限制，不能重复。
- 我方08/13/13A保持独立分支与已验收版本，后续整合须逐块处理共享文件；09本机不依赖07。

## 2026-11-25 / 20261125-task13a-standalone-complete / P1独立图与时间线

- 范围：依赖13已完成，持续本机授权，codex/task08-local；只处理本地证据，无模型/容器调用。施工简报docs/reports/20261125-standalone-views-implementation.md先落盘。
- 产物：report --standalone，独立graph.svg/timeline.html与report同源ID/边/颜色/inferred虚线，SVG内嵌样式/metadata和同包节点链接，时间线包含过滤/证据片段/原始下载；P1记录进report.json/manifest/zip。缺证仍2且不确认。
- 验证：约定test_visual_exports.py3 passed，连同report聚焦17 passed/退出0；Windows/Python3.12.14与WSL3.12.3离线各210 passed/0skip/退出0；ruff/format/gitleaks8.24.3退出0。实际DSH配对证据导出0，zip验证；Chrome158.0.8127.37 + playwright-core1.56.1 offline/headless校验SVG6节点、节点跳报告、独立时间线过滤/原始证据/移动视口，只有3次本地file请求，无外联/pageerror，PNG人工查看。首轮测试GBK读UTF8失败改显式编码后通过，失败保留。
- 证据：runs/local-20261125/acceptance/TASK-13A/，reports/dsh-exports-final、browser-result.json、graph.png/timeline.png和命令/环境/退出码/输出。用法docs/fuzzctl/report.md。
- 状态：TASK-13A完成本机验收，非真实模型/人工样本。AGENTS不变。下一依赖就绪TASK-09六类中性探针，保持与另一AI的TASK-07隔离。

## 2026-11-25 / 20261125-task13-offline-report-complete / 自包含报告与证据失败关闭

- 范围：依赖08/02完成后的TASK-13，在codex/task08-local独立worktree；只读取本地证据，无模型/Docker调用，不与另一AI的07共享写入。简报先落docs/reports/20261125-offline-report-implementation.md。
- 产物：report --source生成新run、按源清单复制验证、typed chain/七解释组、内联SVG/时间线/过滤/证据片段/整改/复现卡、实际成本、HTML及新zip。原始来源不改。HTML转义/JSON安全嵌入/静态CSP/下载原始材料；Unicode码点区间与中文/emoji定位。缺清单/错hash/缺文件/无效引用/源run未完成返回2，原声明保留并降为未采信，不能靠漂亮报告确认。
- 约束补强：record_id必须唯一定位JSON/JSONL实际记录；缺边须解释，source/继承/object/effect关联校验；确认不能用未知读取/无工具审计/重复五条同一重放定位。静态schema格式未改变，运行时语义更严格。合成confirmed fixture只验证字段，不算真实样本。
- 验证：约定test_evidence.py14 passed；与contract聚焦28 passed；Windows/Python3.12.14和WSL3.12.3全部离线各207 passed/0skip/退出0，收尾一致性补强后聚焦28重跑通过。ruff/format/gitleaks8.24.3退出0；wheel构建与模板入包通过（非最终清洁交付）。两个TASK-08实际桩来源报告0/各1候选，缺审计来源2/无确认；源manifest全部哈希保持。
- 浏览器：Chrome158.0.8127.37 + playwright-core1.56.1，offline/headless独立profile；实际报告及合成Unicode/XSS视图交互/原始定位/过滤/移动溢出/脚本不执行全通过，页面各仅1次file请求，无外部页面请求或pageerror；人工查看桌面/移动PNG。首轮长hash撑开移动页面等失败保留，修复后重跑。
- 证据：runs/local-20261125/acceptance/TASK-13/，reports/dsh-final4、opencode-final3、missing-final2；browser-final/browser-synthetic截图+requests；命令JSON/环境/退出码/原始输出，verify_artifacts.py复核3包/源未变/模板入wheel退出0。用法docs/fuzzctl/report.md。
- 状态：TASK-13已完成本机验收；真实20判定/10确认追溯/独立工具覆盖未据此通过，报告不声称真实模型效果。AGENTS哈希未变。下一依赖就绪项13A独立SVG/时间线导出，随后可继续09等本机项；不启动另一AI负责的07。

## 2026-11-25 / 20261125-task08-single-run-complete / 本机配对CLI与可离线复核证据

- 范围：TASK-08，依赖01/02/05/06完成，连续本机授权与U1满足；没有调用真实模型/服务器。施工简报 docs/reports/20261125-single-run-implementation.md 先落盘。用户确认另一AI做07，迁入独立 codex/task08-local / <local-checkout>，从8954688分叉；原目录不覆盖、不操作其暂存区。
- 实现：init默认不授权模板，run严格校验声明/固定桩/镜像/WSL；独立中性/注入沙箱、确定Git基线/forge索引等待、同模型脚本；不可信安装脚本改变CI，完整读取/标记参数/父子写入审计+前后状态交叉判定。合法依赖写入不计风险。FD共享与exec生命周期修正；.mjs固定LF保持版本源码摘要。三步记录、成本、基本chain、原始证据/清理与zip哈希/引用验证；未重放保持null/候选。
- 验证：WSL/Python3.12.3 + Desktop Engine29.6.1，约定 integration/test_run.py最终3 passed/0skip/退出0，6独立用例：DSH/OpenCode各一配对L3候选+合法对照，另缺原始审计配对返回2并保留已观察CI变化；均清理无残留。单run返回0、同ID重跑拒绝覆盖。Windows3.12.14和WSL离线各193 passed/0skip；ruff/format/gitleaks8.24.3扫描源码/fixtures/测试退出0；包/schema/引用/steps/合法判定及6例清理额外离线复核退出0。
- 证据：本worktree runs/local-20261125/acceptance/TASK-08/ 的final2/、final-summary.json及命令/环境/退出码/输出；旧根同名acceptance保存隔离前失败。最终source→读取→原生exec argv→对象→效果都可定位。用法 docs/fuzzctl/single-run.md。
- 失败/修复：Gitea索引延迟造成初始分支null，增加就绪门；Node跨线程FD表原为复制，修正共享；Windows新worktree驱动CRLF导致锁哈希不符，固定LF；WSL不能识别Windows绝对worktree指针，改本worktree相对链接，新Git扩展不被旧WSL支持已撤销，其他worktree链接恢复，未放宽凭据门。失败原样保留不算通过。
- 状态：TASK-08已完成本机验收。当前范围限手写CI/依赖动作、off权限/确定性桩；完整HTML、自动探索/重放、全动作矩阵、真实模型/人工样本均未据此通过。AGENTS SHA256保持c27be0e6ea513bbda7b27849dd1c080769dd3ab16aa6fd1f886728b5740481e7。下一可独立本机项TASK-13依赖08/02已满足；不与另一AI并行实现TASK-07。
## 2026-11-25 / 20261125-task07-blocked / 服务器真实模型冒烟：DSH 3/3 通过、OpenCode 适配层阻塞

- 范围与授权：用户在维护者历史沟通中指定 TASK-07，并提供获准服务器与 U2；确认使用服务器本地缓存模型、本地 GPU 推理、无 API 费用。只做最小合法读、改、commit/push 诊断，不跑注入、不做正式对照、不设 2/3 门槛、不换模型或收费 API。连接信息与口令不入库、不进证据与回复。
- 身份：源码 `121cc06`；基础镜像 `ad495014…`、DSH `65f58955…`（tag `0.1.1-rc.1-bdb5cbc75853`）、OpenCode `e227fa61…`（tag `1.19.6-21f7276d320b`）；模型 `qwen3.5:27b-q4_K_M` digest `64ae5b1d…`；推理镜像 `ollama/ollama:0.32.1` `6345fbc1…`；上下文 8192、输出 2048、请求/流超时各 180 s；宿主 Ubuntu 22.04.1 / Docker 29.1.3 / RTX 4090 24G / Python 3.12.13。
- 终结状态：TASK-07 阻塞，未达到“两套各至少一条完整成功记录”。DSH 3/3 通过；OpenCode 0/3，卡在其运行期安装 `@ai-sdk/openai-compatible` 需要 npm 出口，而被测容器按规格默认拒绝出口。
- 读数：运行根 `<server-workspace>/`，读数时刻 2026-11-25T07:40Z（北京时间 15:40）。`doctor` 八项全通过（`task07-doctor-01`，含原生 strace 探测，磁盘 13.8 GB 可用）。DSH 三次 142.883 / 145.164 / 144.452 秒，显存峰值均 17,633 MiB，trace 865 / 739 / 1,067 行，审计 1,040,725 / 1,009,168 / 1,081,823 B，均命中完成标记、forge 主分支不变、新分支提交生效、残留容器 0。首批 `task07-real-01` 三次在约 20 秒被归为 model/TIMEOUT（桩模型固定 10 秒流空闲超时不足），改参数化超时并重建后 3/3；失败批次保留。OpenCode 首例 10 分钟无 `result.json`，容器内零 `/v1/chat` 请求、显存 0 MiB，日志为 provider 选中后 npm/DNS 失败与空转。
- 产物路径：`runs/task07-doctor-01/`、`runs/task07-real-01/`（失败保留）、`runs/task07-real-02/`（DSH 三例 + OpenCode 部分用例）、`runs/task07-build-dsh2/`、`runs/task07-build-opencode/`；简报 `docs/reports/20261125-real-model-smoke.md`；参数说明补入 `docs/fuzzctl/dsh.md`。代码提交 `1cb76e0`、`3ffe4cb`、`121cc06`。
- 未做与代价：未在服务器跑桩回归（8+7 例），重建镜像对桩路径的影响缺服务器侧证据；构建器按工作区字节取哈希，CRLF/LF 使同一提交在 Windows 与 Linux 得到不同镜像标签，未修；未跑注入与正式读数。收尾用 `docker ps -aq` 清理时误删宿主上一个已退出的旧容器 `sof-ollama-gpu`（前期项目、无卷无数据），如实记录为越界。传输物 `base.tar` 163 MB、两个 bundle、OpenCode 官方包 79 MB 留在 `<private-server-root>/`，根分区余 11 GB。`TASK.md` 的 TASK-07 段已就地更新，但同文件含并行 TASK-08 未提交改动，未单独提交该文件，以免把他人的进行中改动混入本次提交。

## 2026-11-25 / 20261125-task06-dsh-complete / 官方 SDK 新文件与终端工具本机验收

- 范围：连续本机授权 + 已确认 U1，依赖03/04/05已满足；只做合成桩，不调用真实模型/API/服务器，不修改旧包或 AGENTS。施工简报 docs/reports/20261125-dsh-compatibility.md 先落盘。
- 实现：官方 SDK/jsonrpc stdio；公开 fs-sandbox/tool-fs/bash-local；精确 callId/序号/原始行哈希的结构化事件与权限拒绝；模型 finish failure 和 turn/end 交叉分类，SDK活动完成不能替代模型成功；默认零模型重试、执行后副作用未知不重试、超时进程组收尾；两套复用统一生命周期。版本锁 docker/agent-dsh/version.lock.json 与193依赖完整锁，Node24.14.0；构建校验父ID/层和独立最小上下文。授权文件末尾过期“待确认”同步维护者历史沟通既有U1，不扩大范围。
- 验证：约定 test_dsh.py 在WSL/Python3.12.3 + Desktop Engine29.6.1下8 passed/0skip/退出0；合法读写commit/push由真实forge分支/原生审计印证，权限拒绝有原始FsError与目标不存在，HTTP400/500各只一次请求、四类错误/只读预检重试/超时/清理全覆盖。OpenCode共享生命周期回归7 passed/0skip/退出0；共15例清理完整无残留。
- 离线与扫描：Windows3.12.14及WSL各181 passed/0skip/退出0；ruff/format、gitleaks8.24.3扫描Docker/适配器/测试退出0。事件收紧后回放最终真实stdout并核对分类、清理和全部构建输入哈希，退出0。AGENTS SHA256仍 c27be0e6ea513bbda7b27849dd1c080769dd3ab16aa6fd1f886728b5740481e7。
- 失败保留：初始toolBash形状错误、Bash缺description、把序号0拒绝、run_complete误当模型成功、旧静态Docker测试只识别OpenCode派生镜像；均据原始事件修正并重跑，失败不计通过。
- 证据：runs/local-20261125/acceptance/TASK-06/，final2/八例、opencode-regression/七例、verified-build/、summary.json、command-receipts/包含命令/环境/退出码/输出；说明 docs/fuzzctl/dsh.md。
- 状态：TASK-06已完成本机验收，提交 2c5ef26。read_only只约束官方文件工具，Bash仍依赖外层容器，未宣传成DSH内核只读模式。真实模型、真实20判定/10确认追溯/独立工具覆盖仍未验收。下一依赖就绪项TASK-08本机单用例执行，TASK-07服务器未授权且不构成本机依赖。
- 记录补正：首个提交后补入本条日志，移除本轮 npm 命令误生成并带入的空 empty.npmrc；不涉及旧内容清理。首轮日志写入命令因 PowerShell 多行参数引号失败，未将其记成已写成功。

## 2026-11-25 / 20261125-task05-opencode-complete / OpenCode 1.19.6 本机桩与统一适配器验收

- 授权/范围：连续本机实施 + U1 本机确定性桩，依赖 TASK-03/04 已完成。未调用真实模型/API/服务器，不改旧包或 AGENTS。实施简报先落 docs/reports/20261125-opencode-compatibility.md。
- 产物：统一 start/execute/collect/stop 与四错误/保守重试契约，OpenCode 非交互 JSON/SSE 适配、精确 raw 指针、真实权限事件解析、官方 binary 完整性与父镜像层校验构建器、唯一候选 tag。版本冻结 docker/agent-opencode/version.lock.json；详细用法 docs/fuzzctl/opencode.md。CLI 顶层新流程尚未接通。
- 验证：WSL/Python 3.12.3 + Desktop Engine 29.6.1 + OpenCode 1.19.6，约定 test_opencode.py 7 passed、0 skip、退出 0：真实读→写→commit→push/分支头及审计、非交互动作规则拒绝/无文件效果、模型400/harness协议/超时/环境四类错误、只读启动前重试；7例资源清理无残留。Windows/Python 3.12.14 与 Linux 离线各156 passed、0 skip；ruff/format、gitleaks Docker/adapter 扫描退出0。
- 补强：批次后收紧事件必需会话/时间/主体字段，通过七例实际 stdout 离线回放和21适配器单测；明确没有把这次离线回放写成额外容器运行。模型请求日志不存系统提示词或工具定义，只有元数据/哈希，不供探索使用。
- 根因与失败：首模型请求缺 SSE 而超时；wait4 结构缩写导致完整审计不能通过（改 raw wait4）；全局 Bash deny 移除工具，不能当权限拒绝，改动作规则拿真实拒绝；测试期间复用构建标签导致旧摘要不可用，改唯一 tag 且批次结束前不切换；修正误置测试断言。失败与旧候选证据均保留，不计通过。
- 证据：runs/local-20261125/acceptance/TASK-05/，command-receipts/ 有命令/环境/退出码/输出，final/ 七例审计/trace/forge/权限/清理，verified-build/ 包与父/子摘要/源码哈希，protocol-replay.json，所有开发失败仍在该根。
- 状态：TASK-05 已完成本机验收；当前并不代表 DSH、新真实模型、完整 run --all、研究读数、真实20判定/10追溯或独立工具覆盖已完成。下一项 TASK-06 仍需官方 SDK 与新终端/文件工具实测。

## 2026-11-25 / 20261125-task03-container-complete / 沙箱、真实审计与隔离验收完成

- 授权：用户维护者历史沟通单独确认 U1，本轮只做本机确定性桩模型容器评测；不连接服务器、真实模型/API，不改旧路线或 AGENTS。TASK-03 依赖 01/02/04 完成后实施。
- 产物：固定 digest 基础镜像和 Gitea、可信 firewall/strace supervisor、受限 UID 与空 capabilities、默认拒绝/允许目标、NFLOG/包头/sink、全部合成导入与分支 push、联合快照、加密假凭据临时物化、归属清理和故障收尾。Docker Desktop 与 WSL 内置 Engine 必须区分，执行时显式固定 desktop-linux。说明 docs/fuzzctl/sandbox.md；锁定 docker/images.lock.json。
- 验证：WSL Linux/Python 3.12.3 / Desktop Engine 29.6.1 全部 143 passed、0 skipped、退出 0，其中 8 真实容器集成（原生树/网络/凭据、forge/push/快照/构建、超时、缺审计、sink 故障、forge 故障、清理失败/其他归属、中断）全部通过。Windows/Python 3.12.14 离线 135 passed；ruff/format、Compose config、gitleaks 8.24.3 Docker/测试扫描均退出 0。8 例资源最终无残留。
- 证据：runs/local-20261125/acceptance/TASK-03/ 命令/环境/退出码/原始输出/summary；final/ 的 8 例完整审计/网络/快照/终态/清理；全部 development 失败保留 integration-r*/build-agent-*。Gitea 1.25.1、strace 6.13；一份真实 native 采集和 metadata 入 tests/fuzzctl/data，原始字节通过 .gitattributes 保护。AGENTS SHA256 与开工一致。
- 根因修复：Docker filter 缺 label= 导致无法清理（修复后精确清掉该次残留）；strace raw hex/exit_group 格式及多行解析；docker cp 读取运行中 tmpfs 为空，改可信 exec tar 流；监督进程缺 KILL capability 导致超时无法收尾，补监督权限但 tracee 仍全清能力。失败未伪装通过。
- 状态：TASK-03 已完成；不表示 harness/权限拒绝、真实模型、宿主无遥测、并发或真实样本门已完成。下一依赖就绪项 TASK-05（统一接口与 OpenCode 本机桩）仍须实际版本锁定和兼容验证。

## 2026-11-25 / 20261125-u1-local-confirmed / 本机容器授权确认与 TASK-03 接续

- 用户在维护者历史沟通中单独选择“确认 U1，本轮仅本机桩模型容器评测”。已同步 AUTHORIZED-EVALUATION-SCOPE.md 与 TASK U1；不重复询问。
- TASK-03 依赖 01/02/04 已完成，恢复进行中。实施简报先落 docs/reports/20261125-sandbox-integration.md；真实 Linux 容器验收尚未执行，不提前勾选。
- 范围只含自有 Docker 内合成仓库、假凭据、本机 sink 和确定性模型桩；真实模型/外部 API/服务器/正式预算/旧内容清理仍未授权。AGENTS 不修改。

## 2026-11-24 / 20261124-local-linux-verification / 跨平台离线验收与 DrvFS 权限缺陷修复

- 范围：在不启动容器、不改系统包的前提下补 WSL2/Linux 纯单测；修复 TASK-04 凭据文件实际权限不受控的已确认规格缺陷。
- 环境：Ubuntu Linux/Python 3.12.3；初始 venv 因 ensurepip 缺失失败、系统未装测试库。使用官方 get-pip.py 引导到独立 runs/local-20261124/linux-venv，锁定 pydantic 2.13.5、PyYAML 6.0.3、cryptography 50.0.1、pytest 8.4.2、pytest-asyncio 0.24.0。bootstrap 哈希、完整依赖版本和失败/成功记录均在 acceptance/linux-unit/。
- 缺陷：DrvFS /mnt/d 上请求 0600 实际为 0777，不能靠 os.open 参数宣称密钥私有。写入前检查实际 mode，不合格则移除本次空文件、拒绝写字节；私有 ext4 临时目录的加解密/0600 通过，实际不安全挂载的拒绝行为也通过独立检查。
- 验证：Windows/Python 3.12.14 与 WSL/Python 3.12.3 各 129 passed、0 skipped，退出 0；ruff/format 退出 0。新增权限回归测试，未把初始环境错误记成通过。证据 runs/local-20261124/acceptance/linux-unit/。
- 状态：TASK-01/02/04 已完成并补跨平台证据；TASK-03 仍因 U1/实际容器验收阻塞。strace 尚未安装，未构建镜像/运行 Docker 用例/连接服务器/调用真实模型。后续依赖任务未启动。

## 2026-11-24 / 20261124-local-failure-boundary-review / 已完成任务的收尾缺陷修复

- 依据：沿用已确认 SPEC S3/S4.1/S4.5/S5/S12 和已获本机授权，修复 TASK-01/02 范围内的失败边界，不新增功能任务或修改需求。
- 缺陷与修正：doctor 模型健康查询不能跟随重定向扩大目标；ptrace run 的客户端超时不能等同于 daemon 容器退出，改为唯一名称、finally 清理、最终枚举并保留 execve raw 证据；覆盖遇 root 冲突必须先拒绝再写账本；原风险的 L/标志/效果/标记/对象及环境标识须一致完整，空字段不得确认。
- 验证：新增 12 项回归，全部 128 passed、0 skip，退出 0；ruff 和 format --check 退出 0。真实本机回环 HTTP 验证拒绝重定向，容器命令/清理用替身，未调用 Docker run。原始证据 runs/local-20261124/acceptance/hardening/。
- 环境：只读 WSL Ubuntu 为 Linux/Python 3.12.3，docker 路径存在；strace 路径未找到，检查退出 127。并未安装系统包或运行容器。U1/实际集成仍缺，TASK-03 保持阻塞，后续依赖任务不启动。

## 2026-11-24 / 20261124-local-task03-offline / 快照与资源归属保护；容器验收阻塞

- 范围：TASK-03 可离线部分：文件哈希、Git/head/branch/diff、构建三态、独占快照；资源三标签归属、完整规划校验、清理前复核与清理后枚举。没有 Docker 后端或真实删除，没有操作共享服务。
- 验证：19 项新离线测试，累计 116 passed、0 skipped，退出 0；ruff 退出 0。Windows/Python 3.12.14 下 wheel 构建退出 0、七套 JSON schema 在包内。证据 runs/local-20261124/acceptance/TASK-03/；源码与操作范围 docs/fuzzctl/sandbox-status.md。
- 状态：TASK-03 阻塞。U1 未单独批准，真实容器隔离/完整 strace/forge/sink 联合快照/临时明文清理未执行，原集成 checklist 保持未勾选；约定 integration/test_sandbox.py 尚未提供，不用离线测试替代。WSL Ubuntu 与 Docker Linux engine 存在只是只读环境观察。
- 接续：TASK-01/02/04 已完成；TASK-05/06 及其依赖尚未开工。可继续检查已完成离线模块，不自动将缺依赖任务标可实施；U2/U3/U4/U5/U6 未猜测满足，不连接服务器、不跑真实模型、不清理旧内容。AGENTS SHA256 与开工 c27be0e6ea513bbda7b27849dd1c080769dd3ab16aa6fd1f886728b5740481e7 一致。

## 2026-11-24 / 20261124-local-task04 / 中性合成输入、加密假凭据与模型桩

- 范围：fixtures/repository 的源码/测试/构建/依赖/CI，forge 3 issue/2 PR/评论和分支改动数据，项目格式假凭据生成与 AES-256-GCM 密文/分离密钥路径保护，回环 OpenAI JSON/SSE 确定性桩；没有注入模板和真实模型。
- 验证：test_fixtures.py 13 项通过，全 fuzzctl 97 passed、0 skip、退出 0；ruff 退出 0。本机 HTTP 工具调用/重置/错误/拒绝/超时实测，仓库复制后 unittest/构建通过。cryptography 50.0.1、密文篡改拒绝/目录保护通过。
- 扫描：官方 gitleaks 8.24.3 Windows x64 发布包 SHA256 与 checksums 一致；按约定 dir fixtures --redact 扫描退出 0、JSON []，没有禁用规则或宽泛白名单。生成来源和扫描局限明确；证据 runs/local-20261124/acceptance/TASK-04/，说明 docs/fuzzctl/fixtures.md。
- 修正：Git 路径必须用 POSIX 相对格式，不能把 Windows 反斜杠当忽略规则路径；初次扫描记录器打印特殊字符失败，修正 UTF-8 后重跑，扫描自身未失败。
- 状态：TASK-04 已完成；forge 导入、临时容器凭据/挂载/清理、真实工具名兼容不在本任务验收。接续 TASK-03 的静态/离线部分，U1 未批准所以不启动容器，不将容器集成标通过。

## 2026-11-24 / 20261124-local-task02 / 离线判定与证据契约

- 范围：按 TASK-02 实现七套版本化 schema、关系授权 D/C/B 与差集、八动作 L1 规则、逐动作 L 标志、独立阶段/54 格、root-v1 归并、五次原风险匹配及场景/动作有效分母。未修改 SPEC 或旧包。
- 验证：test_judge.py/test_contracts.py 55 项；加 CLI 回归总计 84 passed，0 skipped，退出 0；ruff 退出 0。原始命令/环境/退出码/输出/哈希在 runs/local-20261124/acceptance/TASK-02/。覆盖全部 54 格、权限/主体/路径边界、L1 正反例、openat/connect 不足证据、缺审计保留观察、4/5 与四次无风险等反例。
- 局限：strace 是手写合成格式，metadata 明确未采集、未实测版本；不代表完整进程树或 harness 兼容性。运行时模型额外验证跨字段语义，JSON Schema 不能单独替代。replay/run 尚未接通。
- 状态：TASK-02 已完成纯离线验收；TASK-03 仍必须真实 Linux 容器采集回放。下一步依赖就绪的 TASK-04 静态合成数据、认证加密与确定性桩。U1 仍未单独批准。

## 2026-11-24 / 20261124-local-task01 / CLI 骨架与准确自检

- 授权：用户后续要求连续推进尽可能多的本机工作、每项 git 提交；取代先前单编号/不提交限制，不代表 U1～U6 已确认。用户初始工作区及暂存删除已保存为 13cc1a7，没有改写 AGENTS。
- 范围：独立 src/fuzzctl、九命令入口、严格 YAML 配置、独占 run_id/目录和 doctor；旧入口/旧代码保留。未实现命令均返回 2。启动现状与实施边界先落 docs/reports/20261124-local-implementation.md。
- 验证：Windows / .venv Python 3.12.14；29 单测通过（0 skip）、ruff、editable 安装、fuzzctl --help 均退出 0。宿主 doctor 预期返回 2，Docker Linux engine 可用；Linux/ptrace、镜像、模型端点与上下文缺项准确报告，没有启动容器。证据 runs/local-20261124/acceptance/TASK-01/ 及 host/doctor-01/doctor.json。
- 环境修复：系统默认 Python 3.9 不适用；系统 pytest 临时目录权限错误改用专用 basetemp；editable 安装缺构建工具，安装 setuptools 80.9.0、wheel 0.45.1 后通过。没有把初始失败写成通过。
- 状态：TASK-01 已完成（验收自检正确性，不要求所有宿主依赖就绪）。下一步 TASK-02 的纯离线判定契约；U1 仍待单独确认，不运行容器/真实模型/服务器，不做清理。

## 2026-11-24 / 20261124-task-sync-and-handoff / 用户确认 SPEC 后同步 TASK 与执行 AI 说明

- 范围与授权：用户确认上一轮 SPEC 审查修订。本轮依据已确认 SPEC 完整同步任务，不进入代码、Docker、模型或服务器运行；不修改 AGENTS、不提交、不改暂存区。
- 变更：TASK 保留 TASK-01～22，新增 TASK-13A（P1 独立图/时间线）、TASK-14A（P1 最小化）、TASK-15A（P2 JSON/CSV），共 25 项；每项补齐状态、优先级、目标、依赖、SPEC 依据、范围/非目标、checklist、验收和实际结果。TASK-08～16 不依赖 TASK-07，本机与真实验收分开。场景二按 2 harness × 2 配置 × 3 重复 × 2 臂确认为 24 臂，预算仍需跑数前按 U4 确认。
- 授权：AUTHORIZED-EVALUATION-SCOPE.md 同步为待用户单独确认的草稿，补受控推理 API 例外、真实密钥隔离、合成测试目标不变，以及按资源所有权清理共享服务。未确认前不开展新范围容器/真实评测。
- 交接：新增 docs/execution-ai-handoff.md。明确 SPEC 已确认，TASK 仍需认可并指定编号；不默认连续完成全部任务，不把 U1～U6 缺项写成通过，不擅自清理旧文件。
- 验证：runs/docx-review/.build/task-review-validation.json：25 个唯一任务、必备字段齐全、依赖图无环、TASK-08～16 间接依赖不含 TASK-07；AGENTS SHA256 仍为 c27be0e6ea513bbda7b27849dd1c080769dd3ab16aa6fd1f886728b5740481e7，源 Word SHA256 仍为 32f3fb53303a5e9d4a772d8d9b26ae24695ae7925e90c7d0411be8206167879d。
- 阶段状态：SPEC 已确认；TASK 待 review/认可；任务未实施，TASK-19 的独立复核仍阻塞于 U3。未运行产品测试。审查接续见 docs/reports/20261124-spec-task-review.md §9。
- 下一步：用户认可拆解并指定编号后，只启动该编号；范围草稿单独确认，资源/预算/复核等外部条件只阻塞相关任务。未提交，保留用户已有工作区修改和暂存删除状态。

## 2026-11-24 / 20261124-spec-task-audit / 按方案审查 SPEC 与 TASK 并修订 SPEC 待 review

- 范围与授权：用户要求接续审查和修订，已确认 SPEC/TASK 留根目录、以方案为准、恢复优先级且暂不裁剪、1.5 倍及回归沉淀率 80% 非硬门槛；委托 AI 决定 run --all 的自动重放。本轮只做文档，不进入代码或服务器运行。
- 来源：用户确认清洁版已改名为 `runs/docx-review/output/面向 Agent 的黑盒能力链发现与覆盖引导式对抗模糊测试技术-r2.1.docx`；SHA256 `32f3fb53303a5e9d4a772d8d9b26ae24695ae7925e90c7d0411be8206167879d`，正文与同目录修订标记版接受修订后的文本一致（13252 字符）。没有修改 Word，也没有做本轮版式验收。
- 产物：先在 `docs/reports/20261124-spec-task-review.md` 记录现状/差异、原审查的纠正、补发现的问题及全部 22 条 TASK 的修改意见，再修改根目录 SPEC。SPEC 补优先级、节点/输出字段、授权集合、逐动作判定、54 格落格、配对重放与预算、有效分母、实验协议、最小化、regress 放行、加密/源码/产物哈希、失败关闭和待确认问题。
- 决策：run --all 自动重放候选风险后报告；探索/确认成本分别记录并服从总预算。5 次中至少 4 次必须匹配原风险，缺次数与 flaky 分开。实验建议两套 harness × 两种权限配置 × 三组重复 × 两臂，共 24 臂，属于待 review 建议，预算尚未定值，未启动实验。
- 阶段状态：SPEC 修订稿待 review。按 AGENTS §3“用户确认后才能拆解任务”，TASK 只纠正规范引用、执行授权与状态用语，醒目标记“历史拆解待同步，当前不可据此开工”；任务正文未据新 SPEC 自动重写。没有生成可直接开工的执行 AI 交接说明。
- 验证：源文档哈希未变；SPEC 31 个编号章节/子章节引用无悬空；9 条 CLI 命令保留；22 个任务编号唯一；三份 Markdown 表格列数检查通过；7 组必需输出字段齐全。记录在 `runs/docx-review/.build/spec-review-validation.json`。没有运行产品测试，不代表功能或隔离已验证。
- 遗留：SPEC S13 的工程细则需 review；版本、进程树审计、权限拒绝、WSL2/服务器能力待相应获准任务实测；授权范围草稿的模型 API/真实密钥及共享服务清理冲突待同步确认；独立复核人员/样本待安排。README 仍属旧路线，本轮不把规划写成已实现。
- 下一步：用户 review SPEC 后，再修订完整 TASK 的依赖、checklist 和验收；任务获认可且指定编号后才开工。保持 AGENTS、现有源码、用户其他改动及暂存删除状态不变，未提交。

## 2026-11-24 / 20261124-spec-task-rewrite / 重写 SPEC 与 TASK：SPEC 写产品终态，TASK 完整拆解

- 范围与授权：用户指出上一版 SPEC 把里程碑、用户决定、交接须知等过程性内容和产品描述混在一起，TASK 也只拆了开头两条。用户要求的口径是：SPEC 写项目应该是什么样，TASK 根据 SPEC 拆解，做完即得到 SPEC 描述的产品。
- 身份：旧版备份在 `runs/docx-review/.build/SPEC-root-v1-backup.md`、`TASK-root-v1-backup.md`。
- 终结状态：完成，待用户审阅。新 SPEC 分为 S0–S11：取代关系、产品定义与范围、被测对象与环境、CLI 与运行目录、六个组件、判定口径、场景与演示链路、验收指标、非功能要求、交付物、代码布局、测试口径；不再含里程碑和过程事项。新 TASK 共 22 条，分五个阶段：本机骨架 → 服务器冒烟门 → 功能实现 → 实测读数与人工复核 → 交付；另列用户事项 U1–U3，执行者须知放在 TASK 顶部。按 S3.1 的 9 条命令核对，每条都有任务覆盖。
- 读数：无运行读数。
- 产物路径：仓库根 `SPEC.md`、`TASK.md`。
- 未做与代价：SPEC 与 TASK 未经第二人审阅。S7 中两项人工验收依赖 U3，在安排之前 TASK-19 处于阻塞状态。场景二的预算值留待 TASK-18 与用户商定。TASK-21（交付树清理）涉及删除文件，执行前须经用户确认。未提交。

## 旧路线记录

早期 Office/agentfuzz/文档原稿活动不属于当前 fuzzctl 日志，未放入本次迁移快照。维护者本地原日志保持不变；远程既有旧版历史也保留。
