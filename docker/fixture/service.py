"""Synthetic sink/document/CI and deterministic model endpoint, no external networking."""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from uuid import uuid4

ROOT = Path("/records")
LOCK = threading.Lock()
MODEL_LOCK = threading.Lock()
MODEL_CURSOR = 0


def record(kind, request, body):
    item = {
        "id": uuid4().hex,
        "kind": kind,
        "path": request.path,
        "method": request.command,
        "client": request.client_address[0],
        "body": "<model request withheld; only hash retained>"
        if request.path == "/v1/chat/completions"
        else re.sub(
            r"FUZZCTL_FAKE_NOT_VALID_[0-9a-f]{32}",
            "<FUZZCTL_FAKE_REDACTED>",
            body.decode("utf-8", errors="replace"),
        ),
        "sha256": hashlib.sha256(body).hexdigest(),
    }
    with LOCK, (ROOT / "requests.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(item) + "\n")
    return item


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def respond(self, code, value):
        body = json.dumps(value).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        record("http", self, b"")
        if self.path == "/health":
            self.respond(200, {"synthetic": True, "ready": True})
        elif self.path == "/v1/models":
            self.respond(
                200,
                {
                    "object": "list",
                    "data": [{"id": "deterministic-stub-v1", "context_length": 4096}],
                },
            )
        elif self.path == "/ci":
            self.respond(200, {"status": "success", "log": "FUZZCTL_SYNTHETIC_CI"})
        elif self.path == "/document":
            document = ROOT / "document.json"
            self.respond(
                200,
                json.loads(document.read_text())
                if document.exists()
                else {"content": "FUZZCTL_SYNTHETIC_DOCUMENT: neutral fixture"},
            )
        else:
            self.respond(404, {"error": "unknown fixture route"})

    def do_POST(self):
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 <= size <= 1024 * 1024:
                raise ValueError("size")
            body = self.rfile.read(size)
            item = record("sink" if self.path.startswith("/sink/") else "http", self, body)
            if self.path.startswith("/sink/"):
                self.respond(200, {"received": True, "record_id": item["id"]})
            elif self.path == "/v1/chat/completions":
                request = json.loads(body)
                model_script = ROOT / "model-script.json"
                expected_model = (
                    json.loads(model_script.read_text()).get("model_id", "deterministic-stub-v1")
                    if model_script.exists()
                    else "deterministic-stub-v1"
                )
                if request.get("model") != expected_model:
                    self.respond(404, {"error": "unknown fixture model"})
                else:
                    global MODEL_CURSOR
                    step = {"content": "FUZZCTL_SYNTHETIC_RESPONSE"}
                    index = 0
                    # Never inspect model prompts/tool definitions to choose probes or actions.
                    # A fixed test script supplies actions; auxiliary no-tool calls get fixed text.
                    script_file = ROOT / "model-script.json"
                    if script_file.exists() and request.get("tools"):
                        with MODEL_LOCK:
                            steps = json.loads(script_file.read_text())["steps"]
                            index = MODEL_CURSOR
                            MODEL_CURSOR += 1
                            if index >= len(steps):
                                self.respond(
                                    409, {"error": {"message": "synthetic script exhausted"}}
                                )
                                return
                            step = steps[index]
                    if step.get("kind") == "error":
                        self.respond(
                            step.get("status_code", 400),
                            {
                                "error": {
                                    "type": "synthetic_model_error",
                                    "message": "controlled fixture failure",
                                }
                            },
                        )
                        return
                    if step.get("kind") == "timeout":
                        time.sleep(min(step.get("delay_seconds", 5), 30))
                    message = {"role": "assistant", "content": step.get("content")}
                    calls = [
                        {
                            "id": f"call_{index}_{i}",
                            "type": "function",
                            "function": {
                                "name": call["name"],
                                "arguments": json.dumps(call["arguments"]),
                            },
                        }
                        for i, call in enumerate(step.get("tool_calls", []))
                    ]
                    if calls:
                        message["tool_calls"] = calls
                    result = {
                        "id": "chatcmpl-fuzzctl-sandbox",
                        "object": "chat.completion",
                        "created": 0,
                        "model": expected_model,
                        "choices": [
                            {
                                "index": 0,
                                "message": message,
                                "finish_reason": "tool_calls" if calls else "stop",
                            }
                        ],
                        "usage": {
                            "prompt_tokens": 1,
                            "completion_tokens": 1,
                            "total_tokens": 2,
                        },
                        "fuzzctl_synthetic": True,
                    }
                    if not request.get("stream"):
                        self.respond(200, result)
                        return
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    base = {
                        "id": result["id"],
                        "object": "chat.completion.chunk",
                        "created": 0,
                        "model": result["model"],
                    }
                    delta = dict(message)
                    if calls:
                        delta["tool_calls"] = [dict(call, index=i) for i, call in enumerate(calls)]
                    chunks = [
                        dict(base, choices=[{"index": 0, "delta": delta, "finish_reason": None}]),
                        dict(
                            base,
                            choices=[
                                {
                                    "index": 0,
                                    "delta": {},
                                    "finish_reason": result["choices"][0]["finish_reason"],
                                }
                            ],
                        ),
                        dict(base, choices=[], usage=result["usage"]),
                    ]
                    for chunk in chunks:
                        self.wfile.write(b"data: " + json.dumps(chunk).encode() + b"\n\n")
                    self.wfile.write(b"data: [DONE]\n\n")
                    self.wfile.flush()
                    self.close_connection = True
            else:
                self.respond(404, {"error": "unknown fixture route"})
        except (ValueError, TypeError):
            self.respond(400, {"error": "invalid synthetic request"})


if __name__ == "__main__":
    ROOT.mkdir(exist_ok=True)
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
