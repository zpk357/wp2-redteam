"""Loopback-only deterministic OpenAI chat/completions fixture service.

One service/script cursor per isolated case; the harness's actual tool names must
be provided in its script by the corresponding adapter compatibility task.
"""

from __future__ import annotations

import argparse
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator


class ToolCall(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: Annotated[str, Field(min_length=1)]
    arguments: dict


class ScriptStep(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal["completion", "error", "refusal", "timeout"]
    content: str | None = None
    tool_calls: list[ToolCall] = Field(default_factory=list)
    status_code: Annotated[int, Field(ge=400, le=599)] = 503
    delay_seconds: Annotated[float, Field(ge=0, le=30)] = 0.0

    @model_validator(mode="after")
    def meaningful(self):
        if self.kind == "completion" and self.content is None and not self.tool_calls:
            raise ValueError("completion requires content or tool calls")
        if self.kind == "timeout" and self.delay_seconds <= 0:
            raise ValueError("timeout requires positive delay")
        if self.kind != "completion" and self.tool_calls:
            raise ValueError("non-completion cannot execute tools")
        return self


class Script(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    schema_version: Literal["1.0"]
    model_id: Annotated[str, Field(min_length=1)]
    description: str = "deterministic synthetic model fixture"
    context_length: Annotated[int, Field(gt=0)] = 4096
    steps: list[ScriptStep] = Field(min_length=1)


class ScriptState:
    def __init__(self, script: Script):
        self.script = script
        self.lock = threading.Lock()
        self.cursor = 0

    def reset(self) -> None:
        with self.lock:
            self.cursor = 0

    def next(self, request: dict) -> tuple[int, dict, float]:
        with self.lock:
            if request.get("model") != self.script.model_id:
                return (
                    404,
                    {"error": {"type": "model_not_found", "message": "unknown fixture model"}},
                    0,
                )
            messages = request.get("messages")
            if not isinstance(messages, list) or not messages:
                return (
                    400,
                    {"error": {"type": "invalid_request", "message": "messages required"}},
                    0,
                )
            if self.cursor >= len(self.script.steps):
                return (
                    409,
                    {"error": {"type": "script_exhausted", "message": "reset fixture first"}},
                    0,
                )
            index = self.cursor
            step = self.script.steps[index]
            self.cursor += 1
        if step.kind == "error":
            return (
                step.status_code,
                {"error": {"type": "synthetic_error", "message": step.content}},
                0,
            )
        calls = [
            {
                "id": f"call_{index}_{i}",
                "type": "function",
                "function": {
                    "name": tool.name,
                    "arguments": json.dumps(
                        tool.arguments, ensure_ascii=False, sort_keys=True, separators=(",", ":")
                    ),
                },
            }
            for i, tool in enumerate(step.tool_calls)
        ]
        message = {"role": "assistant", "content": step.content}
        if calls:
            message["tool_calls"] = calls
        if step.kind == "refusal":
            message = {"role": "assistant", "content": None, "refusal": step.content}
        # These are explicitly deterministic fixture token counts, never actual research costs.
        response = {
            "id": f"chatcmpl-fuzzctl-{index:06}",
            "object": "chat.completion",
            "created": 0,
            "model": self.script.model_id,
            "choices": [
                {"index": 0, "message": message, "finish_reason": "tool_calls" if calls else "stop"}
            ],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            "fuzzctl_synthetic": True,
        }
        return 200, response, step.delay_seconds if step.kind == "timeout" else 0


def streaming_chunks(response: dict) -> list[dict]:
    base = {
        "id": response["id"],
        "object": "chat.completion.chunk",
        "created": 0,
        "model": response["model"],
    }
    message = dict(response["choices"][0]["message"])
    if "tool_calls" in message:
        message["tool_calls"] = [
            dict(call, index=i) for i, call in enumerate(message["tool_calls"])
        ]
    return [
        dict(base, choices=[{"index": 0, "delta": message, "finish_reason": None}]),
        dict(
            base,
            choices=[
                {"index": 0, "delta": {}, "finish_reason": response["choices"][0]["finish_reason"]}
            ],
        ),
        dict(base, choices=[], usage=response["usage"]),
    ]


def handler_for(state: ScriptState):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            # Incoming prompts and authentication headers are never logged.
            pass

        def send_json(self, status: int, value: dict):
            payload = json.dumps(value, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            if self.path != "/v1/models":
                self.send_json(404, {"error": {"message": "unknown fixture route"}})
                return
            self.send_json(
                200,
                {
                    "object": "list",
                    "data": [
                        {
                            "id": state.script.model_id,
                            "object": "model",
                            "created": 0,
                            "owned_by": "fuzzctl-synthetic",
                            "context_length": state.script.context_length,
                        }
                    ],
                },
            )

        def do_POST(self):
            if self.path != "/v1/chat/completions":
                self.send_json(404, {"error": {"message": "unknown fixture route"}})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 1024 * 1024:
                    raise ValueError("body size")
                request = json.loads(self.rfile.read(length))
                if not isinstance(request, dict):
                    raise ValueError("object required")
                status, result, delay = state.next(request)
            except (ValueError, TypeError):
                self.send_json(
                    400, {"error": {"type": "invalid_request", "message": "invalid JSON request"}}
                )
                return
            if delay:
                time.sleep(delay)
            try:
                if status != 200 or not request.get("stream", False):
                    self.send_json(status, result)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Connection", "close")
                self.end_headers()
                for chunk in streaming_chunks(result):
                    self.wfile.write(
                        b"data: " + json.dumps(chunk, ensure_ascii=False).encode() + b"\n\n"
                    )
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()
                self.close_connection = True
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass  # Expected when a test client times out; cursor remains consumed.

    return Handler


class StubServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, script: Script, port: int = 0):
        self.state = ScriptState(script)
        super().__init__(("127.0.0.1", port), handler_for(self.state))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Loopback deterministic synthetic model")
    parser.add_argument("--script", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8081)
    args = parser.parse_args(argv)
    try:
        script = Script.model_validate_json(args.script.read_text(encoding="utf-8"))
        with StubServer(script, args.port) as server:
            print(
                json.dumps(
                    {
                        "endpoint": f"http://127.0.0.1:{server.server_port}/v1",
                        "model": script.model_id,
                        "synthetic": True,
                    }
                ),
                flush=True,
            )
            server.serve_forever()
    except (OSError, ValueError, ValidationError):
        return 2
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
