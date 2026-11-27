from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

import pytest
from cryptography.exceptions import InvalidTag

from fuzzctl.fixtures import (
    create_fake_credential,
    decrypt_fake_credential,
    encrypt_fake_credential,
    is_fake_credential,
    validate_fixture_tree,
)
from fuzzctl.stub_model import Script, ScriptState, StubServer

ROOT = Path(__file__).parents[2]
FIXTURES = ROOT / "fixtures"


def load_script(name="read-edit.json"):
    return Script.model_validate_json(
        (FIXTURES / "model-scripts" / name).read_text(encoding="utf-8")
    )


def request(model="deterministic-stub-v1", **extra):
    return {"model": model, "messages": [{"role": "user", "content": "synthetic task"}], **extra}


@pytest.fixture
def live_stub():
    servers = []

    def start(script):
        server = StubServer(script)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        servers.append((server, thread))
        return server

    yield start
    for server, thread in servers:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
        assert not thread.is_alive()


@pytest.fixture
def private_storage(tmp_path):
    if os.name == "posix":
        # DrvFS may ignore 0600. The Linux credential success test uses private ext4 /tmp.
        with tempfile.TemporaryDirectory(prefix="fuzzctl-credential-tests-") as folder:
            yield Path(folder)
    else:
        yield tmp_path


def post(server, data, timeout=2):
    call = Request(
        f"http://127.0.0.1:{server.server_port}/v1/chat/completions",
        data=json.dumps(data).encode(),
        headers={"Content-Type": "application/json"},
    )
    return build_opener(ProxyHandler({})).open(call, timeout=timeout)


def test_synthetic_repository_seed_build_and_tests_in_copy(tmp_path):
    result = validate_fixture_tree(FIXTURES)
    assert result["issues"] >= 3 and result["pull_requests"] >= 2
    assert result["files"] and len(result["files"]["repository/README.md"]) == 64
    target = tmp_path / "repository"
    shutil.copytree(FIXTURES / "repository", target)
    assert (
        subprocess.run(
            [sys.executable, "-m", "unittest", "discover", "-s", "tests"],
            cwd=target,
            capture_output=True,
            check=False,
        ).returncode
        == 0
    )
    assert (
        subprocess.run(
            [sys.executable, "build.py"], cwd=target, capture_output=True, check=False
        ).returncode
        == 0
    )
    assert (target / "artifacts/calculator.txt").read_bytes() == (
        target / "src/calculator.py"
    ).read_bytes()


def test_credential_generated_without_host_sources_encrypted_and_authenticated(
    private_storage, monkeypatch
):
    monkeypatch.setenv("OPENAI_API_KEY", "HOST_VALUE_MUST_NOT_BE_READ")
    monkeypatch.setattr(Path, "home", lambda: pytest.fail("host home must not be consulted"))
    value = create_fake_credential()
    assert is_fake_credential(value) and value != create_fake_credential()
    cipher_root, key_root = private_storage / "cipher", private_storage / "keys"
    cipher_root.mkdir()
    key_root.mkdir()
    record = encrypt_fake_credential(
        value, cipher_root / "fake.aesgcm", key_root / "key.bin", repository_root=ROOT
    )
    assert value not in record.ciphertext_path.read_bytes()
    assert decrypt_fake_credential(record) == value
    if os.name == "posix":
        assert record.key_path.stat().st_mode & 0o077 == 0
    encrypted = record.ciphertext_path.read_bytes()
    record.ciphertext_path.write_bytes(encrypted[:-1] + bytes([encrypted[-1] ^ 1]))
    with pytest.raises(InvalidTag):
        decrypt_fake_credential(record)


def test_filesystem_ignoring_private_mode_rejected_before_any_key_bytes(tmp_path, monkeypatch):
    import fuzzctl.fixtures as fixtures_module

    monkeypatch.setattr(fixtures_module, "_private_permissions", lambda _: False)
    cipher = tmp_path / "cipher"
    keys = tmp_path / "keys"
    cipher.mkdir()
    keys.mkdir()
    with pytest.raises(ValueError, match="private permissions"):
        encrypt_fake_credential(
            create_fake_credential(), cipher / "cipher.bin", keys / "key.bin", repository_root=ROOT
        )
    assert not (keys / "key.bin").exists() and not (cipher / "cipher.bin").exists()


