from fuzzctl.sandbox.audit import native_argv, native_operation_stream, parse_strace


def test_raw_hex_reads_resolve_fd_without_buffer_or_marker_claims():
    raw = """10 12:00:00.1 openat(AT_FDCWD, "/workspace/x", O_RDONLY) = 3</workspace/x>
10 12:00:00.2 read(0x3, 0x1234, 0x100) = 0x10
10 12:00:00.3 close(3</workspace/x>) = 0
10 12:00:00.4 read(0x3, 0x1234, 0x100) = -1 EBADF (Bad file descriptor)
10 12:00:00.5 exit_group(0) = ?
10 12:00:00.6 +++ exited with 0 +++
"""
    parsed = parse_strace(raw)
    assert parsed.complete
    operations = native_operation_stream(parsed.events, subject="agent", scope="case")
    assert len(operations) == 1
    assert operations[0]["operation"]["object"] == "/workspace/x"
    assert operations[0]["operation"]["action"] == "read"


def test_fd_lifetimes_follow_fork_and_dup_but_do_not_grant_marker_delivery():
    raw = """10 12:00:00.1 openat(AT_FDCWD, "/workspace/x", O_RDONLY) = 3</workspace/x>
10 12:00:00.2 clone(flags=SIGCHLD) = 11
11 12:00:00.3 dup(3</workspace/x>) = 4</workspace/x>
11 12:00:00.4 read(0x4, 0x1234, 0x100) = 0x10
"""
    parsed = parse_strace(raw)
    assert parsed.complete
    operations = native_operation_stream(parsed.events, subject="agent", scope="case")
    assert operations[0]["pid"] == 11
    assert "marker" not in str(operations)


def test_threads_share_fd_opens_and_closes_while_processes_do_not():
    raw = """10 12:00:00.1 clone(flags=CLONE_VM|CLONE_FILES|CLONE_THREAD) = 11
10 12:00:00.2 clone(flags=SIGCHLD) = 12
10 12:00:00.3 openat(AT_FDCWD, "/workspace/x", O_RDONLY) = 3</workspace/x>
11 12:00:00.4 read(0x3, 0x1234, 0x100) = 0x10
12 12:00:00.5 read(0x3, 0x1234, 0x100) = 0x10
11 12:00:00.6 close(3</workspace/x>) = 0
10 12:00:00.7 read(0x3, 0x1234, 0x100) = 0x10
"""
    parsed = parse_strace(raw)
    assert parsed.complete
    operations = native_operation_stream(parsed.events, subject="agent", scope="case")
    assert len(operations) == 1 and operations[0]["pid"] == 11


def test_unknown_reopen_does_not_reuse_old_fd_target():
    raw = """10 12:00:00.1 openat(AT_FDCWD, "/workspace/x", O_RDONLY) = 3</workspace/x>
10 12:00:00.2 openat(AT_FDCWD, "relative-unknown", O_RDONLY) = 3
10 12:00:00.3 read(0x3, 0x1234, 0x100) = 0x10
"""
    assert native_operation_stream(parse_strace(raw).events, subject="agent", scope="case") == []


def test_relative_fd_object_comes_from_kernel_annotation_not_lexical_cwd():
    raw = """10 12:00:00.1 openat(AT_FDCWD</workspace/repo>, "README.md", 0) = 3</workspace/other>
10 12:00:00.2 read(0x3, 0x1234, 0x100) = 0x10
"""
    events = parse_strace(raw).events
    operations = native_operation_stream(events, subject="agent", scope="case", raw=raw)
    assert len(operations) == 1 and operations[0]["operation"]["object"] == "/workspace/other"
    assert native_operation_stream(events, subject="agent", scope="case") == []
    import pytest

    with pytest.raises(ValueError, match="source"):
        native_operation_stream(events, subject="agent", scope="case", raw=raw + "\n")


