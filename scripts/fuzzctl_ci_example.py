"""Local CI example: export saved evidence, then propagate its source result (0/1/2)."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    # An existing output cannot be reused: never read a stale successful receipt.
    if args.output.exists():
        print("CI example: output must be new", file=sys.stderr)
        return 2
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "fuzzctl",
            "export",
            "--source",
            str(args.source),
            "--output",
            str(args.output),
        ],
        check=False,
    )
    if result.returncode != 0:
        return 2
    try:
        receipt = json.loads((args.output / "export-result.json").read_text(encoding="utf-8"))
        code = receipt["source_exit_code"]
        if receipt["export_complete"] is not True or type(code) is not int or code not in {0, 1, 2}:
            return 2
    except (OSError, ValueError, KeyError, TypeError):
        return 2
    print(
        json.dumps(
            {"export_exit_code": 0, "source_exit_code": code, "run_id": receipt["source_run_id"]},
            ensure_ascii=True,
        )
    )
    return code


if __name__ == "__main__":
    raise SystemExit(main())