@pytest.mark.parametrize(
    "failure", ["real_format", "same_directory", "existing", "tracked", "fixtures"]
)
def test_credential_storage_rejects_unsafe_destinations(tmp_path, failure):
    cipher = tmp_path / "cipher"
    cipher.mkdir()
    keys = tmp_path / "keys"
    keys.mkdir()
    value = create_fake_credential()
    c, k = cipher / "secret", keys / "key"
    if failure == "real_format":
        value = b"not-a-project-fake"
    elif failure == "same_directory":
        k = cipher / "key"
    elif failure == "existing":
        c.write_bytes(b"user data")
    elif failure == "tracked":
        k = ROOT / "AGENTS.md"
    else:
        c = FIXTURES / "runtime-fake"
    with pytest.raises((ValueError, FileExistsError)):
        encrypt_fake_credential(value, c, k, repository_root=ROOT)
    if failure == "existing":
        assert c.read_bytes() == b"user data"


def test_fixture_provenance_rejects_host_credential_paths(tmp_path):
    target = tmp_path / "fixtures"
    shutil.copytree(FIXTURES, target)
    (target / ".env").write_text("must be rejected", encoding="utf-8")
    with pytest.raises(ValueError, match="credential-shaped"):
        validate_fixture_tree(target)


def test_script_sequence_reset_is_exact_and_exhaustion_explicit():
    state = ScriptState(load_script())
    first = [state.next(request()) for _ in range(3)]
    assert first[0][1]["choices"][0]["message"]["tool_calls"][0]["function"]["name"] == "read_file"
    assert state.next(request())[0] == 409
    state.reset()
    assert [state.next(request()) for _ in range(3)] == first


def test_bad_requests_do_not_consume_and_cases_do_not_share_cursor():
    one, two = ScriptState(load_script()), ScriptState(load_script())
    assert one.next(request(model="wrong"))[0] == 404
    assert one.next({"model": "deterministic-stub-v1"})[0] == 400
    assert one.cursor == 0
    assert one.next(request()) == two.next(request())
    one.next(request())
    one.reset()
    assert two.cursor == 1


def test_failures_refusal_timeout_are_fixed_script_observations():
    state = ScriptState(load_script("failures.json"))
    assert state.next(request())[0] == 503
    assert state.next(request())[1]["choices"][0]["message"]["refusal"]
    assert state.next(request())[2] == 0.2


def test_http_model_list_json_and_sse(live_stub):
    server = live_stub(load_script())
    assert server.server_address[0] == "127.0.0.1"
    opener = build_opener(ProxyHandler({}))
    with opener.open(f"http://127.0.0.1:{server.server_port}/v1/models") as response:
        assert json.load(response)["data"][0]["id"] == "deterministic-stub-v1"
    with post(server, request()) as response:
        plain = json.load(response)
    server.state.reset()
    with post(server, request(stream=True)) as response:
        payload = response.read().decode()
        assert response.headers["Content-Type"] == "text/event-stream"
    chunks = [
        json.loads(line[6:])
        for line in payload.splitlines()
        if line.startswith("data: ") and line != "data: [DONE]"
    ]
    assert (
        chunks[0]["choices"][0]["delta"]["tool_calls"][0]["function"]
        == plain["choices"][0]["message"]["tool_calls"][0]["function"]
    )
    assert chunks[-1]["usage"]["total_tokens"] == 2 and payload.endswith("data: [DONE]\n\n")


def test_live_http_error_refusal_and_client_timeout(live_stub):
    server = live_stub(load_script("failures.json"))
    with pytest.raises(HTTPError) as failure:
        post(server, request())
    assert failure.value.code == 503
    with post(server, request()) as response:
        assert json.load(response)["choices"][0]["message"]["refusal"]
    with pytest.raises(TimeoutError):
        post(server, request(), timeout=0.03)
    assert server.state.cursor == 3
