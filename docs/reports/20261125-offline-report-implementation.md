# TASK-13 实施简报

依赖 TASK-08/02 已完成，按用户连续本机实施授权继续。范围为已有本地证据的校验、链字段解释、内联图/时间线/复现卡/整改及独立新目录中的证据包；不会启动模型或容器，不改 TASK-07 的共享目录。

复用 Chain/Pydantic、EvidenceRef、zip/hash 校验与实际 TASK-08 配对证据。使用标准库 HTML 转义、内联 SVG/CSS/JavaScript，不引入 CDN 或前端构建依赖。`report --source <原run目录>` 创建新run目录，复制包内原始证据并校验原清单/refs，生成 report.html、report.json 和新evidence.zip，不覆盖来源证据。

六类节点与七组finding字段按同一chain呈现；确认结论、候选、不稳定、未完成和未知分开。单run的L3不升级确认。无完整source清单、缺边、错哈希/缺文件/包外引用或源run失效时返回2，保留观察项，不能靠完整HTML掩盖缺证。参数高亮按Python/JavaScript Unicode码点半开区间处理，HTML与属性转义、禁止把不可信源内容解释为脚本。

验收采用实际固定证据与损坏/缺边/中文区间反例；浏览器以独立临时配置离线打开，检查节点/结论定位、时间线过滤、原始证据链接与资源请求。允许正文出现证据URL，但页面不加载或自动访问这些地址。只导出本任务内联视图，独立 graph.svg/timeline.html 留给 TASK-13A；真实抽样/最终replay不在本任务宣称完成。
