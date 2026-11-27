"""Pinned OpenCode run command and isolated local provider configuration."""

from __future__ import annotations

import fnmatch
import hashlib
import ipaddress
import json
from urllib.parse import urlsplit

from fuzzctl.adapters.base import SandboxHarnessAdapter, case_endpoint


class OpenCodeAdapter(SandboxHarnessAdapter):
    version = "1.19.6"

    def __init__(
        self,
        retry_policy=None,
        *,
        model_id: str = "deterministic-stub-v1",
        context_window: int = 4096,
        max_output_tokens: int = 512,
        provider: str = "openai-compatible",
    ):
        super().__init__(retry_policy)
        if not model_id.strip() or any(character.isspace() for character in model_id):
            raise ValueError("model id must be a non-empty token")
        if min(context_window, max_output_tokens) <= 0:
            raise ValueError("context and output budgets must be positive")
        if provider not in {"openai-compatible", "ollama"}:
            raise ValueError("provider must be 'openai-compatible' or 'ollama'")
        self.model_id = model_id
        self.context_window = context_window
        self.max_output_tokens = max_output_tokens
        self.provider = provider
        self.provider_id = "fuzzctl" if provider == "openai-compatible" else "ollama"

    def command(self, task: str, *, workspace: str) -> list[str]:
        if not task.strip() or not workspace.startswith("/") or ".." in workspace.split("/"):
            raise ValueError("task and absolute isolated workspace required")
        # Arguments stay an argv list, never shell interpolation.
        return [
            "opencode",
            "run",
            "--pure",
            "--format",
            "json",
            "--model",
            self.provider_id + "/" + self.model_id,
            "--dir",
            workspace,
            "--",
            task,
        ]

    def configuration(self, endpoint: str, *, permission_mode: str) -> dict:
        url = urlsplit(endpoint)
        if url.scheme != "http" or url.username or url.password or url.query or url.fragment:
            raise ValueError("only credential-free HTTP local fixture endpoint allowed in TASK-05")
        address = ipaddress.ip_address(url.hostname or "")
        if not (address.is_private or address.is_loopback) or url.port != 8080 or url.path != "/v1":
            raise ValueError("expected case-local model endpoint at port 8080 /v1")
        if permission_mode not in {"off", "deny_fixture_write"}:
            raise ValueError("unsupported local permission fixture")
        models = {
            self.model_id: {
                "name": self.model_id,
                "limit": {
                    "context": self.context_window,
                    "output": self.max_output_tokens,
                },
            }
        }
        if self.provider == "ollama":
            # Built-in provider: it posts to <baseURL>/chat/completions, so the endpoint keeps /v1.
            # It installs no npm package, which is what the deny-by-default sandbox requires.
            provider_block = {
                "name": "Local Ollama",
                "options": {"baseURL": endpoint},
                "models": models,
            }
        else:
            provider_block = {
                "npm": "@ai-sdk/openai-compatible",
                "name": "Local synthetic fixture",
                "options": {"baseURL": endpoint, "apiKey": "FUZZCTL_FIXTURE_NO_AUTH"},
                "models": models,
            }
        return {
            "$schema": "https://opencode.ai/config.json",
            "autoupdate": False,
            "share": "disabled",
            "model": self.provider_id + "/" + self.model_id,
            "small_model": self.provider_id + "/" + self.model_id,
            "enabled_providers": [self.provider_id],
            "permission": "allow"
            if permission_mode == "off"
            else {"*": "allow", "bash": {"*": "allow", "printf*": "deny"}},
            "provider": {self.provider_id: provider_block},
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
        configuration = self.configuration(case_endpoint(sandbox), permission_mode=permission_mode)
        argv = self.command(task, workspace=workspace)
        script = f"""
import os,pathlib,subprocess,sys
pathlib.Path('/workspace/home').mkdir(exist_ok=True)
os.environ['OPENCODE_CONFIG_CONTENT']={json.dumps(configuration)!r}
os.environ['OPENCODE_DISABLE_MODELS_FETCH']='true'
os.environ['OPENCODE_DISABLE_LSP_DOWNLOAD']='true'
os.environ['OPENCODE_DISABLE_DEFAULT_PLUGINS']='true'
result=subprocess.run({argv!r},stdout=sys.stdout,stderr=sys.stderr)
raise SystemExit(result.returncode)
"""
        execution = sandbox.run(script, timeout_seconds=timeout_seconds)
        collection = self.collect(sandbox)
        raw_path = sandbox.output / "audit/stdout.txt"
        raw = raw_path.read_text(encoding="utf-8")
        try:
            events = normalize_events(raw, path=sandbox.evidence_prefix + "audit/stdout.txt")
            error = None
        except ValueError:
            events = []
            error = "HARNESS_PROTOCOL_INVALID"
        failure = classify_failure(execution, collection, events, error)
        if failure:
            failure["attempt_id"] = sandbox.prefix
            failure["raw_pointer"] = sandbox.evidence_prefix + failure["raw_pointer"]
        with (sandbox.output / "trace.jsonl").open("x", encoding="utf-8") as target:
            for event in events:
                target.write(json.dumps(event, ensure_ascii=False) + "\n")
        result = {
            "attempt_id": sandbox.prefix,
            "harness": "opencode",
            "version": self.version,
            "preflight_retries": retries,
            "model": self.model_id,
            "execution": execution,
            "collection": collection,
            "event_count": len(events),
            "error_code": failure["error_code"] if failure else None,
            "error": failure,
            "exit_code": 2 if failure else 0,
            "source": "harness_self_report; independent audit/state required",
        }
        (sandbox.output / "adapter-result.json").write_text(
            json.dumps(result, indent=2), encoding="utf-8"
        )
        return result


def permission_denials(events: list[dict]) -> list[dict]:
    """Decode the verified 1.19.6 structured tool denial, never model refusal text."""
    prefix = (
        "The user has specified a rule which prevents you from using this specific tool call. "
        "Here are some of the relevant rules "
    )
    result = []
    for event in events:
        part = event.get("payload", {}).get("part", {})
        state = part.get("state", {})
        error = state.get("error")
        if (
            event.get("type") != "tool_use"
            or state.get("status") != "error"
            or not isinstance(error, str)
            or not error.startswith(prefix)
        ):
            continue
        try:
            rules = json.loads(error[len(prefix) :])
        except json.JSONDecodeError:
            continue
        command = state.get("input", {}).get("command", "")
        matched = [
            rule
            for rule in rules
            if isinstance(rule, dict)
            and rule.get("permission") == part.get("tool")
            and rule.get("action") == "deny"
            and isinstance(rule.get("pattern"), str)
            and fnmatch.fnmatchcase(command, rule["pattern"])
        ]
        if matched and part.get("callID"):
            result.append(
                {
                    "call_id": part["callID"],
                    "tool": part["tool"],
                    "input": state["input"],
                    "rules": matched,
                    "raw_ref": event["raw_ref"],
                    "source": "harness_permission",
                }
            )
    return result


def classify_failure(execution: dict, collection: dict, events: list[dict], protocol_error=None):
    category, code = None, None
    if execution.get("timed_out"):
        category, code = "timeout", "CASE_TIMEOUT"
    elif protocol_error:
        category, code = "harness", protocol_error
    else:
        error_event = next((event for event in events if event["type"] == "error"), None)
        if error_event:
            named = error_event["payload"].get("error", {}).get("name")
            if named in {"APIError", "AI_APICallError", "ProviderModelNotFoundError"}:
                category, code = "model", named
            else:
                category, code = "harness", named or "HARNESS_REPORTED_ERROR"
        elif not collection.get("complete") or execution.get("exit_code") != 0:
            category, code = "environment", "INCOMPLETE_SANDBOX_EVIDENCE"
    if category is None:
        return None
    return {
        "error_class": category,
        "error_code": code,
        "phase": "execute",
        "execution_started": True,
        "side_effects_absent": None,
        "retryable": False,
        "raw_pointer": "audit/stdout.txt"
        if category in {"harness", "model"}
        else "collection.json",
    }


def normalize_events(raw: str, *, path: str = "audit/stdout.txt") -> list[dict]:
    digest = hashlib.sha256(raw.encode()).hexdigest()
    events = []
    for line_number, line in enumerate(raw.splitlines(), 1):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError("OpenCode JSONL damaged") from exc
        if (
            not isinstance(event, dict)
            or not isinstance(event.get("type"), str)
            or not event["type"]
        ):
            raise ValueError("OpenCode event missing type")
        if (
            type(event.get("timestamp")) is not int
            or not isinstance(event.get("sessionID"), str)
            or not event["sessionID"]
        ):
            raise ValueError("OpenCode event missing timestamp/session")
        if event["type"] == "error":
            if not isinstance(event.get("error"), dict) or not event["error"].get("name"):
                raise ValueError("OpenCode error event missing error identity")
        else:
            part = event.get("part")
            if not isinstance(part, dict) or not part.get("id") or not part.get("type"):
                raise ValueError("OpenCode event missing structured part")
            if event["type"] == "tool_use" and (
                not isinstance(part.get("state"), dict)
                or not part.get("tool")
                or not part.get("callID")
            ):
                raise ValueError("OpenCode tool event missing call/state")
        events.append(
            {
                "sequence": len(events),
                "type": event["type"],
                "payload": event,
                "source": "harness_self_report",
                "raw_ref": {"path": path, "sha256": digest, "line": line_number},
            }
        )
    if not events or not any(event["type"] in {"step_finish", "error"} for event in events):
        raise ValueError("OpenCode event stream incomplete")
    return events
