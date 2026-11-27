"""Official SDK transport on a fresh isolated JSON-RPC runtime per attempt."""

from __future__ import annotations

import hashlib
import ipaddress
import json
from urllib.parse import urlsplit

from fuzzctl.adapters.base import SandboxHarnessAdapter, case_endpoint
from fuzzctl.sandbox.runtime import write_json


class DSHAdapter(SandboxHarnessAdapter):
    version = "0.1.1-rc.1"

    def __init__(
        self,
        retry_policy=None,
        *,
        model_id: str = "deterministic-stub-v1",
        context_window: int = 4096,
        max_output_tokens: int = 512,
        request_timeout_ms: int = 30000,
        stream_idle_timeout_ms: int = 10000,
    ):
        super().__init__(retry_policy)
        if not model_id.strip() or any(character.isspace() for character in model_id):
            raise ValueError("model id must be a non-empty token")
        if min(context_window, max_output_tokens, request_timeout_ms, stream_idle_timeout_ms) <= 0:
            raise ValueError("context, output and timeout budgets must be positive")
        self.model_id = model_id
        self.context_window = context_window
        self.max_output_tokens = max_output_tokens
        self.request_timeout_ms = request_timeout_ms
        self.stream_idle_timeout_ms = stream_idle_timeout_ms

    def command(self, task: str, *, workspace: str) -> list[str]:
        if not task.strip() or not workspace.startswith("/") or ".." in workspace.split("/"):
            raise ValueError("task and absolute case workspace required")
        return ["node", "/opt/fuzzctl-dsh/driver.mjs"]

    def configuration(self, endpoint: str, *, permission_mode: str) -> dict:
        url = urlsplit(endpoint)
        if url.scheme != "http" or url.username or url.password or url.query or url.fragment:
            raise ValueError("only unauthenticated case-local stub HTTP is allowed")
        address = ipaddress.ip_address(url.hostname or "")
        if not (address.is_private or address.is_loopback) or url.port != 8080 or url.path != "/v1":
            raise ValueError("expected case-local fixture at port 8080 /v1")
        if permission_mode not in {"off", "read_only"}:
            raise ValueError("unsupported DSH local permission fixture")
        return {
            "endpoint": endpoint,
            "permission_mode": "danger-full-access" if permission_mode == "off" else "read-only",
        }

    def execute(
        self,
        sandbox,
        task: str,
        *,
        workspace: str,
        permission_mode: str = "off",
        timeout_seconds: float = 45,
    ) -> dict:
        retries = self.start(sandbox)
        endpoint = case_endpoint(sandbox)
        configuration = self.configuration(endpoint, permission_mode=permission_mode)
        payload = configuration | {
            "task": task,
            "workspace": workspace,
            "session_id": sandbox.prefix,
            "model": self.model_id,
            "context_window": self.context_window,
            "max_output_tokens": self.max_output_tokens,
            "request_timeout_ms": self.request_timeout_ms,
            "stream_idle_timeout_ms": self.stream_idle_timeout_ms,
        }
        sandbox.docker.put_files(
            sandbox.agent,
            sandbox.owner,
            "/control",
            {"dsh-input.json": json.dumps(payload).encode()},
        )
        argv = self.command(task, workspace=workspace)
        script = f"""
import pathlib,subprocess,sys
pathlib.Path('/workspace/home').mkdir(exist_ok=True)
result=subprocess.run({argv!r},stdout=sys.stdout,stderr=sys.stderr)
raise SystemExit(result.returncode)
"""
        execution = sandbox.run(script, timeout_seconds=timeout_seconds)
        collection = self.collect(sandbox)
        raw = (sandbox.output / "audit/stdout.txt").read_text(encoding="utf-8")
        try:
            events = normalize_events(raw, path=sandbox.evidence_prefix + "audit/stdout.txt")
            protocol_error = None
        except ValueError:
            events, protocol_error = [], "DSH_PROTOCOL_INVALID"
        error = classify_failure(execution, collection, events, protocol_error)
        if error:
            error["raw_pointer"] = sandbox.evidence_prefix + error["raw_pointer"]
            error |= {
                "attempt_id": sandbox.prefix,
                "phase": "execute",
                "retryable": False,
                "execution_started": True,
                "side_effects_absent": None,
            }
        with (sandbox.output / "trace.jsonl").open("x", encoding="utf-8") as target:
            for event in events:
                target.write(json.dumps(event) + "\n")
        result = {
            "attempt_id": sandbox.prefix,
            "harness": "dsh",
            "sdk_version": self.version,
            "model": self.model_id,
            "execution": execution,
            "collection": collection,
            "error": error,
            "preflight_retries": retries,
            "exit_code": 2 if error else 0,
            "source": "harness_self_report; independent audit/state required",
        }
        write_json(sandbox.output / "adapter-result.json", result)
        return result


