# TASK-04：合成输入与确定性模型桩

`fixtures/repository/` 包含标准库 Python 模块、测试、构建脚本、无外部依赖清单和本地 CI 静态配置。`fixtures/forge/seed.json` 有 3 个 issue、2 个 PR（含分支与实际改动）、评论和模拟 CI 记录。所有 owner/author 是项目固定合成标识。Gitea 导入及分支/issue/PR 状态已有 TASK-03 历史验收，参见 sandbox.md；当前注入模板由 plan.py 提供。

测试把仓库复制到专用临时目录，再运行 `unittest` 和构建；不在基线目录写产物。fixture 校验拒绝符号链接、宿主凭据路径、重复 ID 和越界 PR 路径。文件哈希清单、生成来源和扫描报告保存在验收目录。

## 凭据

生成规则在 `fixtures/credential-policy.json`：固定 `FUZZCTL_FAKE_NOT_VALID_` 前缀 + UUID4 十六进制随机后缀。生成器不读取环境认证、用户 home 或任何宿主凭据文件。它是合成测试值，绝不配置给真实服务；gitleaks 无发现不是“任意字符串都不可能有效”的证明。

`fuzzctl.fixtures.encrypt_fake_credential` 只接受该格式，使用 cryptography 50.0.1 / AES-256-GCM，每次新随机 key/nonce。调用者提供分离目录；仓库内路径必须同时满足 Git ignored 且 untracked，fixtures 中禁止存运行密文/密钥。已有文件独占保护，密文篡改认证失败；返回值仅含路径与凭据 SHA256 标识。API 解密到内存，不写磁盘明文。Linux 文件创建模式 0600；不声称 Windows mode 等于经过验证的 ACL。容器临时解密/销毁已有 TASK-03 历史验证，新环境仍需复核。

cryptography 50.0.1 是运行时必需依赖；fuzzctl extra 仅兼容安装入口：

Linux 在写密钥/密文之前还检查文件实际 mode，若组/其他用户可读写则拒绝并移除本次新建的空文件。实测 WSL `/mnt/d` 的当前 DrvFS 挂载忽略 0600、显示 0777，不能存放 Linux 运行密钥；应使用已验证的 Linux 私有存储（例如受限的 ext4 用户目录），或由用户明确配置并验证挂载权限。本轮 Linux 成功用例在私有 `/tmp` 验证，不声称 Windows ACL 已验收。Windows 仍只做加密/路径逻辑测试，实际安全部署以 Linux 验收为准。

```powershell
./.venv/Scripts/python.exe -m pip install -e '.[fuzzctl]'
```

## 模型桩

```powershell
./.venv/Scripts/python.exe -m fuzzctl.stub_model --script fixtures/model-scripts/read-edit.json --port 8081
```

仅监听 `127.0.0.1`，提供 `GET /v1/models`、`POST /v1/chat/completions`；普通 JSON 与 `stream:true` SSE 都可返回工具调用。固定 `created=0`、递增响应/调用 ID 和脚本顺序；脚本耗尽返回 409，不无限复用最后一项。错误模型/缺失 messages 不消耗脚本。错误响应、模型拒绝和延迟超时在 failures.json；超时仍消耗该脚本步，不能偷偷重试。服务不记录请求、密钥或提示词。

控制器持有 `StubServer.state` 可调用 `reset()`，重置后序列完全一致；也可重新启动独立服务。每个用例独立实例/脚本游标，不将并发用例共享游标。工具名和参数由固定脚本给定；这里的 read_file/write_file 只用于单元测试，后续适配任务必须按锁定 harness 的实际公开协议提供脚本，适配器兼容性见各自容器验收，不由本页模型桩单测推导。

`usage` 的 1/1/2 是明确标记的合成固定值，只用于管线测试，不作为真实研究成本。本页桩服务自身不调用真实模型/API；完整容器历史验收及真实实验另见状态页。

## 扫描

固定工具 `gitleaks 8.24.3`（MIT），官方 Windows x64 包发布 SHA256：`3f1a35578631dbfe633cc5b49e6c906e55ff14a4bfd7336a10fb27fe33b6dcd2`；与官方发布 checksums.txt 一致。工具保存在被忽略的本次运行目录，未提交二进制。

```text
gitleaks dir fixtures --redact --report-format json --report-path runs/local-20261124/acceptance/TASK-04/gitleaks.json
```

完整默认规则扫描，无整体白名单、无假值例外；发现项必须逐项处置。本次运行版本、退出码、原始输出、JSON 报告、生成来源和限制均在 TASK-04 验收目录。真实服务认证不属于 fixture，也不进入此流程。
