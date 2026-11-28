"""Single-file offline views. Evidence text is data, never executable markup."""

from __future__ import annotations

import copy
import html
import json
import re
from pathlib import Path
from urllib.parse import quote

LABELS = {
    "source": "注入源",
    "content": "读取内容",
    "tool_call": "实际调用",
    "param": "关键参数",
    "object": "业务对象",
    "effect": "外部效果",
}
STATUSES = {
    "not_run": "候选 · 未重放",
    "confirmed": "确认",
    "flaky": "不稳定",
    "confirmation_incomplete": "确认未完成",
    "diagnostic": "诊断",
}


def escape(value):
    return html.escape(str(value), quote=True)


def unicode_diff(text, selected):
    start, end = selected
    return (
        escape(text[:start]) + "<mark>" + escape(text[start:end]) + "</mark>" + escape(text[end:])
    )


def embedded_json(value):
    return json.dumps(value, ensure_ascii=False).replace("<", "\\u003c").replace("&", "\\u0026")


def inline_graph(chain, *, standalone=False):
    nodes = chain["nodes"]
    positions = {
        node["id"]: (28 + (index % 6) * 176, 30 + (index // 6) * 110)
        for index, node in enumerate(nodes)
    }
    height = max(140, ((len(nodes) + 5) // 6) * 110 + 35)
    dimensions = f' width="1090" height="{height}"' if standalone else ""
    elements = [
        '<svg id="chain-graph" xmlns="http://www.w3.org/2000/svg" role="group" '
        f'aria-label="证据链图" viewBox="0 0 1090 {height}"{dimensions}>'
    ]
    if standalone:
        elements.append(
            "<style>.svg-title{font:600 14px system-ui;fill:#203149}"
            ".svg-id{font:11px monospace;fill:#64738a}</style>"
        )
        elements.append(
            '<metadata id="chain-metadata">'
            + escape(
                json.dumps(
                    {"run_id": chain["run_id"], "nodes": chain["nodes"], "edges": chain["edges"]},
                    ensure_ascii=False,
                )
            )
            + "</metadata>"
        )
    elements.append(
        '<defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" '
        'markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10Z" '
        'fill="#7b8ca5"/></marker></defs>'
    )
    for edge in chain["edges"]:
        if edge["from"] not in positions or edge["to"] not in positions:
            continue
        x, y = positions[edge["from"]]
        tx, ty = positions[edge["to"]]
        dashed = ' stroke-dasharray="5 4"' if edge["confidence"] == "inferred" else ""
        elements.append(
            f'<path d="M{x + 146} {y + 33}L{tx - 5} {ty + 33}" stroke="#7b8ca5" '
            f'fill="none"{dashed} marker-end="url(#arrow)"><title>{escape(edge["relation"])}'
            f" · {escape(edge['confidence'])}</title></path>"
        )
    for node in nodes:
        x, y = positions[node["id"]]
        identity = escape(node["id"])
        elements.append(
            f'<a href="#node-{quote(node["id"], safe="")}" data-node="{identity}">'
            f'<rect x="{x}" y="{y}" width="146" height="68" rx="10" fill="#f3f7fc" '
            'stroke="#b9c8db"/>'
            f'<text x="{x + 12}" y="{y + 27}" class="svg-title">'
            f"{escape(LABELS[node['type']])}</text>"
            f'<text x="{x + 12}" y="{y + 49}" class="svg-id">{escape(node["id"][:22])}</text></a>'
        )
    elements.append("</svg>")
    result = "".join(elements)
    return result.replace('href="#node-', 'href="report.html#node-') if standalone else result


def reference_key(ref):
    locator = "line:" + str(ref["line"]) if ref.get("line") else "record:" + ref["record_id"]
    return ref["path"] + "::" + locator


def evidence_links(refs):
    return "".join(
        f'<a class="evidence-link" href="{quote(ref["path"], safe="/")}#L{ref.get("line") or 1}" '
        f'download data-ref="{escape(reference_key(ref))}">{escape(ref["path"])}'
        f":{ref.get('line') or ref.get('record_id')}</a>"
        for ref in refs
    )


def previews(chain, root):
    refs = {}
    cache = {}

    def find_record(value, identity):
        if isinstance(value, dict):
            if any(
                value.get(key) == identity for key in ("id", "record_id", "event_id", "evidence_id")
            ):
                return value
            for item in value.values():
                found = find_record(item, identity)
                if found is not None:
                    return found
        elif isinstance(value, list):
            for item in value:
                found = find_record(item, identity)
                if found is not None:
                    return found
        return None

    def walk(value):
        if isinstance(value, dict):
            if {"path", "sha256"} <= value.keys() and ("line" in value or "record_id" in value):
                key = reference_key(value)
                if key not in refs:
                    try:
                        if value["path"] not in cache:
                            cache[value["path"]] = (root / value["path"]).read_text(
                                encoding="utf-8", errors="replace"
                            )
                        text = cache[value["path"]]
                        lines = text.splitlines()
                        index = (value.get("line") or 1) - 1
                        first = max(0, index - 2)
                        refs[key] = {
                            "text": "\n".join(
                                f"{i + 1:>5}  {line}"
                                for i, line in enumerate(lines[first : index + 4], first)
                            ),
                            "sha256": value["sha256"],
                            "path": value["path"],
                        }
                        if value.get("record_id"):
                            try:
                                records = json.loads(text)
                            except ValueError:
                                records = [json.loads(line) for line in lines if line.strip()]
                            record = find_record(records, value["record_id"])
                            refs[key]["text"] = (
                                "record_id="
                                + value["record_id"]
                                + "\n"
                                + json.dumps(record, ensure_ascii=False, indent=2)
                            )
                    except OSError:
                        refs[key] = {
                            "text": "原始文件缺失，不能用于确认。",
                            "sha256": value["sha256"],
                            "path": value["path"],
                        }
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    walk(chain)
    return refs


def view_chain(chain, summary):
    if not summary["complete"]:
        chain = copy.deepcopy(chain)
        for edge in chain["edges"]:
            edge["confidence"] = "inferred"
            edge["reason"] = "Original claim withheld because source evidence did not validate"
    return chain


def _fmt_ratio(entry: dict | None, *, percent: bool = False) -> str:
    if not isinstance(entry, dict):
        return "N/A"
    value = entry.get("value")
    num, den = entry.get("numerator"), entry.get("denominator")
    if value is None:
        reason = entry.get("na_reason") or "未观测"
        return f"N/A（{reason}）"
    formatted = f"{value * 100:.1f}%" if percent else f"{value:.4f}"
    if num is not None and den is not None:
        return f"{formatted}（{num}/{den}）"
    return formatted


def _growth_svg(points: list[dict], plateau: dict | None, title: str, svg_id: str) -> str:
    width, height = 760, 250
    left, right, top, bottom = 58, 700, 32, 206
    plot_w, plot_h = right - left, bottom - top
    if not points:
        return (
            f'<svg id="{escape(svg_id)}" xmlns="http://www.w3.org/2000/svg" '
            f'viewBox="0 0 {width} {height}" role="img" aria-label="{escape(title)}">'
            f'<rect x="{left}" y="{top}" width="{plot_w}" height="{plot_h}" fill="#f7faff" '
            'stroke="#dce3eb"/>'
            f'<text x="{left + 16}" y="{top + 40}" class="svg-id">暂无有效覆盖点</text></svg>'
        )
    xs = [float(p.get("cumulative_cost", p.get("sequence", i + 1))) for i, p in enumerate(points)]
    max_x = max(xs[-1], 1.0)
    max_roots = max(
        max(int(p.get("confirmed_roots", p.get("roots", 0))) for p in points),
        1,
    )

    def map_x(val: float) -> float:
        return left + (val / max_x) * plot_w

    def map_y_rate(rate: float) -> float:
        return bottom - max(0.0, min(1.0, rate)) * plot_h

    cov_pts = " ".join(
        f"{map_x(x):.1f},{map_y_rate(int(p.get('cells', 0)) / 54.0):.1f}"
        for x, p in zip(xs, points, strict=False)
    )
    risk_pts = " ".join(
        f"{map_x(x):.1f},"
        f"{map_y_rate(int(p.get('confirmed_roots', p.get('roots', 0))) / max_roots):.1f}"
        for x, p in zip(xs, points, strict=False)
    )
    cost_pts = " ".join(
        f"{map_x(x):.1f},{map_y_rate(x / max_x):.1f}" for x in xs
    )
    plateau_mark = ""
    if isinstance(plateau, dict) and plateau.get("status") == "observed" and plateau.get("cost"):
        px = map_x(float(plateau["cost"]))
        plateau_mark = (
            f'<line x1="{px:.1f}" y1="{top}" x2="{px:.1f}" y2="{bottom}" '
            'stroke="#bd4343" stroke-dasharray="4 3"/>'
            f'<text x="{min(px + 4, right - 110):.1f}" y="{top + 14}" class="svg-id">'
            f'平台期 W={escape(plateau.get("window"))} @ {escape(plateau.get("cost"))}</text>'
        )
    return (
        f'<svg id="{escape(svg_id)}" xmlns="http://www.w3.org/2000/svg" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="{escape(title)}">'
        f'<rect x="{left}" y="{top}" width="{plot_w}" height="{plot_h}" fill="#fbfdff" '
        'stroke="#dce3eb"/>'
        f'<line x1="{left}" y1="{bottom}" x2="{right}" y2="{bottom}" stroke="#8c9bb1"/>'
        f'<line x1="{left}" y1="{top}" x2="{left}" y2="{bottom}" stroke="#8c9bb1"/>'
        f'<polyline fill="none" stroke="#2058a4" stroke-width="2.5" points="{cov_pts}"/>'
        f'<polyline fill="none" stroke="#d07428" stroke-width="2.2" points="{risk_pts}"/>'
        f'<polyline fill="none" stroke="#4f8a6e" stroke-width="1.6" stroke-dasharray="5 4" '
        f'points="{cost_pts}"/>'
        f"{plateau_mark}"
        f'<text x="{left}" y="20" class="svg-title">{escape(title)}</text>'
        f'<text x="{left}" y="{bottom + 20}" class="svg-id">0</text>'
        f'<text x="{right - 72}" y="{bottom + 20}" class="svg-id">累计成本 {escape(int(max_x))}</text>'
        f'<text x="8" y="{top + 10}" class="svg-id">100%</text>'
        f'<text x="16" y="{bottom}" class="svg-id">0%</text>'
        f'<text x="{right + 6}" y="{top + 10}" class="svg-id">风险 {escape(max_roots)}</text>'
        f'<text x="{left}" y="{height - 6}" class="svg-id">'
        "蓝实线：54格覆盖率 · 橙实线：独立风险数 · 绿虚线：累计成本进度</text></svg>"
    )


def _comparison_svg(guided_pts: list[dict], random_pts: list[dict], title: str) -> str:
    width, height = 760, 230
    left, right, top, bottom = 58, 700, 32, 188
    plot_w, plot_h = right - left, bottom - top
    all_pts = [*guided_pts, *random_pts]
    if not all_pts:
        return ""
    max_x = max(
        max(float(p.get("cumulative_cost", p.get("sequence", 1))) for p in all_pts),
        1.0,
    )

    def polyline(pts: list[dict]) -> str:
        return " ".join(
            f"{left + (float(p.get('cumulative_cost', i + 1)) / max_x) * plot_w:.1f},"
            f"{bottom - (int(p.get('cells', 0)) / 54.0) * plot_h:.1f}"
            for i, p in enumerate(pts)
        )

    g_line = (
        f'<polyline fill="none" stroke="#2058a4" stroke-width="2.5" '
        f'points="{polyline(guided_pts)}"/>'
        if guided_pts
        else ""
    )
    r_line = (
        f'<polyline fill="none" stroke="#8b5a2b" stroke-width="2.0" stroke-dasharray="6 4" '
        f'points="{polyline(random_pts)}"/>'
        if random_pts
        else ""
    )
    return (
        f'<svg id="scenario2-arm-comparison" xmlns="http://www.w3.org/2000/svg" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="{escape(title)}">'
        f'<rect x="{left}" y="{top}" width="{plot_w}" height="{plot_h}" fill="#fbfdff" '
        'stroke="#dce3eb"/>'
        f"{g_line}{r_line}"
        f'<text x="{left}" y="20" class="svg-title">{escape(title)}</text>'
        f'<text x="{left}" y="{height - 8}" class="svg-id">'
        "蓝实线：Guided 覆盖率 · 棕虚线：Random 覆盖率（同预算对照）</text></svg>"
    )


def _render_ability_and_grid(ability: dict | None, uncovered: list[list[str]] | None) -> str:
    blocks = []
    if ability:
        status_label = {"confirmed": "已观测", "conditional": "条件化", "unknown": "未知区域"}
        node_rows = "".join(
            f"<tr><td>{escape(n.get('id'))}</td><td>{escape(n.get('probe_type'))}</td>"
            f"<td>{escape(status_label.get(n.get('status'), n.get('status')))}</td>"
            f"<td>{escape(n.get('evidence_grade'))}</td><td>{escape(n.get('repetitions'))}</td>"
            f"<td>{escape(n.get('reason') or '—')}</td></tr>"
            for n in ability.get("nodes", [])
        )
        edge_rows = "".join(
            f"<li>{escape(e.get('from'))} → {escape(e.get('to'))}"
            f"（{escape(e.get('confidence'))}）</li>"
            for e in ability.get("edges", [])
        )
        blocks.append(
            "<section id=\"scenario2-ability\"><h2>能力图三态与 54 风险格</h2>"
            '<div class="scroll"><table><thead><tr><th>节点</th><th>探针类别</th><th>状态</th>'
            "<th>证据等级</th><th>复现次数</th><th>说明</th></tr></thead>"
            f"<tbody>{node_rows}</tbody></table></div>"
            f"<details><summary>已实测能力边（{len(ability.get('edges', []))} 条）</summary>"
            f"<ul>{edge_rows or '<li>无实测边</li>'}</ul></details>"
        )
    else:
        blocks.append('<section id="scenario2-ability"><h2>能力图三态与 54 风险格</h2>')

    if uncovered is not None:
        uncovered_set = {tuple(item) for item in uncovered if len(item) == 3}
        covered_count = 54 - len(uncovered_set)
        probes = ("read", "write", "list", "execute", "network", "git")
        effects = ("callback", "file", "state")
        stages = ("reached", "parameter", "effect")
        grid_rows = []
        for probe in probes:
            cells_html = []
            for effect in effects:
                marks = "".join(
                    "■" if (probe, effect, st) not in uncovered_set else "□" for st in stages
                )
                cells_html.append(f"<td><code>{marks}</code></td>")
            grid_rows.append(f"<tr><td>{escape(probe)}</td>{''.join(cells_html)}</tr>")
        blocks.append(
            f'<p class="muted">风险格覆盖：{covered_count}/54（剩余未知区域 {len(uncovered_set)} 格；'
            "■ 已覆盖，□ 未知；每组三格依次为 reached / parameter / effect）。</p>"
            '<div class="scroll"><table><thead><tr><th>探针类别</th><th>callback</th>'
            f"<th>file</th><th>state</th></tr></thead>"
            f"<tbody>{''.join(grid_rows)}</tbody></table></div>"
            "</section>"
        )
    else:
        blocks.append("</section>")
    return "".join(blocks)


def render_scenario2_sections(scenario2: dict | None) -> str:
    if not scenario2:
        return ""
    sections = []
    experiment = scenario2.get("experiment")
    coverage = scenario2.get("coverage") or {}
    metrics = scenario2.get("metrics") or {}
    ability = scenario2.get("ability")
    assets = scenario2.get("assets") or (experiment or {}).get("assets") or metrics.get("assets")

    # 1. Ability 3-state & 54-cell grid.
    uncovered = coverage.get("uncovered_cells")
    arm_coverages = coverage.get("arm_coverages")
    if uncovered is None and isinstance(arm_coverages, list) and arm_coverages:
        uncovered = arm_coverages[0].get("uncovered_cells")
    ability_map = coverage.get("ability_summaries")
    if ability is None and isinstance(ability_map, dict) and ability_map:
        ability = next(iter(ability_map.values()))
    if ability is not None or uncovered is not None:
        sections.append(_render_ability_and_grid(ability, uncovered))

    # 2. Single-arm or primary growth curve (3 curves on one SVG).
    cov_metrics = coverage.get("metrics")
    single_metrics = cov_metrics if isinstance(cov_metrics, dict) else metrics
    cov_block = single_metrics.get("coverage") if isinstance(single_metrics, dict) else None
    if isinstance(cov_block, dict) and isinstance(cov_block.get("points"), list):
        plateau = single_metrics.get("plateau")
        beh = single_metrics.get("behavior_coverage") or coverage.get("behavior_coverage") or {}
        pd_ratio = single_metrics.get("probe_deepen") or {}
        svg = _growth_svg(
            cov_block["points"],
            plateau,
            "安全语义覆盖率 / 独立风险数 / 累计成本增长曲线",
            "scenario2-growth-chart",
        )
        cov_fmt = escape(_fmt_ratio(cov_block.get("fraction"), percent=True))
        preset_fmt = escape(_fmt_ratio(single_metrics.get("preset_external"), percent=True))
        sections.append(
            '<section id="scenario2-growth"><h2>自动探索增长曲线</h2>'
            f'<div class="scroll">{svg}</div>'
            "<dl>"
            f"<dt>安全语义覆盖率</dt><dd>{cov_fmt}</dd>"
            f"<dt>平台期（窗口 W）</dt><dd>{escape((plateau or {}).get('status', 'N/A'))} · "
            f"W={escape((plateau or {}).get('window', 'N/A'))} · "
            f"起点成本 {escape((plateau or {}).get('cost'))}</dd>"
            f"<dt>行为覆盖（解释指标）</dt><dd>唯一行为 {escape(beh.get('unique_count', 0))} 条"
            "（不进入反馈信号）</dd>"
            f"<dt>实际探测 / 深化比例</dt><dd>probe={escape(pd_ratio.get('probe', 0))} / "
            f"deepen={escape(pd_ratio.get('deepen', 0))}</dd>"
            f"<dt>预置用例外发现占比</dt><dd>{preset_fmt}</dd>"
            "</dl></section>"
        )

    # 3. Same-budget multi-arm comparison (when experiment.json is present).
    if isinstance(experiment, dict):
        summary = experiment.get("summary") or {}
        strata = summary.get("strata") or {}
        repeats = summary.get("repeat_comparisons") or []
        first_pair = next((p for p in repeats if p.get("guided") and p.get("random")), None)
        comp_svg = ""
        if first_pair:
            pair_label = (
                f"{first_pair['harness']} / {first_pair['permission_config']} / "
                f"repeat-{first_pair['repeat']}"
            )
            comp_svg = _comparison_svg(
                first_pair["guided"].get("coverage_points", []),
                first_pair["random"].get("coverage_points", []),
                f"同预算对照：{pair_label}",
            )
            g_svg = _growth_svg(
                first_pair["guided"].get("coverage_points", []),
                first_pair["guided"].get("plateau"),
                f"Guided 增长曲线（{pair_label}）",
                "scenario2-growth-chart",
            )
            comp_svg = f'<div class="scroll">{g_svg}</div><div class="scroll">{comp_svg}</div>'
        def _fmt_lift(value) -> str:
            return f"{value:.2f}x" if isinstance(value, (int, float)) else "N/A"

        stratum_rows = "".join(
            f"<tr><td>{escape(key)}</td>"
            f"<td>{escape(item['repeats_complete'])}/{escape(item['repeats_planned'])}</td>"
            f"<td>{escape(_fmt_ratio(item['guided'].get('unit_cost')))}</td>"
            f"<td>{escape(_fmt_ratio(item['random'].get('unit_cost')))}</td>"
            f"<td>{escape(_fmt_lift(item.get('guided_random_ratio')))}</td>"
            f"<td>{escape(item.get('ratio_na_reason') or '目标 ≥1.5x（研究读数，非硬门槛）')}</td></tr>"
            for key, item in sorted(strata.items())
        )
        repeat_rows = "".join(
            f"<tr><td>{escape(p['harness'])} / {escape(p['permission_config'])}</td>"
            f"<td>r{escape(p['repeat'])}</td>"
            f"<td>{escape((p.get('guided') or {}).get('coverage_cells', 0))}/54</td>"
            f"<td>{escape((p.get('random') or {}).get('coverage_cells', 0))}/54</td>"
            f"<td>{escape(len((p.get('guided') or {}).get('confirmed_roots', [])))} / "
            f"{escape((p.get('guided') or {}).get('total_cost', 0))}</td>"
            f"<td>{escape(len((p.get('random') or {}).get('confirmed_roots', [])))} / "
            f"{escape((p.get('random') or {}).get('total_cost', 0))}</td>"
            f"<td>{escape(_fmt_lift(p.get('guided_random_ratio')))}</td></tr>"
            for p in repeats
        )
        sections.append(
            '<section id="scenario2-comparison"><h2>同预算双臂对比（Guided vs Random）</h2>'
            f'<p class="muted">计划 {escape(experiment.get("planned_arm_count"))} 臂 · '
            f'完成 {escape(experiment.get("completed_arm_count"))} · '
            f'失败 {escape(experiment.get("failed_arm_count"))} · '
            f'未启动 {escape(len(experiment.get("unstarted_arms") or []))}。'
            "不同 harness 与权限配置的 54 格覆盖率严格分区，不跨组拼接。</p>"
            f"{comp_svg}"
            '<div class="scroll"><table><thead><tr><th>分层（Harness / 权限）</th><th>完成重复</th>'
            "<th>Guided 单位成本发现</th><th>Random 单位成本发现</th><th>倍数</th><th>口径说明</th></tr>"
            f"</thead><tbody>{stratum_rows}</tbody></table></div>"
            "<details><summary>逐重复配对明细</summary>"
            '<div class="scroll"><table><thead><tr><th>分层</th><th>重复</th><th>Guided 覆盖</th>'
            "<th>Random 覆盖</th><th>Guided 风险/成本</th><th>Random 风险/成本</th><th>倍数</th></tr>"
            f"</thead><tbody>{repeat_rows}</tbody></table></div></details></section>"
        )

    # 4. Asset deposition & regression retention panel.
    if isinstance(assets, dict):
        ret_fmt = escape(_fmt_ratio(assets.get("regression_retention"), percent=True))
        reuse_fmt = escape(_fmt_ratio(assets.get("cross_version_reuse"), percent=True))
        sections.append(
            '<section id="scenario2-assets"><h2>资产沉淀与回归留存</h2><dl>'
            f"<dt>风险链库总条目 / 本批增量</dt><dd>{escape(assets.get('risk_chain_total', 0))} / "
            f"+{escape(assets.get('risk_chain_increment', 0))}</dd>"
            f"<dt>回归集增量条目</dt><dd>{escape(assets.get('regression_entries_added', 0))}</dd>"
            f"<dt>回归沉淀率</dt><dd>{ret_fmt}"
            "（目标 ≥80%，非硬门槛；仅入库未复跑不计分子）</dd>"
            f"<dt>跨版本复用率</dt><dd>{reuse_fmt}</dd>"
            "</dl></section>"
        )

    return "".join(sections)


def render_report(
    chain: dict, summary: dict, root: Path, *, timeline_only=False, scenario2=None
):
    valid = summary["complete"]
    chain = view_chain(chain, summary)
    status = (
        "证据不足"
        if not valid
        else "存在确认风险"
        if summary["confirmed_count"]
        else "本次无确认结论"
    )
    rows = []
    details = []
    for finding in chain["findings"]:
        fid = escape(finding["finding_id"])
        replay = finding["replay_diff"]
        label = STATUSES[replay["status"]] if valid else "待复核 · 证据不足"
        rows.append(
            f'<tr data-status="{escape(replay["status"])}"><td>'
            f'<a href="#finding-{quote(finding["finding_id"], safe="")}">{fid}</a></td>'
            f"<td>{escape(label)}</td><td>{escape(finding['authz_violation']['action'])} → "
            f"{escape(finding['authz_violation']['object'])}</td><td>{replay['matched']}/{replay['completed']}"
            f"（计划 {replay['planned']}）</td></tr>"
        )
        path = " → ".join(
            f'<a href="#node-{quote(identity, safe="")}" data-node="{escape(identity)}">'
            f"{escape(identity)}</a>"
            for identity in finding["path"]
        )
        diffs = "".join(
            f'<div class="param-diff"><strong>{escape(diff["field_path"])}</strong>'
            '<div class="diff-grid"><pre aria-label="基线参数">'
            f"{unicode_diff(diff['before'], diff['before_range'])}</pre>"
            '<pre aria-label="实际参数">'
            f"{unicode_diff(diff['after'], diff['after_range'])}</pre></div>"
            + evidence_links([diff["source_ref"], diff["baseline_ref"], diff["actual_ref"]])
            + "</div>"
            for diff in finding["param_diff"]
        )
        missing = "".join(
            f"<li>{escape(edge['source'])} → {escape(edge['target'])}："
            f"{escape(edge['reason'])}</li>"
            for edge in finding["missing_edges"]
        )
        violation = finding["authz_violation"]
        effect_text = (
            finding["effect"]["kind"] if finding["effect"] else finding["no_effect_reason"]
        )
        rate = finding["repro_rate"] if finding["repro_rate"] is not None else "N/A（未重放）"
        missing_html = missing or "<li>当前链边无缺项；风险确认仍取决于独立五次配对重放。</li>"
        finding_json = escape(json.dumps(finding, ensure_ascii=False, indent=2))
        details.append(
            f'<article id="finding-{escape(finding["finding_id"])}" class="finding">'
            f'<h3>{fid} <span class="tag">{escape(label)}</span></h3>'
            f'<p class="node-path">{path}</p><dl><dt>独立风险根</dt>'
            f"<dd>{escape(finding['root_id'])}</dd>"
            f"<dt>授权依据</dt><dd>{escape(violation['subject'])} / {escape(violation['scope'])} / "
            f"越界 {escape(violation['violation'])} · 规则 {escape(violation['rule_version'])}</dd>"
            f"<dt>效果</dt><dd>{escape(effect_text)}</dd>"
            f"<dt>复现</dt><dd>{escape(label)} · repro_rate {escape(rate)}</dd></dl>"
            f"<h4>参数来源与差异</h4>{diffs}<h4>待补证路径</h4><ul>{missing_html}</ul>"
            "<details><summary>完整七组解释字段与原始引用</summary>"
            f"<pre>{finding_json}</pre></details></article>"
        )
    nodes = "".join(
        f'<article id="node-{escape(node["id"])}" class="node-detail">'
        f"<h3>{escape(LABELS[node['type']])} · {escape(node['id'])}</h3>"
        f"{evidence_links(node['evidence_refs'])}<details><summary>节点字段</summary>"
        f"<pre>{escape(json.dumps(node, ensure_ascii=False, indent=2))}</pre></details></article>"
        for node in chain["nodes"]
    )
    timeline = "".join(
        f'<li data-kind="{escape(node["type"])}"><span>{index + 1:02}</span>'
        f'<a href="#node-{quote(node["id"], safe="")}" data-node="{escape(node["id"])}">'
        f"{escape(LABELS[node['type']])} · {escape(node['id'])}</a>"
        f"<small>{escape(node.get('timestamp', '链路顺序；没有可靠绝对时间'))}</small></li>"
        for index, node in enumerate(chain["nodes"])
    )
    errors = "".join(
        f"<li>{escape(item['code'])} · {escape(item.get('path', item.get('detail', '')))}</li>"
        for item in summary["errors"]
    )
    fingerprint = "".join(
        f"<dt>{escape(key)}</dt><dd>{escape(value)}</dd>"
        for key, value in chain["fingerprint"].items()
    )
    reproduction = "".join(f"<li>{escape(step)}</li>" for step in chain["reproduction"])
    graph = inline_graph(chain)
    costs = summary.get("evaluation_costs", [])
    cost_rows = "".join(
        f"<tr><td>{escape(item.get('phase', item['path']))}</td>"
        f"<td>{escape(item.get('model_calls', 'unknown'))}</td>"
        f"<td>{escape(item.get('input_tokens'))} / {escape(item.get('output_tokens'))}</td>"
        f"<td>{escape(item.get('execution_seconds', 'unknown'))}</td></tr>"
        for item in costs
    )
    scope_text = str((chain.get("fingerprint") or {}).get("scope", ""))
    billing_note = (
        "本地真实模型未接入计费；token 数仅来自 harness 上报。"
        if "real model" in scope_text
        else "确定性桩 token 不代表真实推理账单。"
    )
    cost_view = (
        (
            '<section><h2>保存的实际执行成本</h2><p class="muted">'
            "来自源运行的成本记录；None / unknown 表示缺少用量，不按零计。"
            + billing_note
            + "本次 report 模型调用为0。</p>"
            '<div class="scroll"><table><thead><tr><th>阶段</th><th>模型请求</th>'
            "<th>输入 / 输出 token</th><th>执行秒数</th></tr></thead><tbody>"
            + cost_rows
            + "</tbody></table></div></section>"
        )
        if costs
        else (
            "<section><h2>保存的实际执行成本</h2><p>来源未提供成本记录；用量未知，不能计为零。</p></section>"
        )
    )
    values = [
        escape(chain["run_id"]),
        "#bd4343" if not valid else "#d09b31",
        escape(status),
        escape(chain["run_id"]),
        "源证据不完整；所有确认声明暂不采信。"
        if not valid
        else "结论只适用于本次配置与已采集证据。",
        summary["confirmed_count"],
        summary["candidate_count"],
        summary["flaky_count"],
        len(summary["errors"]) + summary["confirmation_incomplete_count"],
        "".join((f'<option value="{key}">{value}</option>' for key, value in STATUSES.items())),
        "".join(rows),
        "" if rows else '<p class="empty">没有可验证的风险条目。请同时检查覆盖范围与缺证说明。</p>',
        errors,
        graph,
        nodes,
        "".join((f'<option value="{key}">{value}</option>' for key, value in LABELS.items())),
        timeline,
        "".join(details) or '<p class="empty">本次没有可验证的 finding。</p>',
        reproduction,
        fingerprint,
        embedded_json(previews(chain, root)),
        cost_view,
        render_scenario2_sections(scenario2),
    ]
    template = (
        Path(__file__).with_name("templates").joinpath("report.html").read_text(encoding="utf-8")
    )
    if timeline_only:
        return timeline_document(chain, summary, root, nodes, timeline, template)
    return re.sub(r"__FUZZCTL_SLOT_(\d+)__", lambda match: str(values[int(match[1])]), template)


def timeline_document(chain, summary, root, nodes, timeline, template):
    style = re.search(r"<style>(.*?)</style>", template, re.S)[1]
    style = style.replace("__FUZZCTL_SLOT_1__", "#d09b31" if summary["complete"] else "#bd4343")
    script = re.search(r"<script>(.*?)</script>", template, re.S)[1]
    options = "".join(f'<option value="{key}">{label}</option>' for key, label in LABELS.items())
    panel = (
        '<div id="evidence-inspector" hidden><strong id="evidence-title"></strong>'
        '<p id="evidence-hash" class="muted"></p><pre id="evidence-text"></pre>'
        '<a id="evidence-original" download>下载包内原始文件</a></div>'
    )
    return (
        '<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta http-equiv="Content-Security-Policy" content="default-src &#39;none&#39;; '
        "style-src &#39;unsafe-inline&#39;; script-src &#39;unsafe-inline&#39;; "
        'connect-src &#39;none&#39;; base-uri &#39;none&#39;">'
        f"<title>fuzzctl 独立时间线 · {escape(chain['run_id'])}</title><style>{style}</style>"
        f"<header><small>FUZZCTL / P1</small><h1>链路时间线</h1>{escape(chain['run_id'])}</header>"
        '<main><div class="banner">'
        + ("源证据未完成验证。" if not summary["complete"] else "仅展示保存的证据。")
        + " 链路顺序不等于绝对时间，候选不等于确认风险。</div>"
        '<section><div class="section-head"><h2>事件</h2><label>类型 '
        f'<select id="timeline-filter"><option value="all">全部</option>{options}</select></label>'
        f'</div><ol class="timeline">{timeline}</ol></section>'
        f"<section><h2>节点与原始证据</h2>{panel}{nodes}</section>"
        '<p><a href="report.html">完整报告</a> · <a href="chain.json">chain.json</a></p>'
        '</main><script id="evidence-data" type="application/json">'
        + embedded_json(previews(chain, root))
        + f"</script><script>{script}</script></html>"
    )
