# 第三方依赖与来源

项目自有代码、文档及入库合成 fixtures 采用根 LICENSE 的 MIT 许可。第三方组件保留原许可证，本说明不替代组件随附的 license/notice。

运行时依赖见 `pyproject.toml`；Docker、Gitea、Node、OpenCode、DSH SDK 与依赖由 `docker/` 构建输入和版本锁记录，npm 许可见 `docker/agent-dsh/package-lock.json` 和版本锁。镜像及模型权重不随仓库分发；部署/再分发时需保留上游许可。

适配器基于公开 SDK/CLI。旧路线仅作历史参考，当前包不跨包依赖旧源码。gitleaks 为独立扫描工具，不包含其二进制。`tests/fuzzctl/data/` 的 metadata 区分合成与本项目原生 strace 捕获，示例报告是合成展示。模型使用和再分发遵循模型方许可，项目 MIT 不授予模型权重许可。
