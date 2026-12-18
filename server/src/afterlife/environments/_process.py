"""Run one operator command under a deadline, including its descendants."""

from __future__ import annotations

import ctypes
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import BinaryIO

MAX_OUTPUT = 2 * 1024 * 1024


class Stopped(RuntimeError):
    """Whoever asked for the rebuild no longer wants it, or is shutting down."""


@contextmanager
def _tree(
    args: list[str],
    *,
    cwd: Path,
    env: dict[str, str],
    stdout: BinaryIO,
    stderr: BinaryIO,
) -> Iterator[subprocess.Popen[bytes]]:
    if os.name != "nt":
        with subprocess.Popen(
            args,
            cwd=cwd,
            env=env,
            stdout=stdout,
            stderr=stderr,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        ) as child:
            try:
                yield child
            finally:
                with suppress(ProcessLookupError):
                    os.killpg(child.pid, signal.SIGKILL)
        return

    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    job = kernel.CreateJobObjectW(None, None)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    # Hold the launcher until it belongs to the job. Even a short-lived command's
    # grandchildren then belong to the same job and can be terminated together.
    launcher = (
        "import subprocess,sys\n"
        "if sys.stdin.buffer.read(1) == b'!':\n"
        "    sys.exit(subprocess.call(sys.argv[1:], stdin=subprocess.DEVNULL))"
    )
    try:
        with subprocess.Popen(
            [sys._base_executable, "-I", "-S", "-c", launcher, *args],
            cwd=cwd,
            env=env,
            stdin=subprocess.PIPE,
            stdout=stdout,
            stderr=stderr,
        ) as child:
            try:
                if not kernel.AssignProcessToJobObject(job, int(child._handle)):
                    raise ctypes.WinError(ctypes.get_last_error())
                assert child.stdin is not None
                child.stdin.write(b"!")
                child.stdin.close()
                yield child
            finally:
                kernel.TerminateJobObject(job, 1)
                child.kill()
    finally:
        kernel.CloseHandle(job)


def run(
    args: list[str],
    *,
    cwd: Path,
    env: dict[str, str],
    deadline: float,
    stop: threading.Event | None = None,
) -> tuple[int, bytes, bytes]:
    if time.monotonic() >= deadline:
        raise TimeoutError("Rebuild timed out.")
    with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
        with _tree(args, cwd=cwd, env=env, stdout=stdout, stderr=stderr) as child:
            while child.poll() is None:
                if stop is not None and stop.is_set():
                    raise Stopped("The rebuild was stopped.")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("Rebuild timed out.")
                if any(os.fstat(stream.fileno()).st_size > MAX_OUTPUT for stream in (stdout, stderr)):
                    raise ValueError("Rebuild output exceeded its byte limit.")
                with suppress(subprocess.TimeoutExpired):
                    child.wait(timeout=min(remaining, 0.1))
        stdout.seek(0)
        stderr.seek(0)
        output = stdout.read(MAX_OUTPUT + 1)
        errors = stderr.read(MAX_OUTPUT + 1)
        if max(len(output), len(errors)) > MAX_OUTPUT:
            raise ValueError("Rebuild output exceeded its byte limit.")
        return child.returncode, output, errors
