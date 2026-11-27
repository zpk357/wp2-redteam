# TASK-13A 实施简报

依赖 TASK-13 已完成，按连续本机授权实施P1。增加 report --standalone，不增加顶层命令；从同一已验证Chain生成graph.svg/timeline.html，保留节点/边/颜色和inferred虚线、相同ID/证据指针。资源内联，无CDN。独立SVG可直接查看并跳到同包报告的节点；独立时间线具备类型筛选、字段/证据片段和包内下载定位。时间缺失保持未知，不推测绝对顺序。

输出纳入本次manifest与zip，report.json单列P1产物。仍创建新run，不改原始证据；源错误时P0/P1均保留失败关闭。复用13的静态模板/转义/记录定位，避免另写不一致的判定层。验证用实际本机桩Chain与合成inferred/Unicode反例，离线Chrome打开两独立文件，核对ID、虚线、点击和资源请求。
