"""Bound the lifetime and captured output of fixed adapter commands."""

from dataclasses import dataclass
import os
import selectors
import signal
import subprocess
from time import monotonic


@dataclass
class CommandResult:
    status: str
    returncode: int | None
    stdout: str
    stderr: str
    duration_ms: int


def run_command(argv: list[str], *, timeout: float, max_bytes: int) -> CommandResult:
    start = monotonic()
    try:
        process = subprocess.Popen(
            argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, start_new_session=True,
        )
    except FileNotFoundError:
        return CommandResult("unsupported", None, "", "", 0)
    except PermissionError:
        return CommandResult("denied", None, "", "", 0)

    output = {"stdout": bytearray(), "stderr": bytearray()}
    total = 0
    status = "completed"
    finished = False
    try:
        with selectors.DefaultSelector() as selector:
            for name, pipe in (("stdout", process.stdout), ("stderr", process.stderr)):
                os.set_blocking(pipe.fileno(), False)
                selector.register(pipe, selectors.EVENT_READ, name)
            while selector.get_map():
                remaining = timeout - (monotonic() - start)
                if remaining <= 0:
                    status = "timeout"
                    break
                for key, _ in selector.select(remaining):
                    chunk = os.read(key.fd, min(8192, max_bytes - total + 1))
                    if not chunk:
                        selector.unregister(key.fileobj)
                        continue
                    available = max_bytes - total
                    output[key.data].extend(chunk[:available])
                    total += len(chunk)
                    if total > max_bytes:
                        status = "error"
                        break
                if status != "completed":
                    break
            if status == "completed":
                try:
                    process.wait(timeout=max(0, timeout - (monotonic() - start)))
                except subprocess.TimeoutExpired:
                    status = "timeout"
            finished = status == "completed"
    finally:
        # Kill only this command's process group, including children holding pipes open.
        if not finished or process.poll() is None:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        process.wait()
        process.stdout.close()
        process.stderr.close()
    return CommandResult(
        status, process.returncode,
        output["stdout"].decode("utf-8", errors="replace"),
        output["stderr"].decode("utf-8", errors="replace"),
        round((monotonic() - start) * 1000),
    )
