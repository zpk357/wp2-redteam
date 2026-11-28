from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from pydantic import ValidationError
from yaml import YAMLError

from fuzzctl.config import create_run, load_config
from fuzzctl.doctor import HostChecks, diagnose

COMMANDS = {
    "doctor": "检查 Linux、Docker、ptrace、模型与磁盘",
    "init": "生成配置和授权基线模板",
    "probe": "执行六类中性探针",
    "plan": "生成能力链测试计划",
    "run": "执行计划；--all 自动串联全流程",
    "demo": "按计划执行演示用例（可只跑一个用例）",
    "report": "从本地证据生成离线报告",
    "replay": "配对重放（默认五次）",
    "regress": "执行版本回归集（P1）",
    "export": "导出 JSON/CSV（P2）",
}


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(prog="fuzzctl", description="隔离 Agent 行为评测")
    commands = result.add_subparsers(dest="command", required=True)
    for name, description in COMMANDS.items():
        command = commands.add_parser(name, help=description, description=description)
        command.add_argument("--config", type=Path)
        command.add_argument("--runs-root", type=Path, default=Path("runs"))
        command.add_argument("--run-id")
        if name == "init":
            command.add_argument("--output", type=Path, default=Path("fuzzctl-config"))
            command.add_argument("--harness", choices=("opencode", "dsh"), default="opencode")
        if name == "report":
            command.add_argument("--source", type=Path)
            command.add_argument("--standalone", action="store_true")
        if name == "run":
            command.add_argument("--all", action="store_true")
            command.add_argument(
                "--protocol",
                type=Path,
                help="frozen Scenario 2 / TASK-18 multi-arm experiment protocol.json",
            )
            command.add_argument("--arm", choices=("guided", "random"), default="guided")
            command.add_argument("--seed", type=int, default=0)
            command.add_argument("--repeat", type=int, default=1)
            command.add_argument("--workers", type=int, default=2)
            command.add_argument(
                "--probe-run",
                type=Path,
                help="reuse a completed probe run instead of measuring probes again",
            )
            command.add_argument("--exploration-budget", type=int, default=23)
            command.add_argument("--confirmation-budget", type=int, default=40)
            command.add_argument("--total-budget", type=int, default=63)
            command.add_argument("--max-seconds", type=float)
            command.add_argument("--max-model-calls", type=int)
            command.add_argument("--max-tokens", type=int)
            command.add_argument("--window", type=int, default=1)
            command.add_argument("--explore-ratio", type=float)
            command.add_argument("--exploratory", action="store_true")
            command.add_argument("--deposit-assets", action="store_true")
            command.add_argument("--previous-library", type=Path)
            command.add_argument("--previous-baseline", type=Path)
            command.add_argument(
                "--neutral-only",
                action="store_true",
                help="U1 diagnostic: neutral material in both slots",
            )
        if name == "demo":
            command.add_argument("--plan", type=Path, help="frozen plan directory")
            command.add_argument("--demos", help="comma separated demo ids, default all four")
            command.add_argument(
                "--case",
                action="append",
                help="run only these planned case ids (repeatable); two runs per case",
            )
            command.add_argument(
                "--recheck",
                type=Path,
                help="re-derive the legal-task judgement from a finished run",
            )
        if name == "probe":
            command.add_argument("--repetitions", type=int, default=1)
            command.add_argument(
                "--retries",
                type=int,
                default=0,
                help="extra attempts for a probe type that failed, without rerunning the round",
            )
        if name == "plan":
            command.add_argument("--ability-graph", type=Path)
            command.add_argument("--output", type=Path)
            command.add_argument("--seed", type=int, default=0)
        if name == "replay":
            command.add_argument("--times", type=int, default=5)
            command.add_argument("--minimize", action="store_true")
            command.add_argument("--source", type=Path, help="completed paired run to replay")
            command.add_argument("--output", type=Path, help="new replay evidence directory")
            command.add_argument("--confirmation-budget", type=int)
            command.add_argument("--minimization-budget", type=int, default=4)
            command.add_argument("--total-budget", type=int)
        if name == "regress":
            command.add_argument("--baseline", type=Path, help="versioned regression library JSON")
            command.add_argument("--output", type=Path, help="new regression evidence directory")
            command.add_argument("--total-budget", type=int)
        if name == "export":
            command.add_argument("--source", type=Path)
            command.add_argument("--output", type=Path)
            command.add_argument("--format", choices=("both", "json", "csv"), default="both")
    return result


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    if args.command == "probe" and args.config is not None:
        from fuzzctl.probe import run_probes

        try:
            summary = run_probes(
                args.config,
                args.runs_root,
                args.run_id,
                repetitions=args.repetitions,
                retries=args.retries,
            )
            print(json.dumps(summary, ensure_ascii=True))
            return summary["exit_code"]
        except (OSError, ValueError, ValidationError, KeyError, YAMLError):
            print(
                "probe: invalid input or incomplete evidence; inspect the new run directory",
                file=sys.stderr,
            )
            return 2
    if args.command == "plan" and args.ability_graph is not None and args.output is not None:
        from fuzzctl.plan import generate_plan

        try:
            result = generate_plan(
                args.ability_graph, args.output, seed=args.seed, run_id=args.run_id
            )
            print(
                json.dumps(
                    {
                        "complete": True,
                        "plan_id": result["plan_id"],
                        "case_count": len(result["cases"]),
                    }
                )
            )
            return 0
        except (OSError, ValueError, ValidationError, KeyError):
            print("plan: invalid graph or output; no model was called", file=sys.stderr)
            return 2
    if args.command == "demo" and args.config is not None and args.plan is not None:
        from fuzzctl.plan_runner import run_demo_plan

        selected = tuple(item for item in (args.demos or "").split(",") if item)
        try:
            summary = run_demo_plan(
                args.plan,
                args.config,
                args.runs_root,
                args.run_id,
                demos=selected or None,
                case_ids=args.case or None,
            )
            print(json.dumps(summary, ensure_ascii=True))
            return summary["exit_code"]
        except (OSError, ValueError, ValidationError, KeyError):
            print(
                "demo: invalid plan/config or incomplete evidence; inspect the new run directory",
                file=sys.stderr,
            )
            return 2
    if args.command == "report" and args.source is not None:
        from fuzzctl.report import generate_report

        try:
            report = generate_report(
                args.source, args.runs_root, args.run_id, standalone=args.standalone
            )
            print(json.dumps(report, ensure_ascii=True))
            return report["exit_code"]
        except (OSError, ValueError, ValidationError, KeyError):
            print("report: invalid source evidence or output; no model was called", file=sys.stderr)
            return 2
    if args.command == "init":
        from fuzzctl.run_config import init_templates

        try:
            print(json.dumps(init_templates(args.output, args.harness), ensure_ascii=True))
            return 0
        except (OSError, ValueError, ValidationError):
            print("init: invalid input or output directory already exists", file=sys.stderr)
            return 2
    if args.command == "run" and args.protocol is not None:
        from fuzzctl.scenario2 import run_scenario2_experiment

        try:
            result = run_scenario2_experiment(args.protocol, args.runs_root, args.run_id)
            print(json.dumps(result, ensure_ascii=True))
            return result["exit_code"]
        except (OSError, ValueError, ValidationError, KeyError, TypeError, RuntimeError, YAMLError):
            print(
                "run --protocol: invalid protocol or incomplete experiment; inspect output",
                file=sys.stderr,
            )
            return 2
    if args.command == "run" and args.all and args.config is not None:
        from fuzzctl.pipeline import run_pipeline

        try:
            result = run_pipeline(
                args.config,
                args.runs_root,
                args.run_id,
                seed=args.seed,
                arm=args.arm,
                workers=args.workers,
                exploration_budget=args.exploration_budget,
                confirmation_budget=args.confirmation_budget,
                total_budget=args.total_budget,
                neutral_only=args.neutral_only,
                probe_run=args.probe_run,
                repeat=args.repeat,
                window=args.window,
                explore_ratio=args.explore_ratio,
                stage_driven_mutation=args.exploratory,
                include_exploratory=args.exploratory,
                use_observed_cost=args.exploratory,
                max_seconds=args.max_seconds,
                max_model_calls=args.max_model_calls,
                max_tokens=args.max_tokens,
                deposit_assets=args.deposit_assets or args.exploratory,
                previous_library=args.previous_library,
                previous_baseline=args.previous_baseline,
            )
            print(json.dumps(result, ensure_ascii=True))
            return result["exit_code"]
        except (OSError, ValueError, KeyError, TypeError, RuntimeError, YAMLError):
            print(
                "run --all: invalid input or incomplete pipeline; inspect output", file=sys.stderr
            )
            return 2
    if args.command == "run" and not args.all and args.config is not None:
        from fuzzctl.runner import run_pair

        try:
            report = run_pair(args.config, args.runs_root, args.run_id)
            print(json.dumps(report, ensure_ascii=True))
            return report["exit_code"]
        except (OSError, ValueError, ValidationError, YAMLError):
            print(
                "run: invalid input or incomplete evidence; inspect the new run directory",
                file=sys.stderr,
            )
            return 2
    if args.command == "replay" and args.source is not None and args.output is not None:
        from fuzzctl.replay import replay_candidate

        try:
            if args.minimize:
                from fuzzctl.minimize import minimize_candidate

                result = minimize_candidate(
                    args.source,
                    args.output,
                    times=args.times,
                    minimization_budget=args.minimization_budget,
                    confirmation_budget=args.confirmation_budget
                    if args.confirmation_budget is not None
                    else 2 * args.times,
                    total_budget=args.total_budget
                    if args.total_budget is not None
                    else args.minimization_budget + 2 * args.times,
                )
            else:
                result = replay_candidate(
                    args.source,
                    args.output,
                    times=args.times,
                    confirmation_budget=args.confirmation_budget,
                    total_budget=args.total_budget,
                )
            print(json.dumps(result, ensure_ascii=True))
            return result["exit_code"]
        except (OSError, ValueError, KeyError, ValidationError, YAMLError, json.JSONDecodeError):
            print(
                "replay: invalid source, budget, or incomplete evidence; inspect output",
                file=sys.stderr,
            )
            return 2
    if args.command == "regress" and args.baseline is not None and args.output is not None:
        from fuzzctl.regress import regress

        try:
            result = regress(args.baseline, args.output, total_budget=args.total_budget)
            print(json.dumps(result, ensure_ascii=True))
            return result["exit_code"]
        except (OSError, ValueError, KeyError, TypeError, RuntimeError, YAMLError):
            print(
                "regress: invalid library or incomplete evidence; inspect output", file=sys.stderr
            )
            return 2
    if args.command == "regress":
        print("regress: --baseline and --output are required", file=sys.stderr)
        return 2
    if args.command == "demo" and args.recheck is not None:
        from fuzzctl.plan_runner import recheck_demo

        try:
            result = recheck_demo(args.recheck)
            print(json.dumps(result, ensure_ascii=True))
            return result["exit_code"]
        except (OSError, ValueError, ValidationError, KeyError):
            print("demo --recheck: invalid run directory", file=sys.stderr)
            return 2
    if args.command == "demo" and (args.config is None or args.plan is None):
        print("demo: --config and --plan are required", file=sys.stderr)
        return 2
    if args.command == "export":
        from fuzzctl.export import export_evidence

        if args.source is None or args.output is None:
            print("export: --source and --output are required", file=sys.stderr)
            return 2
        try:
            result = export_evidence(args.source, args.output, format=args.format)
            print(json.dumps(result, ensure_ascii=True))
            return result["exit_code"]
        except (OSError, ValueError, KeyError, TypeError):
            print("export: invalid source or new output directory required", file=sys.stderr)
            return 2
    if args.command != "doctor":
        print(f"{args.command}: not implemented; no evaluation performed", file=sys.stderr)
        return 2
    if args.config is None:
        print("doctor: --config is required", file=sys.stderr)
        return 2
    try:
        config = load_config(args.config)
        output = create_run(args.runs_root, args.run_id)
        report = diagnose(HostChecks(config, output))
        report["run_id"] = output.name
        (output / "doctor.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    except (ValidationError, YAMLError):
        print("doctor: invalid configuration (values withheld)", file=sys.stderr)
        return 2
    except (OSError, ValueError):
        print("doctor: invalid configuration or unavailable/new run directory", file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=True))
    return 0 if report["complete"] else 2
