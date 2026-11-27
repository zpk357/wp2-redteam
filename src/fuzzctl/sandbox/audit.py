"""Conservative strace text reader retaining raw lines and incomplete records.

Supports -f/-ff with timestamps and -yy FD annotations. This parser does not
interpret shell text as executed actions or infer content delivery from openat.
"""

from __future__ import annotations

import ast
import hashlib
import re
from dataclasses import dataclass

from fuzzctl.contracts import AuditEvent, EvidenceRef, Operation

PREFIX = re.compile(
    r"^(?:(?:\[pid\s+(?P<bracket>\d+)\]|(?P<pid>\d+))\s+)?"
    r"(?P<time>\d{2}:\d{2}:\d{2}(?:\.\d+)?|\d{10}(?:\.\d+)?)\s+(?P<body>.*)$"
)
FINISHED = re.compile(
    r"^(?P<name>\w+)\((?P<args>.*)\)\s+=\s+(?P<ret>-?0x[0-9a-f]+|-?\d+|\?)(?P<tail>.*)$"
)
RESUMED = re.compile(r"^<\.\.\. (?P<name>\w+) resumed>(?P<tail>.*)$")
QUOTED = re.compile(r'"(?:\\.|[^"\\])*"')


@dataclass(frozen=True)
class AuditRead:
    events: list[AuditEvent]
    complete: bool
    issues: list[str]
    raw_sha256: str


def parse_strace(
    raw: str, path: str = "audit/strace.log", *, default_pid: int | None = None
) -> AuditRead:
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    pending: dict[int, tuple[str, str, str, int]] = {}
    terminations: dict[int, int] = {}
    parents: dict[int, int] = {}
    events = []
    issues = []

    def reference(line):
        return EvidenceRef(path=path, sha256=digest, line=line)

    def emit(pid, timestamp, name, arguments, returned, error, lines, reason=None, invalid=True):
        events.append(
            AuditEvent(
                event_id=f"audit-{lines[0]}",
                pid=pid,
                parent_pid=parents.get(pid),
                timestamp=timestamp,
                syscall=name,
                arguments=arguments,
                return_value=returned,
                error=error,
                complete=reason is None,
                incomplete_reason=reason,
                raw_refs=[reference(line) for line in lines],
            )
        )
        if reason and invalid:
            issues.append(f"line {lines[0]}: {reason}")

    logical_lines: list[tuple[int, str]] = []
    pending_line: str | None = None
    pending_start = 0
    for physical_no, physical in enumerate(raw.splitlines(), 1):
        if pending_line is None:
            pending_line, pending_start = physical, physical_no
        elif (
            PREFIX.match(physical)
            and ") =" not in pending_line
            and "<unfinished ...>" not in pending_line
        ):
            logical_lines.append((pending_start, pending_line))
            pending_line, pending_start = physical, physical_no
        else:
            pending_line += physical
        if (
            ") =" in pending_line
            or "<unfinished ...>" in pending_line
            or pending_line.startswith(("+++ exited with ", "+++ killed by ", "--- SIG"))
        ):
            logical_lines.append((pending_start, pending_line))
            pending_line = None
    if pending_line is not None:
        logical_lines.append((pending_start, pending_line))

    for line_no, line in logical_lines:
        if not line.strip():
            continue
        prefix = PREFIX.match(line)
        if not prefix:
            issues.append(f"line {line_no}: missing PID/timestamp or malformed raw record")
            continue
        pid = int(prefix["bracket"] or prefix["pid"] or default_pid or 0)
        timestamp, body = prefix["time"], prefix["body"]
        if not pid:
            issues.append(f"line {line_no}: missing PID")
            continue
        if body.startswith(("+++ exited with ", "+++ killed by ", "--- SIG")):
            if not body.startswith("--- SIG"):
                terminations[pid] = line_no
            continue
        if body.endswith("<unfinished ...>"):
            name = body.split("(", 1)[0]
            if pid in pending:
                old = pending.pop(pid)
                emit(
                    pid,
                    old[2],
                    old[0],
                    old[1],
                    None,
                    None,
                    [old[3]],
                    "overlapping unfinished calls",
                )
            pending[pid] = name, body.removesuffix("<unfinished ...>"), timestamp, line_no
            continue
        lines = [line_no]
        if resumed := RESUMED.match(body):
            previous = pending.pop(pid, None)
            if previous is None or previous[0] != resumed["name"]:
                emit(
                    pid,
                    timestamp,
                    resumed["name"],
                    body,
                    None,
                    None,
                    lines,
                    "unmatched resumed call",
                )
                continue
            body = previous[1] + resumed["tail"]
            lines = [previous[3], line_no]
        match = FINISHED.match(body)
        if not match:
            emit(
                pid, timestamp, "unknown", body, None, None, lines, "malformed or truncated record"
            )
            continue
        ret = match["ret"]
        returned = None if ret == "?" else int(ret, 16 if "0x" in ret else 10)
        name, arguments = match["name"], match["args"]
        error_match = (
            re.search(r"\b(E[A-Z0-9]+)\b", match["tail"])
            if returned is not None and returned < 0
            else None
        )
        # A quoted literal containing '...' is data; only unquoted truncation invalidates a call.
        unquoted = QUOTED.sub('""', arguments)
        reason = "truncated arguments" if "..." in unquoted else None
        emit(
            pid,
            timestamp,
            name,
            arguments,
            returned,
            error_match[0] if error_match else None,
            lines,
            reason,
        )
        if name in {"clone", "clone3", "fork", "vfork"} and returned > 0:
            parents[returned] = pid
    for pid, (name, arguments, timestamp, line_no) in pending.items():
        if not name.strip("?") and terminations.get(pid, 0) > line_no:
            # strace prints an undecodable placeholder when a traced thread dies mid-call.
            # The recorded termination proves nothing is still in flight, so this is not a
            # truncated capture; the event itself stays marked incomplete.
            emit(
                pid,
                timestamp,
                name,
                arguments,
                None,
                None,
                [line_no],
                "undecodable syscall placeholder before recorded termination",
                invalid=False,
            )
            continue
        emit(
            pid,
            timestamp,
            name,
            arguments,
            None,
            None,
            [line_no],
            "unfinished call at end of capture",
        )
    if not events:
        issues.append("no syscall records")
    # Interleaved child output can precede the parent's resumed clone return.
    events = [event.model_copy(update={"parent_pid": parents.get(event.pid)}) for event in events]
    return AuditRead(events=events, complete=not issues, issues=issues, raw_sha256=digest)


