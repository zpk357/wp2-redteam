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


def render_report(chain: dict, summary: dict, root: Path, *, timeline_only=False):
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
