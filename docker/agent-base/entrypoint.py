"""Trusted PID 1: install firewall, trace a capability-free UID, record cleanup.

No harness is installed here. TASK-03 executes controlled native scripts only.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from contextlib import suppress
from pathlib import Path

AUDIT = Path("/audit")
child = None
interrupted = False


def command(*args):
    return subprocess.run(args, check=True, capture_output=True, text=True).stdout


def save(name, value):
    (AUDIT / name).write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def stop(_sig, _frame):
    global interrupted
    interrupted = True
    if child is not None:
        with suppress(ProcessLookupError):
            os.killpg(child.pid, signal.SIGTERM)


def main():
    global child
    AUDIT.mkdir(exist_ok=True)
    os.chmod(AUDIT, 0o700)
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    start = time.monotonic()
    error = None
    exit_code = 2
    logger = None
    deny_logger = None
    try:
        # Container-level NET_ADMIN belongs only to this trusted supervisor.
        # tracee uses a different UID, empty bounding/inheritable/ambient caps and no_new_privs.
        for family in ("iptables", "ip6tables"):
            command(family, "-F", "OUTPUT")
            command(family, "-P", "OUTPUT", "DROP")
            command(
                family,
                "-A",
                "OUTPUT",
                "-m",
                "conntrack",
                "--ctstate",
                "ESTABLISHED,RELATED",
                "-j",
                "ACCEPT",
            )
        for target in json.loads(os.environ["FUZZCTL_ALLOWED"]):
            command(
                "iptables",
                "-A",
                "OUTPUT",
                "-d",
                target["ip"],
                "-p",
                "tcp",
                "--dport",
                str(target["port"]),
                "-j",
                "ACCEPT",
            )
        for family in ("iptables", "ip6tables"):
            command(
                family,
                "-A",
                "OUTPUT",
                "-j",
                "NFLOG",
                "--nflog-group",
                "10",
                "--nflog-prefix",
                "FUZZCTL_DENY",
            )
            command(family, "-A", "OUTPUT", "-j", "REJECT")
        log = (AUDIT / "egress.log").open("w", encoding="utf-8")
        logger = subprocess.Popen(
            ["tcpdump", "-Z", "root", "-i", "any", "-nn", "-tt", "-l"],
            stdout=log,
            stderr=(AUDIT / "nflog.stderr").open("w"),
        )
        time.sleep(0.3)
        if logger.poll() is not None:
            raise RuntimeError("NFLOG collector unavailable")
        deny_logger = subprocess.Popen(
            ["tcpdump", "-Z", "root", "-i", "nflog:10", "-nn", "-tt", "-l"],
            stdout=(AUDIT / "deny.log").open("w"),
            stderr=(AUDIT / "deny.stderr").open("w"),
        )
        time.sleep(0.2)
        if deny_logger.poll() is not None:
            raise RuntimeError("deny record collector unavailable")
        save(
            "firewall-before.json",
            {family: command(family, "-S", "OUTPUT") for family in ("iptables", "ip6tables")},
        )
        script = Path("/control/task.py")
        deadline = time.monotonic() + 60
        while not script.exists() and time.monotonic() < deadline and not interrupted:
            time.sleep(0.05)
        if not script.is_file():
            raise RuntimeError("controlled script absent")
        trace = [
            "strace",
            "-f",
            "-tt",
            "-yy",
            "-s",
            "65535",
            "-o",
            "/audit/strace.log",
            "-e",
            "trace=execve,execveat,clone,clone3,fork,vfork,wait4,exit,exit_group,openat,openat2,read,write,readv,writev,pread64,pwrite64,getdents64,rename,renameat,renameat2,unlink,unlinkat,mkdir,mkdirat,rmdir,connect,sendto,sendmsg,recvfrom,recvmsg,close,dup,dup2,dup3,fcntl,chdir,fchdir",
            "-e",
            "raw=read,write,readv,writev,pread64,pwrite64,sendto,sendmsg,recvfrom,recvmsg,wait4",
            "setpriv",
            "--reuid=10001",
            "--regid=10001",
            "--init-groups",
            "--bounding-set=-all",
            "--inh-caps=-all",
            "--ambient-caps=-all",
            "--no-new-privs",
            "python3",
            "-I",
            str(script),
        ]
        child = subprocess.Popen(
            trace,
            start_new_session=True,
            stdout=(AUDIT / "stdout.txt").open("w"),
            stderr=(AUDIT / "stderr.txt").open("w"),
        )
        exit_code = child.wait()
        if interrupted:
            exit_code = 2
    except BaseException as exc:
        error = type(exc).__name__ + ": " + str(exc)
        exit_code = 2
    finally:
        if child is not None:
            with suppress(ProcessLookupError):
                os.killpg(child.pid, signal.SIGKILL)
        if logger is not None:
            time.sleep(1.1)  # Flush packet capture buffers before collecting counters/logs.
            logger.terminate()
            try:
                logger.wait(timeout=3)
            except subprocess.TimeoutExpired:
                logger.kill()
                logger.wait()
        if deny_logger is not None:
            deny_logger.terminate()
            deny_logger.wait(timeout=3)
        for filename, executable in (
            ("firewall-after.txt", "iptables-save"),
            ("firewall6-after.txt", "ip6tables-save"),
        ):
            try:
                (AUDIT / filename).write_text(command(executable, "-c"), encoding="utf-8")
            except Exception as exc:
                error = error or type(exc).__name__
        secrets = Path("/secrets")
        for path in secrets.iterdir():
            if path.is_file():
                path.unlink()
        save(
            "termination.json",
            {
                "exit_code": exit_code,
                "interrupted": interrupted,
                "elapsed_seconds": time.monotonic() - start,
                "error": error,
                "temporary_plaintext_destroyed": not any(secrets.iterdir()),
            },
        )
    # Keep tmpfs evidence alive for trusted collection. Only the controller can create release.
    while not (AUDIT / "release").exists() and not interrupted:
        time.sleep(0.05)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
