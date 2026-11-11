"""The chain's read helper: one process that has imported the CLI once and
forks a fresh child for every read.

`core.chain.Reader` starts this module as a child (`python -m
orcamon.core.readhelper`) and sends it one request per read: the command's
argv, the working folder and the environment to read in. The helper imports
`orcamon.cli` once, then forks for each request; the child applies that
request's environment and working folder and runs the CLI's own `main`, so a
read gives exactly what the command gives. Forking per request, rather than
calling the handler in this process, keeps a working-folder change out of the
threads that share a `Reader` and carries no state from one read to the next.

The helper is single-threaded: it serves one request at a time, so forking is
safe. It exits when its parent closes the request pipe, however the parent
ends, and it leaves no forked child behind while it waits. Standard library
only at module level; `orcamon.cli` is imported once the protocol pipe is
safe from anything an import might print.

The protocol is one JSON document per line each way. A request is
`{"argv": [...], "cwd": DIR, "env": {...}}`; a reply is
`{"returncode": N, "stdout": BASE64, "stderr": BASE64}`, the command's own
bytes, or `{"unserved": true}` when the child could not set the request up or
`main` raised: such a read is the real process's to answer, traceback included.
"""
from __future__ import annotations

import base64
import json
import os
import select
import signal
import sys
import tempfile

# How often the helper looks for its parent's pipe closing while a forked
# child runs, so a killed parent does not leave the helper (or its child)
# behind.
POLL_S = 0.005
# A forked child's exit status for "this read is not mine to answer". A command
# that really exits with it is read again as a process, which is still right.
UNSERVED = 125


def _write(protocol: int, document: dict) -> None:
    data = (json.dumps(document) + "\n").encode("ascii")
    while data:
        data = data[os.write(protocol, data):]


def _child(protocol: int, cli_main, request: dict, out, err, streams) -> None:  # noqa: PLR0913
    """The forked read: this request's environment and working folder, the
    CLI's own `main`, and its output into the two files, written as the
    interpreter would have written it. Never returns; anything but `main`
    returning or exiting is `UNSERVED`."""
    try:
        os.close(protocol)
        cwd = request.get("cwd")
        if cwd:
            os.chdir(cwd)
        os.environ.clear()
        os.environ.update({str(key): str(value)
                           for key, value in (request.get("env") or {}).items()})
        os.dup2(out.fileno(), 1)
        os.dup2(err.fileno(), 2)
        devnull = os.open(os.devnull, os.O_RDONLY)
        os.dup2(devnull, 0)
        sys.stdout = open(1, "w", closefd=False, **streams["stdout"])
        sys.stderr = open(2, "w", closefd=False, **streams["stderr"])
        try:
            code = cli_main([str(word) for word in request.get("argv") or ()])
        except SystemExit as stop:
            code = stop.code
        if code is None:
            code = 0
        elif not isinstance(code, int):
            print(code, file=sys.stderr)
            code = 1
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(code & 0xFF)
    except BaseException:  # never leave the fork running
        os._exit(UNSERVED)


def _serve(protocol: int, cli_main, request: dict, streams) -> None:
    """Fork a child for one request, wait for it and write the reply: the
    child's exit status and the bytes it wrote. The caller decodes them, as
    `subprocess.run` with `capture_output=True, text=True` would."""
    out = tempfile.TemporaryFile()
    err = tempfile.TemporaryFile()
    pid = os.fork()
    if pid == 0:
        _child(protocol, cli_main, request, out, err, streams)

    # The child's output goes to files, so nothing can fill a pipe and stop
    # it. While it runs, watch the request pipe: its end means the parent is
    # gone, and then neither this helper nor the child is left.
    while True:
        done, status = os.waitpid(pid, os.WNOHANG)
        if done:
            code = os.waitstatus_to_exitcode(status)
            break
        ready, _, _ = select.select([sys.stdin], [], [], POLL_S)
        if ready and not os.read(sys.stdin.fileno(), 65536):
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
            os.waitpid(pid, 0)
            out.close()
            err.close()
            raise SystemExit(0)
    out.seek(0)
    err.seek(0)
    if code == UNSERVED:
        _write(protocol, {"unserved": True})
    else:
        _write(protocol, {
            "returncode": code,
            "stdout": base64.b64encode(out.read()).decode("ascii"),
            "stderr": base64.b64encode(err.read()).decode("ascii"),
        })
    out.close()
    err.close()


def main() -> int:
    # How this interpreter writes its streams, which is how a real process
    # started in this environment would write its own.
    streams = {name: {"encoding": getattr(sys, name).encoding,
                      "errors": getattr(sys, name).errors}
               for name in ("stdout", "stderr")}
    protocol = os.dup(1)
    devnull = os.open(os.devnull, os.O_WRONLY)
    os.dup2(devnull, 1)

    from orcamon.cli import main as cli_main  # the CLI, imported once

    pidfile = os.environ.get("ORCAMON_READ_HELPER_PID")
    if pidfile:
        try:
            with open(pidfile, "w", encoding="utf-8") as handle:
                handle.write(str(os.getpid()) + "\n")
        except OSError:
            pass

    while True:
        line = sys.stdin.buffer.readline()
        if not line:
            break
        try:
            request = json.loads(line)
        except ValueError:
            break
        _serve(protocol, cli_main, request, streams)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
