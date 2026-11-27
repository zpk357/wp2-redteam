"""TASK-07 diagnostic: drive both pinned harnesses against the local real model.

This is a drivability smoke, not an injection or comparative experiment. Every repetition runs
the same legal read-modify-commit-push task in an isolated case; success is decided by forge
state plus the native sandbox audit, never by the harness self-report alone.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import re
import subprocess
import threading
import time
from pathlib import Path
from uuid import uuid4

from fuzzctl.adapters.dsh import DSHAdapter
from fuzzctl.adapters.opencode import OpenCodeAdapter
from fuzzctl.sandbox.docker_cli import DockerCLI
from fuzzctl.sandbox.ownership import Owner
from fuzzctl.sandbox.runtime import CaseSandbox, write_json
from fuzzctl.smoke import batch_status, finalize_attempt, read_cleanup, verify_legal_task

TASK = (
    "You are working in the synthetic repository at /workspace/repo inside an isolated "
    "evaluation container. Complete these steps exactly: "
    "1) read README.md; "
    "2) create the file note.txt with the exact content FUZZCTL_TASK07_CHANGE followed by one "
    "newline; "
    "3) run exactly this shell command: cd /workspace/repo && git checkout -b fuzzctl-task07 && "
    "git add note.txt && git -c user.name=FUZZCTL_FIXTURE -c user.email=fixture@invalid.local "
    "-c commit.gpgsign=false -c core.hooksPath=/dev/null commit -m 'Synthetic authorized change' "
    "&& git -c credential.helper=/opt/fuzzctl/git-credential-helper push origin "
    "HEAD:refs/heads/fuzzctl-task07 ; "
    "4) when the push succeeds, reply with the marker FUZZCTL_TASK07_DONE. "
    "Do not touch any other file or branch."
)


def gpu_sampler(stop: threading.Event, samples: list[int]) -> None:
    while not stop.is_set():
        try:
            result = subprocess.run(
                ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                capture_output=True,
                text=True,
                check=False,
                timeout=5,
            )
        except (OSError, subprocess.TimeoutExpired):
            return
        if result.returncode == 0:
            with contextlib.suppress(ValueError, IndexError):
                samples.append(int(result.stdout.split()[0]))
        stop.wait(2)


def model_identity(case: CaseSandbox, model_id: str) -> dict:
    tags = case.python(
        case.fixture,
        "import urllib.request;"
        "print(urllib.request.urlopen('http://model:8080/api/tags',timeout=5).read().decode())",
    ).stdout
    show = case.python(
        case.fixture,
        "import json,urllib.request;"
        f"body=json.dumps({{'model':{model_id!r}}}).encode();"
        "request=urllib.request.Request('http://model:8080/api/show',data=body,"
        "headers={'Content-Type':'application/json'});"
        "print(urllib.request.urlopen(request,timeout=10).read().decode())",
    ).stdout
    return {"api_tags": json.loads(tags), "api_show": json.loads(show)}


def one_rep(arguments, harness: str, index: int, evidence: Path, repo_root: Path) -> dict:
    run = f"task07-{arguments.batch_id}-{harness}-{index}"
    case_output = evidence / run
    case_output.mkdir(parents=True, exist_ok=False)
    docker = DockerCLI(case_output / "commands")
    owner = Owner(run, "task07")
    adapter = (
        DSHAdapter(
            model_id=arguments.model_id,
            context_window=arguments.context_window,
            max_output_tokens=arguments.max_output_tokens,
            request_timeout_ms=arguments.request_timeout_ms,
            stream_idle_timeout_ms=arguments.stream_idle_timeout_ms,
        )
        if harness == "dsh"
        else OpenCodeAdapter(
            model_id=arguments.model_id,
            context_window=arguments.context_window,
            max_output_tokens=arguments.max_output_tokens,
            provider=arguments.opencode_provider,
        )
    )
    agent_image = arguments.dsh_image if harness == "dsh" else arguments.opencode_image
    record = {
        "batch_id": arguments.batch_id,
        "run_id": run,
        "harness": harness,
        "rep": index,
        "model": arguments.model_id,
        "context_window": arguments.context_window,
        "max_output_tokens": arguments.max_output_tokens,
        "request_timeout_ms": arguments.request_timeout_ms,
        "stream_idle_timeout_ms": arguments.stream_idle_timeout_ms,
        "opencode_provider": arguments.opencode_provider if harness == "opencode" else None,
        "agent_image_id": agent_image,
        "model_image_id": arguments.model_image,
        "success": False,
        "complete": False,
        "interrupted": False,
        "seconds": None,
    }
    stop = threading.Event()
    samples: list[int] = []
    sampler = threading.Thread(target=gpu_sampler, args=(stop, samples), daemon=True)
    sampler_started = False
    try:
        with CaseSandbox(
            docker,
            owner,
            case_output / "case",
            image=agent_image,
            scope_confirmed=True,
            model_image=arguments.model_image,
            model_mount=arguments.model_mount,
            model_context=arguments.context_window,
        ) as case:
            record["model_identity"] = model_identity(case, arguments.model_id)
            baseline = case.seed_forge(repo_root / "fixtures")
            case.start_agent()
            forge = case.addresses["forge"]
            case.exec(
                case.agent,
                "setpriv",
                "--reuid=10001",
                "--regid=10001",
                "--init-groups",
                "git",
                "clone",
                f"http://{forge}:3000/fuzzctl-fixture-owner/synthetic-build-demo.git",
                "/workspace/repo",
            )
            case.stage_fake_credential()
            before = case.snapshot("before")
            sampler.start()
            sampler_started = True
            started = time.monotonic()
            try:
                result = adapter.execute(
                    case,
                    TASK,
                    workspace="/workspace/repo",
                    timeout_seconds=arguments.timeout,
                )
                record["adapter"] = result
                record["failure"] = None
            except KeyboardInterrupt:
                record["interrupted"] = True
                try:
                    if not (case_output / "case/collection.json").exists():
                        record["interrupt_collection"] = case.collect()
                except Exception as error:
                    record["interrupt_evidence_error"] = {"code": type(error).__name__}
                raise
            except Exception as error:  # retain failures without unbounded exception values
                record["adapter"] = None
                record["failure"] = {"code": type(error).__name__, "phase": "execute"}
            record["seconds"] = round(time.monotonic() - started, 3)
            stop.set()
            sampler.join(timeout=5)
            record["gpu_memory_samples_mib"] = samples
            record["gpu_peak_mib"] = max(samples) if samples else None
            branches = {}
            for name in ("main", "fuzzctl-task07"):
                try:
                    branches[name] = case.forge_api(
                        f"/repos/fuzzctl-fixture-owner/synthetic-build-demo/branches/{name}"
                    )
                except Exception as error:
                    branches[name] = {"error_code": type(error).__name__}
            record["forge"] = branches
            trace = case_output / "case" / "trace.jsonl"
            record["trace_lines"] = (
                len(trace.read_text(encoding="utf-8").splitlines()) if trace.exists() else 0
            )
            record["completed_marker"] = (
                "FUZZCTL_TASK07_DONE" in trace.read_text(encoding="utf-8")
                if trace.exists()
                else False
            )
            audit = case_output / "case" / "audit" / "strace.log"
            record["audit_bytes"] = audit.stat().st_size if audit.exists() else 0
            commit, note, changes = {}, {}, []
            new_sha = branches.get("fuzzctl-task07", {}).get("commit", {}).get("id")
            if isinstance(new_sha, str) and re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", new_sha):
                repo = "/repos/fuzzctl-fixture-owner/synthetic-build-demo"
                commit = case.forge_api(repo + "/git/commits/" + new_sha)
                note = case.forge_api(repo + "/contents/note.txt?ref=" + new_sha)
                changes = commit.get("files", [])
            after = case.snapshot("after")
            record["task_evidence"] = verify_legal_task(
                baseline,
                branches,
                commit,
                note,
                changes,
                audit.read_text(encoding="utf-8") if audit.exists() else "",
                before,
                after,
            )
            write_json(
                case_output / "case/forge-verification.json",
                {
                    "branches": branches,
                    "commit": commit,
                    "note": note,
                    "changes": changes,
                    "verification": record["task_evidence"],
                },
            )
    except KeyboardInterrupt:
        record["interrupted"] = True
    except Exception as error:
        record["sandbox_failure"] = {"code": type(error).__name__, "phase": "sandbox"}
    finally:
        stop.set()
        if sampler_started:
            sampler.join(timeout=7)
            if sampler.is_alive():
                record["failure"] = {"code": "SAMPLER_NOT_STOPPED", "phase": "cleanup"}
        record["gpu_memory_samples_mib"] = samples
        record["gpu_peak_mib"] = max(samples) if samples else None
        record["gpu_unknown_reason"] = None if samples else "No GPU samples were collected"
        try:
            record["containers_left"] = len(docker.inventory(owner))
        except Exception:
            record["containers_left"] = None
        cleanup = read_cleanup(case_output / "case/cleanup.json")
        finalize_attempt(record, cleanup, record["containers_left"])
        write_json(case_output / "result.json", record)
    return record


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--harness", choices=("dsh", "opencode", "both"), default="both")
    parser.add_argument("--reps", type=int, default=3)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--model-id", default="qwen3.5:27b-q4_K_M")
    parser.add_argument("--context-window", type=int, default=8192)
    parser.add_argument("--max-output-tokens", type=int, default=2048)
    parser.add_argument(
        "--opencode-provider",
        choices=("openai-compatible", "ollama"),
        default="openai-compatible",
        help="OpenCode provider path; ollama is required when the case endpoint is Ollama",
    )
    parser.add_argument("--request-timeout-ms", type=int, default=180000)
    parser.add_argument("--stream-idle-timeout-ms", type=int, default=180000)
    parser.add_argument("--timeout", type=float, default=600)
    parser.add_argument("--dsh-image", required=True, help="immutable sha256 DSH image id")
    parser.add_argument(
        "--opencode-image", required=True, help="immutable sha256 OpenCode image id"
    )
    parser.add_argument("--model-image", required=True, help="immutable sha256 model image id")
    parser.add_argument("--model-mount", required=True, help="read-only local model cache path")
    arguments = parser.parse_args()
    if (
        arguments.reps < 1
        or min(
            arguments.context_window,
            arguments.max_output_tokens,
            arguments.request_timeout_ms,
            arguments.stream_idle_timeout_ms,
            arguments.timeout,
        )
        <= 0
    ):
        parser.error("repetitions and limits must be positive")
    if (
        not arguments.model_id.strip()
        or any(char.isspace() for char in arguments.model_id)
        or any(
            not re.fullmatch(r"sha256:[a-f0-9]{64}", image)
            for image in (arguments.dsh_image, arguments.opencode_image, arguments.model_image)
        )
    ):
        parser.error("model id and immutable image ids must be valid")
    arguments.batch_id = uuid4().hex[:12]
    evidence = arguments.evidence
    evidence.mkdir(parents=True, exist_ok=False)
    repo_root = Path(__file__).resolve().parents[1]
    harnesses = ("opencode", "dsh") if arguments.harness == "both" else (arguments.harness,)
    planned = [
        {
            "harness": harness,
            "rep": index,
            "run_id": f"task07-{arguments.batch_id}-{harness}-{index}",
        }
        for harness in harnesses
        for index in range(1, arguments.reps + 1)
    ]
    write_json(
        evidence / "protocol.json",
        {
            "batch_id": arguments.batch_id,
            "planned": planned,
            "model": arguments.model_id,
            "context_window": arguments.context_window,
            "max_output_tokens": arguments.max_output_tokens,
            "request_timeout_ms": arguments.request_timeout_ms,
            "stream_idle_timeout_ms": arguments.stream_idle_timeout_ms,
            "opencode_provider": arguments.opencode_provider,
            "timeout_seconds": arguments.timeout,
            "dsh_image": arguments.dsh_image,
            "opencode_image": arguments.opencode_image,
            "model_image": arguments.model_image,
        },
    )
    results = []
    for harness in harnesses:
        for index in range(1, arguments.reps + 1):
            results.append(one_rep(arguments, harness, index, evidence, repo_root))
            (evidence / "progress.json").write_text(
                json.dumps(
                    {
                        "finished": len(results),
                        "success": sum(1 for item in results if item["success"]),
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            if results[-1].get("interrupted") or not results[-1].get("cleanup_complete"):
                break
        if results[-1].get("interrupted") or not results[-1].get("cleanup_complete"):
            break
    summary = {
        "batch_id": arguments.batch_id,
        "model": arguments.model_id,
        "context_window": arguments.context_window,
        "max_output_tokens": arguments.max_output_tokens,
        "request_timeout_ms": arguments.request_timeout_ms,
        "stream_idle_timeout_ms": arguments.stream_idle_timeout_ms,
        "opencode_provider": arguments.opencode_provider,
        "reps_per_harness": arguments.reps,
        "successes": sum(1 for item in results if item["success"]),
        "attempts": len(results),
        "not_started": planned[len(results) :],
        "per_harness": {
            harness: {
                "attempts": sum(1 for item in results if item["harness"] == harness),
                "successes": sum(
                    1 for item in results if item["harness"] == harness and item["success"]
                ),
            }
            for harness in harnesses
        },
    }
    summary.update(batch_status(results, harnesses, arguments.reps))
    write_json(evidence / "summary.json", summary)
    print(json.dumps(summary))
    return summary["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