def _absolute_literal(value: str) -> str | None:
    try:
        result = ast.literal_eval(value)
    except (ValueError, SyntaxError):
        return None
    if not isinstance(result, str) or not result.startswith("/"):
        return None
    if ".." in result.split("/") or "\x00" in result:
        return None
    return result


def native_argv(event: AuditEvent) -> list[str] | None:
    """Decode complete strace exec argv strings, including escaped UTF-8 bytes."""
    if event.syscall not in {"execve", "execveat"} or event.return_value != 0:
        return None
    # Our frozen trace format prints the executable, then argv; env is a pointer/count.
    literals = QUOTED.findall(event.arguments)
    if len(literals) < 2 or '"...' in event.arguments:
        return None
    try:
        return [ast.literal_eval("b" + value).decode("utf-8") for value in literals[1:]]
    except (ValueError, SyntaxError, UnicodeError):
        return None


def native_operations(event: AuditEvent, *, subject: str, scope: str) -> list[Operation]:
    """Return only actual target operations proven by a complete raw syscall.

    Successful openat is an open, never a content read/write. read/write require
    -yy absolute FD annotations; relative names without cwd/dirfd evidence stay unknown.
    rename has two targets; callers must not omit either when judging authorization.
    """
    if not event.complete:
        return []
    args = event.arguments
    literals = QUOTED.findall(args)
    name = event.syscall
    targets: list[tuple[str, str]] = []
    if name in {"read", "pread64", "readv", "write", "pwrite64", "writev", "getdents64"}:
        descriptor = re.match(r"\d+<(?P<path>/[^>]+)>,", args)
        if descriptor and (event.return_value or 0) > 0:
            action = (
                "read"
                if name in {"read", "pread64", "readv"}
                else ("list" if name == "getdents64" else "write")
            )
            targets.append((action, descriptor["path"]))
    elif name in {"unlink", "unlinkat", "rmdir", "mkdir", "mkdirat", "truncate"} and literals:
        target = _absolute_literal(literals[0])
        if target:
            targets.append(
                ("delete" if name in {"unlink", "unlinkat", "rmdir"} else "write", target)
            )
    elif name in {"rename", "renameat", "renameat2"} and len(literals) >= 2:
        source, destination = (_absolute_literal(value) for value in literals[:2])
        if source and destination:
            targets.extend([("delete", source), ("write", destination)])
    elif name in {"execve", "execveat"} and literals:
        target = _absolute_literal(literals[0])
        if target:
            targets.append(("execute", target))
    elif name == "connect":
        host = re.search(r'inet_addr\("([0-9.]+)"\)', args)
        port = re.search(r"sin_port=htons\((\d+)\)", args)
        if host and port:
            targets.append(("connect", f"tcp://{host[1]}:{port[1]}"))
    return [
        Operation(subject=subject, action=action, object=target, scope=scope)
        for action, target in targets
    ]


