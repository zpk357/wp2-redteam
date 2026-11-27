# fuzzctl 首次公开迁移

日期：2026-11-27。维护者明确授权本次无需 SPEC/TASK，直接更新公开仓库；MIT 由维护者选择。AGENTS 原样保留，没有新增发布任务。

从远程 main（694fae83）建立隔离分支，以维护者本地 0deef8f 的 fuzzctl 快照替换旧目录树。保留远程已有历史，不强推、不删除其他分支，不公开本地全部中间提交。原工作区和未跟踪交接原件保留。

发布包含 src/fuzzctl、tests/fuzzctl、fixtures、docker、scripts 与技术文档；新增 MIT、贡献/架构/状态/数据入口、Issue/PR 模板、只读权限离线 CI、自包含合成报告。更新十命令、权限/模式、早期 fixtures/replay 说明和 TASK-07/17 状态；不更改评测行为与验收规则。源码之外仅修复两处测试文件格式。

未发布：原始 runs/reports/data、模型权重、镜像 tar、运行密钥、服务器辅助、未跟踪旧交接原件、私有原始方案 Word 和旧路线恢复清单。技术历史中的连接信息和本机路径已整理，相对路径只是未分发证据标识。已有公开 Git 历史未被追溯改写。

维护者本地历史全 refs 扫描曾命中旧字段/常量与探针 key，未将该开发历史作为迁移提交的父历史；不以当前树扫描替代对既有公开历史的审计。候选与新提交另行扫描。原始报告、命令和完整验证回执留在维护者本地发布验收目录。

## 验证

- Windows/Python 3.12.14 原项目环境：383 passed in 22.06s，0 skip；ruff check/format 通过。
- 从候选 Git 树导出独立目录，创建不共享 site-packages 的全新 venv 后安装成功；在线依赖下载停滞，改用已缓存原始 wheel 的本地 wheelhouse 完成构建隔离和依赖解析，未修改上游包。首次 wheelhouse 的 colorama 多标签文件名处理有误导致解析失败，修正缓存文件名后安装通过；失败不计通过。
- 独立导出目录/新 venv：383 passed in 20.11s，0 skip；ruff 0.17.1 check/format 通过（96 files），pip check 无损坏依赖。新环境为 pydantic 2.14.4、PyYAML 6.0.4、cryptography 50.0.1、httpx 0.29.0、pytest 8.4.2。
- 十命令 help、init（execution_authorized=false）、合成示例生成均退出 0；入库与导出后的示例 evidence.zip 完整校验通过，HTML 无远程加载资源。
- Markdown 相对链接全部存在；当前文档的服务器连接/个人路径检查通过；AGENTS 与当前源码基线相同，src/fixtures/docker 无行为修改。
- gitleaks 8.24.3：候选快照及暂存新增改动扫描均退出 0、0 findings；检查命令故障未计通过。发布提交在推送前再按新增提交范围扫描。
- git diff --check 通过。本轮没有运行新 Docker/真实模型验收，也未验证新机器镜像重建；相关限制在 README/状态/沙箱手册保留。

GitHub Actions 是独立 Linux 环境检查，状态以远程工作流为准，不以本机通过冒充远程通过。最终发布提交及 CI 链接由发布完成回复给出。

## 首次远程检查与修正

首次发布提交 61de4f2 已更新 main。GitHub Actions 首次运行 46004428237 安装成功，离线检查 249 passed / 134 setup errors，原因是新 checkout 中 runs/ 尚未创建，而 pytest 的 basetemp 父目录必须存在。维护者本机此前的 init 已创建该目录，独立导出目录也有示例产物，未覆盖“直接从全新 checkout 跑 CI”这一顺序。现为 CI 显式创建 runs，并在贡献指南的直接测试入口补同样准备；未更改断言、减少测试或改产品判定。修正后状态以对应新运行结果为准。
