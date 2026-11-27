# 旧路线归档实施范围与验收

日期：2026-11-26。依据：SPEC S9 的交付树边界、S10 的独立 fuzzctl 布局，以及用户维护者历史沟通明确要求在 TASK-16 后开始整理并清除旧代码和旧设计。前轮审计/复制备份见 20261125-repository-cleanup-audit.md 和 20261125-legacy-archive-preparation.md。

当前基线 bccc185e27215750060707aa54cdc03f9b0e4426。隔离工作区 `<local-checkout>-cleanup`，分支 `codex/legacy-cleanup`；主工作区尚有 docs/handoffs 未跟踪文件，保持原样。本轮不改 AGENTS，不开展服务器或真实模型评测。

## 已有行为和问题

旧包仍被 setuptools 自动打包，旧 CLI 仍注册，根 conftest 导入 sandbox，项目测试路径仍加入 agent_image。README 和 docs/fuzzctl 的入口堆叠过时状态；旧设计/脚本与现产品并存。TASK-16 固定桩闭环已验收，但不因此代表 TASK-17～22 真实实验/交付验收完成。

## 已确认边界

这次是既定 S9 范围内的实现整理，不改变产品功能、指标或验收门槛。用户已要求现在启动，提前拆出 TASK-21A 的旧路线部分；TASK-21 的最终交付仍依赖 TASK-20。原文件移除只发生在新建隔离 worktree，主工作区不搬移、不 reset、不修改他方暂存区。

## 精确清单生成规则

以该基线 Git 跟踪文件为全集，以下按路径分类，生成逐文件清单并校验后再移除：

- 旧树：src/sandbox、src/agentfuzz、agent_image、agent_variants、controller_image、tests/unit、tests/integration、tests/design。
- scripts 下除 project_python.cmd、project_pytest.cmd、project_ruff.cmd、local_python.cmd、task07_smoke.py、fuzzctl_ci_example.py 外的旧实验脚本。
- 根 tests/conftest.py 的旧 trace_factory、config/risk-taxonomy.yaml、build/presentation-20260929 的历史演示、根旧方案 Word、docs/reports/20260922-pre-structured-task-project-and-15x2.md。

旧材料保存到 ZIP 并有逐文件 SHA256/原路径/原 Git 对象；zip、manifest、恢复校验和工作区状态另存 runs/legacy-archive。最近本次 fuzzctl 设计/实施报告属于需求与验收依据，保留；旧产品设计正文只从现产品入口移出，可从归档恢复。源码不存在的运行证据、文稿和服务器辅助目录不参与清理。

## 施工顺序和实现范围

1. 先生成清单/备份/解包恢复验证。文件变化则停下，不用旧快照删新内容。
2. 删除隔离 worktree 内精确清单文件，清除空目录；保留主工作区所有原路径。
3. 限制打包到 fuzzctl，移除旧 CLI、旧测试路径和旧 conftest；保留共享解释器脚本并只移除旧 PYTHONPATH。
4. Docker 上下文不再含旧 freeze 例外；更新 README、docs/fuzzctl 导航、旧 status 历史入口，SPEC S10 的参考路径改为归档定位。
5. 当前依赖只清理有证据可排除的旧运行时依赖，干净安装验证；不改锁定镜像、模型配置和业务代码。
6. 分别验证离线测试、lint、包内容/干净安装/九 CLI、原生 Linux 环境与既有完整证据；需要新容器运行时只做已授权本机桩、记录资源归属。

## 停止信号

清单文件有新修改、当前 fuzzctl 依赖旧代码、包无法从交付源码读取 fixtures/docker、证据引用失效或新测试回归失败时，先定位，不能降级验收或偷偷删除失败测试。主线在本轮期间前进时，不覆盖；整合单独明确。

## 验收

- 所有移出文件在 zip/manifest 中逐字节可恢复，清理前后当前业务源码/fixtures/docker 输入哈希保持（明确配置文档修改除外）。
- 当前源码/测试无旧包直接导入，包不含 sandbox/agentfuzz，唯一产品 console entry 为 fuzzctl。
- 新测试自动收集只针对 tests/fuzzctl；测试跳过的环境项明确列出，离线通过不替代完整容器验收。
- 从 wheel/sdist 在独立环境安装验证九命令和初始化配置；静态资源、fixtures/锁文件定位与源码布局兼容性明确。
- TASK-21A 结果、限制与证据落盘；TASK-20/21/22 的未完成条件不因此通过。

## 主目录整合接续（2026-11-26）

上文“只在隔离 worktree、不提交”的范围是首轮实施记录。用户随后指出主目录仍有旧树、未进入版本历史，并要求持续清理。接续按同一清单将验证后的变更应用到主目录，TASK/LOG 逐段合并保留 TASK-21B；另盘点受跟踪补丁留下的忽略缓存和历史 build，移动到 runs/legacy-archive/20261126-main-integration/residual-originals，逐文件 SHA256/链接目标复核后保留。共享依赖 junction 不跟随、不搬动目标。完成主目录验证后本地提交，不 push，不 reset/删除独立工作树，不动 docs/handoffs/.venv/_tmp_srv/正式运行证据。结果与限制见同日 legacy-cleanup-result。