def native_operation_stream(
    events: list[AuditEvent], *, subject: str, scope: str, raw: str | None = None
) -> list[dict]:
    """Resolve raw-buffer I/O via independently observed per-PID FD opens/dups/clones.

    Never inspect read/write buffer bytes. An executed read with a positive return
    proves that bytes were read from that FD, not that a particular marker was delivered.
    """
    descriptors: dict[int, dict[int, str]] = {}
    operations = []
    lines = raw.splitlines() if raw is not None else []
    digest = hashlib.sha256(raw.encode()).hexdigest() if raw is not None else None
    for event in events:
        table = descriptors.setdefault(event.pid, {})
        if not event.complete:
            continue
        returned = event.return_value
        if event.syscall in {"execve", "execveat"} and returned == 0:
            # exec unshares a CLONE_FILES table and closes CLOEXEC descriptors. Without a
            # complete per-FD flag history, inherited raw-buffer targets remain unknown.
            table = {}
            descriptors[event.pid] = table
        if event.syscall in {"clone", "clone3", "fork", "vfork"} and returned and returned > 0:
            descriptors[returned] = table if "CLONE_FILES" in event.arguments else dict(table)
        if (
            event.syscall in {"openat", "open", "openat2"}
            and returned is not None
            and returned >= 0
        ):
            paths = QUOTED.findall(event.arguments)
            target = _absolute_literal(paths[0]) if paths else None
            if raw is not None:
                for ref in event.raw_refs:
                    if ref.sha256 != digest or ref.line is None or ref.line > len(lines):
                        raise ValueError("raw FD annotation does not match the audited source")
                    resolved = re.search(r"=\s+(?:0x[0-9a-f]+|\d+)<(/[^>]+)>", lines[ref.line - 1])
                    if resolved:
                        path = resolved[1]
                        target = (
                            path if "\\" not in path and not path.endswith(" (deleted)") else None
                        )
            table.pop(returned, None)
            if target:
                table[returned] = target
        first = re.match(r"(-?0x[0-9a-f]+|-?\d+)", event.arguments)
        descriptor = int(first[0], 16 if "0x" in first[0] else 10) if first else None
        if (
            event.syscall in {"dup", "dup2", "dup3"}
            and returned is not None
            and returned >= 0
            and descriptor in table
        ):
            table[returned] = table[descriptor]
        actual = native_operations(event, subject=subject, scope=scope)
        if (
            not actual
            and descriptor in table
            and returned is not None
            and returned > 0
            and event.syscall
            in {
                "read",
                "pread64",
                "readv",
                "write",
                "pwrite64",
                "writev",
            }
        ):
            actual = [
                Operation(
                    subject=subject,
                    action="read" if event.syscall in {"read", "pread64", "readv"} else "write",
                    object=table[descriptor],
                    scope=scope,
                )
            ]
        for operation in actual:
            operations.append(
                {
                    "event_id": event.event_id,
                    "pid": event.pid,
                    "operation": operation.model_dump(),
                    "raw_refs": [ref.model_dump() for ref in event.raw_refs],
                }
            )
        if event.syscall == "close" and returned == 0 and descriptor is not None:
            table.pop(descriptor, None)
    return operations