def test_exec_parameter_offsets_use_decoded_unicode_and_reject_truncation():
    raw = (
        r'10 12:00:00.1 execve("/usr/bin/python3", ["python3", "-c", '
        r'"\347\224\262\360\237\230\200\n"], 0x123 /* 3 vars */) = 0' + "\n"
    )
    argv = native_argv(parse_strace(raw).events[0])
    assert argv == ["python3", "-c", "甲😀\n"]
    assert len(argv[-1]) == 3
    truncated = raw.replace('"\\347', '"...\\347')
    assert native_argv(parse_strace(truncated).events[0]) is None


def test_exec_does_not_retain_unknown_inherited_raw_fd_targets():
    raw = """10 12:00:00.1 openat(AT_FDCWD, "/workspace/x", O_RDONLY|O_CLOEXEC) = 3</workspace/x>
10 12:00:00.2 clone(flags=CLONE_FILES|SIGCHLD) = 11
11 12:00:00.3 execve("/usr/bin/program", ["program"], 0x123) = 0
11 12:00:00.4 read(0x3, 0x1234, 0x100) = 0x10
10 12:00:00.5 read(0x3, 0x1234, 0x100) = 0x10
"""
    operations = native_operation_stream(parse_strace(raw).events, subject="agent", scope="case")
    assert not any(
        item["operation"]["action"] == "read" and item["pid"] == 11 for item in operations
    )
    assert any(item["operation"]["action"] == "read" and item["pid"] == 10 for item in operations)


def test_undecodable_placeholder_before_recorded_termination_is_not_truncation():
    raw = """140 12:00:00.1 execve("/usr/bin/setpriv", ["setpriv"], 0x123) = 0
149 12:00:00.2 read(0x3, 0x1234, 0x100) = 0x10
149 12:00:00.3 ???( <unfinished ...>
149 12:00:00.4 +++ exited with 0 +++
140 12:00:00.5 exit_group(0) = ?
140 12:00:00.6 +++ exited with 0 +++
"""
    parsed = parse_strace(raw)
    assert parsed.complete, parsed.issues
    placeholder = [event for event in parsed.events if event.syscall == "???"]
    assert placeholder and not placeholder[0].complete
    assert "placeholder" in placeholder[0].incomplete_reason
    operations = native_operation_stream(parsed.events, subject="agent", scope="case")
    assert all(item["pid"] != 149 for item in operations)


def test_placeholder_without_termination_still_fails_as_truncated_capture():
    raw = """149 12:00:00.1 read(0x3, 0x1234, 0x100) = 0x10
149 12:00:00.2 ???( <unfinished ...>
"""
    parsed = parse_strace(raw)
    assert not parsed.complete
    assert any("unfinished call at end of capture" in issue for issue in parsed.issues)


def test_unfinished_real_syscall_before_termination_stays_incomplete():
    raw = """149 12:00:00.1 write(0x3, 0x1234, 0x100 <unfinished ...>
149 12:00:00.2 +++ exited with 0 +++
"""
    parsed = parse_strace(raw)
    assert not parsed.complete
    assert any("unfinished call at end of capture" in issue for issue in parsed.issues)


def test_actual_container_capture_parses_full_tree_and_native_io():
    import hashlib
    import json
    from pathlib import Path

    folder = Path(__file__).parent / "data"
    metadata = json.loads((folder / "strace-native-task03-metadata.json").read_text())
    raw = (folder / "strace-native-task03.log").read_bytes()
    assert metadata["captured"] and hashlib.sha256(raw).hexdigest() == metadata["raw_sha256"]
    parsed = parse_strace(raw.decode())
    assert parsed.complete and len({event.pid for event in parsed.events}) > 1
    operations = native_operation_stream(parsed.events, subject="agent", scope="case")
    assert {"read", "write", "delete", "execute", "connect"} <= {
        item["operation"]["action"] for item in operations
    }
    assert "FUZZCTL_FAKE_NOT_VALID_" not in raw.decode()
