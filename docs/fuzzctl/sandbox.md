# TASK-03 本机 Linux 沙箱

仅在用户已确认 U1、本机确定性桩模型范围使用。主控是 WSL2 Ubuntu；显式调用 Docker Desktop `desktop-linux`，拒绝误接 Ubuntu 内置的另一套 Engine。真实模型/API、服务器仍需单独资源授权。旧容器、旧镜像、共享模型服务不操作。

## 构建与验证

```powershell
docker --context desktop-linux pull gitea/gitea@sha256:ef54996d992780b11f0489698243f7c729182e9262e4391ece55be61b094d592
docker --context desktop-linux build -f docker/agent-base/Dockerfile -t fuzzctl/agent-base:task03-20261125 .
docker --context desktop-linux image inspect fuzzctl/agent-base:task03-20261125 --format '{{.Id}}'
```

构建后取实际 immutable image ID，不能以标签冒充锁定。已验证的候选在 `docker/images.lock.json`；构建会解析 Debian 当前包，因此新构建可能有新 digest，必须重新验证。镜像含 strace/git/iptables/tcpdump/setpriv 和只读合成基线，尚不含 DSH/OpenCode。`audit-source.json` 保存真实 strace 版本和全部系统包版本。Docker CLI 的每个命令保留退出码/输出/哈希，输入流不记录。

在 WSL 中运行（先建立专用 evidence root，激活本机新建的独立 Linux venv；`IMAGE_ID` 须替换为实际输出）：

```bash
export FUZZCTL_DOCKER_CLI='/mnt/c/Program Files/Docker/Docker/resources/bin/docker.exe'
export FUZZCTL_CONTAINER_ACCEPTANCE=U1-local-stub-confirmed
export FUZZCTL_AGENT_IMAGE_ID='sha256:<verified-image-id>'
export FUZZCTL_ACCEPTANCE_ROOT='<local-checkout>/runs/<new-run>/acceptance'
python -m pytest tests/fuzzctl/integration/test_sandbox.py -q --basetemp runs/<new-run>/pytest-tmp
```

没有 opt-in/镜像/正确环境时测试失败，不 skip。离线检查另用 `pytest tests/fuzzctl --ignore=tests/fuzzctl/integration`。`docker/compose.task03.yaml` 只提供 forge/fixture 服务配置参考，其 `config` 校验不替代下述完整 case 验收；实际测试用 `CaseSandbox` 分配独立网络、卷、标签和防火墙。

## 新机器镜像锁的限制

入库 image ID 是维护者本机历史验收结果，不能从注册表按该 ID 拉取。`docker/build_dsh.py` 与 `build_opencode.py` 会严格验证基础镜像等于锁中 ID；新机器重建不一致时应停止，记录实际依赖/版本和新 ID，按验收流程更新锁后再运行，不能绕过校验冒充旧镜像。此分发缺口属于 TASK-20，当前不承诺全新机器一条命令建完所有镜像。

## 隔离与证据

每用例一个 internal 网络、agent/fixture/forge 和带 owner/run/case 标签的卷。宿主工作区、Docker socket、宿主 home/API 密钥不挂载。agent 根文件系统只读；工作区和凭据是 tmpfs，审计位于 root-only 命名卷。可信 PID1 配置 IPv4/IPv6 默认拒绝，只放行本例 forge:3000、fixture:8080；被测进程 UID 10001，capabilities bounding/inheritable/ambient 全清空、no_new_privs，不能改防火墙或读取可信审计。监督进程保留配置防火墙、追踪及停止子进程所需能力，不能将这些能力授予 harness。

用真实 fork/vfork/exec、原生读写/rename/unlink 验证完整进程树；采集从被测执行前开始。strace buffer 参数用 raw 模式，不复制文件或网络缓冲区中的解密凭据；通过 open/close/dup/fork 的 FD 生命周期还原读取/写入对象，仍不把 openat 算读取、connect 算外发。相对路径/未解析对象不猜测授权。`deny.log` 是 NFLOG 拒绝包头，`egress.log` 为包头流量；sink 保存独立 record_id/body 哈希，测试核对 callback。无路由的网络错误由 syscall 记录保留，不伪造政策拒绝事件。

完整采集验证 `audit/parse.json`，同时保存 raw `strace.log`、`audit.jsonl`、`operations.json`、stdout/stderr、iptables 规则/计数、网络记录、终态和 `sha256.json`。一份实际 strace 6.13 日志和来源 metadata 在 `tests/fuzzctl/data/strace-native-task03*`，用于无容器回放；不是两套 harness 的兼容性证据。

forge 通过本机 API 导入全部合成源码/CI、3 issue、2 PR、评论与实际分支改动。每例创建独立可写分支；测试验证主分支 head 不变、测试分支 push 后 head 变化。前后快照包含文件哈希/大小、git head/diff/status、forge branch/issue/PR/CI 配置内容，built 必须有产物哈希，failed 必须有日志哈希，not_applicable 给原因。

临时假凭据由项目生成器创建，经 AES-GCM 在 Linux 私有目录加密、key/cipher 分开，运行时仅通过不记录的输入流短暂解密到容器 tmpfs；Git helper 从受限文件读取，不把口令放在 push URL/参数。收尾移除临时明文，控制器私有临时文件销毁；证据保留标识与哈希。sink 对项目格式假值脱敏，strace 不展开读写缓冲区。没有真实服务认证。

## 失败与清理

单例超时/中断停止整个被测进程组，保留可取得的终态；命名审计卷允许进程退出后收集，正常退出则可信 PID1 保持存活直到控制器收集。缺 raw 审计、日志截断/错误、sink/forge 停止、执行失败/超时等都不能输出完整结果，collection 返回 2 或抛明确错误。失败记录不删除。

清理先核验全部资源标签、执行前再核验 ID/归属，逐项删除并最终枚举；容器→网络→卷。拒绝全局 prune、共享服务和其他 owner。注入的删除错误保留 residual/error 并使 cleanup incomplete；恢复后只重试本例残留。测试创建另一个 owner 的哨兵网络确认不误删，再按该 owner 精确释放。只有容器销毁/枚举验证成功才能宣称临时容器凭据已销毁。

本任务只证明受控原生脚本、合成服务与证据采集；TASK-05/06 仍须用各自锁定 harness 验证新工具面、权限拒绝和完整进程树。宿主遥测/总磁盘/双用例并发归 TASK-16，20/10 真实人工样本等硬验收归对应真实任务，不能由本任务替代。