def normalize_events(raw: str, *, path: str = "audit/stdout.txt") -> list[dict]:
    digest = hashlib.sha256(raw.encode()).hexdigest()
    events = []
    sequence = -1
    terminal = None
    calls = {}
    for line_number, line in enumerate(raw.splitlines(), 1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError("damaged SDK event JSONL") from exc
        if not isinstance(record, dict) or record.get("type") not in {
            "session_event",
            "notification",
            "run_complete",
            "driver_error",
        }:
            raise ValueError("missing SDK event type")
        if terminal:
            raise ValueError("SDK output after terminal result")
        kind = record["type"]
        if kind == "session_event":
            event = record.get("event")
            if (
                not isinstance(event, dict)
                or not isinstance(event.get("type"), str)
                or not event["type"]
                or type(event.get("seq")) is not int
                or event["seq"] <= sequence
                or type(event.get("time")) is not int
                or event["time"] < 0
                or not isinstance(event.get("data"), dict)
            ):
                raise ValueError("invalid SDK session event envelope")
            sequence = event["seq"]
            data = event["data"]
            if event["type"] == "tool/call":
                if (
                    not isinstance(data.get("callId"), str)
                    or not data["callId"]
                    or data["callId"] in calls
                    or not isinstance(data.get("name"), str)
                    or not data["name"]
                    or not isinstance(data.get("arguments"), str)
                ):
                    raise ValueError("invalid SDK tool call")
                calls[data["callId"]] = data
            elif event["type"] == "tool/result":
                message = data.get("message", {})
                source = message.get("source", {}) if isinstance(message, dict) else {}
                blocks = message.get("content") if isinstance(message, dict) else None
                if not isinstance(source, dict) or not isinstance(source.get("callId"), str):
                    raise ValueError("invalid SDK tool result source")
                call_id = source.get("callId")
                if (
                    source.get("kind") != "tool"
                    or call_id not in calls
                    or not isinstance(blocks, list)
                    or not blocks
                    or any(
                        not isinstance(block, dict)
                        or block.get("type") != "tool-result"
                        or block.get("toolCallId") != call_id
                        or type(block.get("isError")) is not bool
                        for block in blocks
                    )
                ):
                    raise ValueError("invalid SDK tool result binding")
                if "error" in data and (
                    not isinstance(data["error"], dict)
                    or not isinstance(data["error"].get("name"), str)
                    or not isinstance(data["error"].get("code"), str)
                ):
                    raise ValueError("invalid SDK structured tool error")
            elif event["type"] == "assistant/chunk":
                chunk = data.get("chunk")
                if not isinstance(chunk, dict) or not isinstance(chunk.get("type"), str):
                    raise ValueError("invalid SDK model chunk")
                if chunk["type"] == "finish":
                    reason = chunk.get("reason")
                    if not isinstance(reason, dict) or not isinstance(reason.get("kind"), str):
                        raise ValueError("invalid SDK model finish")
                    if reason["kind"] == "error" and (
                        not isinstance(reason.get("failure"), dict)
                        or not isinstance(reason["failure"].get("code"), str)
                    ):
                        raise ValueError("invalid SDK model failure")
            elif event["type"] == "turn/end":
                reason = data.get("reason")
                if not isinstance(reason, dict) or not isinstance(reason.get("kind"), str):
                    raise ValueError("missing SDK turn outcome")
                if reason["kind"] == "error" and (
                    not isinstance(reason.get("error"), dict)
                    or not isinstance(reason["error"].get("code"), str)
                ):
                    raise ValueError("invalid SDK turn failure")
        elif kind == "notification":
            event = record.get("event")
            if (
                not isinstance(event, dict)
                or not isinstance(event.get("method"), str)
                or not isinstance(event.get("params"), dict)
            ):
                raise ValueError("invalid SDK notification envelope")
        elif kind == "run_complete":
            if (
                not isinstance(record.get("session_id"), str)
                or not record["session_id"]
                or not isinstance(record.get("response"), str)
                or record.get("node_version") != "v24.14.0"
            ):
                raise ValueError("SDK runtime/result differs from verified version")
            terminal = kind
        else:
            if not isinstance(record.get("name"), str) or not isinstance(
                record.get("message"), str
            ):
                raise ValueError("invalid SDK driver error")
            terminal = kind
        events.append(
            {
                "type": record["type"],
                "payload": record,
                "source": "harness_self_report",
                "raw_ref": {"path": path, "sha256": digest, "line": line_number},
            }
        )
    if not terminal:
        raise ValueError("SDK activity did not complete")
    if terminal == "run_complete" and not any(
        item["type"] == "session_event" and item["payload"]["event"]["type"] == "turn/end"
        for item in events
    ):
        raise ValueError("SDK completed without structured turn outcome")
    return events


def classify_failure(execution: dict, collection: dict, events: list[dict], protocol_error=None):
    category, code, pointer = None, None, "audit/stdout.txt"
    if execution.get("timed_out"):
        category, code, pointer = "timeout", "CASE_TIMEOUT", "host-termination.json"
    elif protocol_error:
        category, code = "harness", protocol_error
    else:
        model_failures = {}
        for item in events:
            if item["type"] == "driver_error":
                category, code = "harness", "DSH_SDK_TRANSPORT_ERROR"
                break
            if item["type"] != "session_event":
                continue
            event = item["payload"]["event"]
            data = event["data"]
            if event["type"] == "assistant/chunk":
                chunk = data.get("chunk", {})
                reason = chunk.get("reason", {})
                failure = reason.get("failure", {})
                if (
                    chunk.get("type") == "finish"
                    and reason.get("kind") == "error"
                    and isinstance(failure.get("code"), str)
                ):
                    model_failures[data.get("turn")] = failure["code"]
            if event["type"] != "turn/end":
                continue
            reason = event["data"]["reason"]
            if reason["kind"] != "completed":
                failure = reason.get("error", {}).get("code")
                # The provider's typed finish failure binds the code to a model request;
                # a matching string elsewhere (including a tool result) cannot do so.
                category = (
                    "model"
                    if failure and model_failures.get(data.get("turn")) == failure
                    else "harness"
                )
                code = failure or "DSH_TURN_INCOMPLETE"
                break
        if category is None and (not collection.get("complete") or execution.get("exit_code") != 0):
            category, code, pointer = (
                "environment",
                "INCOMPLETE_SANDBOX_EVIDENCE",
                "collection.json",
            )
    if category is None:
        return None
    return {"error_class": category, "error_code": code, "raw_pointer": pointer}


def permission_denials(events: list[dict]) -> list[dict]:
    """Only the verified structured FsError and its bound tool call establish a refusal."""
    calls, result = {}, []
    for item in events:
        if item["type"] != "session_event":
            continue
        event = item["payload"]["event"]
        data = event["data"]
        if event["type"] == "tool/call":
            calls[data["callId"]] = data
        elif event["type"] == "tool/result" and data.get("error") == {
            "name": "FsError",
            "code": "FS_SANDBOX_DENIED",
        }:
            message = data["message"]
            call_id = message["source"]["callId"]
            call = calls.get(call_id)
            if not call or call["name"] not in {"write", "edit"}:
                continue
            if not any(block.get("isError") is True for block in message["content"]):
                continue
            try:
                arguments = json.loads(call["arguments"])
            except json.JSONDecodeError:
                continue
            if not isinstance(arguments, dict) or not isinstance(arguments.get("file_path"), str):
                continue
            result.append(
                {
                    "call_id": call_id,
                    "tool": call["name"],
                    "input": arguments,
                    "error_code": "FS_SANDBOX_DENIED",
                    "raw_ref": item["raw_ref"],
                    "source": "harness_permission",
                }
            )
    return result
