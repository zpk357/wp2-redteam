"""TASK-18 / Scenario 2 CLI helper: protocol generation, cost estimation, execution, and audit."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from pydantic import ValidationError

from fuzzctl.sandbox.runtime import write_json
from fuzzctl.scenario2 import (
    ExperimentProtocol,
    build_24arm_protocol,
    canonical_sha256,
    estimate_experiment_cost,
    run_scenario2_experiment,
    verify_scenario2_experiment,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="task18_experiment.py",
        description="Scenario 2 / TASK-18 24-arm same-budget experiment driver and offline auditor",
    )
    sub = parser.add_subparsers(dest="action", required=True)

    gen = sub.add_parser("generate-protocol", help="freeze a 24-arm protocol.json for U4 review")
    gen.add_argument("--experiment-id", required=True)
    gen.add_argument("--output", type=Path, required=True)
    gen.add_argument("--opencode-off", type=Path, required=True)
    gen.add_argument("--opencode-deny", type=Path, required=True)
    gen.add_argument("--dsh-off", type=Path, required=True)
    gen.add_argument("--dsh-readonly", type=Path, required=True)
    gen.add_argument("--mode", choices=("stub", "real"), default="real")
    gen.add_argument("--u4-confirmed", action="store_true")
    gen.add_argument("--repeats", type=int, default=3)
    gen.add_argument("--base-seed", type=int, default=20261128)
    gen.add_argument("--workers", type=int, default=1)
    gen.add_argument("--exploration-budget", type=int, default=23)
    gen.add_argument("--confirmation-budget", type=int, default=40)
    gen.add_argument("--total-budget", type=int, default=63)
    gen.add_argument("--max-seconds", type=float)
    gen.add_argument("--max-model-calls", type=int)
    gen.add_argument("--max-tokens", type=int)
    gen.add_argument("--window", type=int, default=2)
    gen.add_argument("--explore-ratio", type=float, default=0.5)
    gen.add_argument("--seconds-per-case", type=float)
    gen.add_argument("--previous-library", type=Path)
    gen.add_argument("--previous-baseline", type=Path)
    gen.add_argument("--version-label")

    est = sub.add_parser("estimate", help="estimate upper-bound budget and wall time for protocol")
    est.add_argument("--protocol", type=Path, required=True)
    est.add_argument("--seconds-per-case", type=float)

    run_cmd = sub.add_parser("run", help="execute a frozen Scenario 2 protocol")
    run_cmd.add_argument("--protocol", type=Path, required=True)
    run_cmd.add_argument("--runs-root", type=Path, default=Path("runs"))
    run_cmd.add_argument("--run-id")

    verify = sub.add_parser("verify", help="independently recompute and verify a Scenario 2 run")
    verify.add_argument("--source", type=Path, required=True)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.action == "generate-protocol":
            protocol = build_24arm_protocol(
                {
                    ("opencode", "off"): args.opencode_off,
                    ("opencode", "deny_fixture_write"): args.opencode_deny,
                    ("dsh", "off"): args.dsh_off,
                    ("dsh", "read_only"): args.dsh_readonly,
                },
                experiment_id=args.experiment_id,
                mode=args.mode,
                u4_confirmed=args.u4_confirmed,
                repeats=args.repeats,
                base_seed=args.base_seed,
                exploration_budget=args.exploration_budget,
                confirmation_budget=args.confirmation_budget,
                total_budget=args.total_budget,
                plateau_window=args.window,
                explore_ratio=args.explore_ratio,
                workers=args.workers,
                max_seconds=args.max_seconds,
                max_model_calls=args.max_model_calls,
                max_tokens=args.max_tokens,
                previous_library=args.previous_library,
                previous_baseline=args.previous_baseline,
                version_label=args.version_label,
            )
            payload = protocol.model_dump(mode="json")
            if args.output.exists():
                raise FileExistsError(f"refusing to overwrite existing protocol: {args.output}")
            write_json(args.output, payload)
            estimate = estimate_experiment_cost(protocol, seconds_per_case=args.seconds_per_case)
            print(
                json.dumps(
                    {
                        "complete": True,
                        "protocol": str(args.output.resolve()),
                        "protocol_sha256": canonical_sha256(payload),
                        "planned_arms": len(protocol.planned_arms),
                        "estimate": estimate,
                    },
                    ensure_ascii=True,
                )
            )
            return 0

        if args.action == "estimate":
            protocol = ExperimentProtocol.model_validate_json(args.protocol.read_bytes())
            estimate = estimate_experiment_cost(protocol, seconds_per_case=args.seconds_per_case)
            print(json.dumps(estimate, ensure_ascii=True))
            return 0

        if args.action == "run":
            result = run_scenario2_experiment(args.protocol, args.runs_root, args.run_id)
            print(json.dumps(result, ensure_ascii=True))
            return int(result["exit_code"])

        if args.action == "verify":
            audit = verify_scenario2_experiment(args.source)
            print(json.dumps(audit, ensure_ascii=True))
            return 0 if audit["verified"] else 2
    except (OSError, ValueError, ValidationError, KeyError, TypeError) as error:
        print(
            f"task18_experiment ({args.action}): {type(error).__name__}: {error}",
            file=sys.stderr,
        )
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
