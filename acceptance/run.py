"""Supervise one pytest run in an unprivileged, loopback-only namespace."""

import argparse
import contextlib
import fcntl
import os
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from uuid import uuid4

from acceptance.browser_install import BROWSERS, ROOT


def pid_namespace():
    return os.readlink("/proc/self/ns/pid")


def verify_namespace(parent_namespace):
    interfaces = {
        line.split(":", 1)[0].strip()
        for line in Path("/proc/net/dev").read_text().splitlines()[2:]
    }
    if pid_namespace() == parent_namespace or interfaces != {"lo"}:
        raise RuntimeError(
            f"Expected isolated PID and network namespaces, got {interfaces}"
        )
    if os.getuid() == 0:
        raise RuntimeError("Run the acceptance suite as an unprivileged user")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))


def enable_loopback():
    with socket.socket() as sock:
        request = struct.pack("16sH22x", b"lo", 0)
        flags = struct.unpack_from("H", fcntl.ioctl(sock, 0x8913, request), 16)[0]
        fcntl.ioctl(sock, 0x8914, struct.pack("16sH22x", b"lo", flags | 1))


def namespace_stage():
    _, original_uid, original_gid, *args = sys.argv[1:]
    enable_loopback()
    command = [
        "unshare",
        f"--map-user={original_uid}",
        f"--map-group={original_gid}",
        sys.executable,
        "-m",
        "acceptance.run",
        "_inside",
        *args,
    ]
    os.execvp(command[0], command)


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            process.kill()
    process.wait()


def start(stack, path, *command):
    log = stack.enter_context(path.open("wb"))
    process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
    stack.callback(stop, process)
    return process


def await_service(process, ready, name):
    until = time.monotonic() + 15
    while process.poll() is None and time.monotonic() < until:
        if ready():
            return
        time.sleep(0.05)
    raise RuntimeError(f"{name} did not become ready; see service logs")


def redis_ready(port):
    from redis import Redis
    from redis.exceptions import ConnectionError

    with Redis(host="127.0.0.1", port=port, socket_timeout=0.25, protocol=2) as redis:
        try:
            return redis.ping()
        except ConnectionError:
            return False


def run_inside(parent_namespace, output, mode, tmp, argv):
    verify_namespace(parent_namespace)
    from acceptance.traceability import write_matrix

    with contextlib.ExitStack() as stack:
        pg_socket = tmp / "pg"
        pg_socket.mkdir()
        (tmp / "static").symlink_to(ROOT / "fine" / "static", target_is_directory=True)
        with (output / "initdb.log").open("wb") as log:
            subprocess.run(
                [
                    "initdb",
                    "-D",
                    str(tmp / "db"),
                    "-U",
                    "fine_admin",
                    "-A",
                    "trust",
                    "--no-locale",
                    "-E",
                    "UTF8",
                ],
                check=True,
                stdout=log,
                stderr=subprocess.STDOUT,
                timeout=30,
            )
        (tmp / "db" / "pg_hba.conf").write_text(
            "local all fine_admin trust\nlocal all all scram-sha-256\n"
        )
        pg = start(
            stack,
            output / "postgres.log",
            "postgres",
            "-D",
            str(tmp / "db"),
            "-k",
            str(pg_socket),
            "-c",
            "listen_addresses=",
            "-c",
            "fsync=off",
        )
        await_service(
            pg,
            lambda: (
                subprocess.call(
                    ["pg_isready", "-h", str(pg_socket), "-U", "fine_admin"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                == 0
            ),
            "PostgreSQL",
        )
        with socket.socket() as reserved:
            reserved.bind(("127.0.0.1", 0))
            redis_port = reserved.getsockname()[1]
        redis = start(
            stack,
            output / "redis.log",
            "redis-server",
            "--bind",
            "127.0.0.1",
            "--port",
            str(redis_port),
            "--save",
            "",
            "--appendonly",
            "no",
            "--dir",
            str(tmp),
        )
        await_service(redis, lambda: redis_ready(redis_port), "Redis")

        env = os.environ.copy()
        env["PLAYWRIGHT_BROWSERS_PATH"] = str(BROWSERS)
        env.update(
            FINE_AT_ROOT=str(tmp),
            FINE_AT_PG=str(pg_socket),
            FINE_AT_REDIS_PORT=str(redis_port),
            FINE_AT_OUTPUT=str(output),
            FINE_AT_PARENT_PID_NS=parent_namespace,
            FINE_AT_MODE=mode,
            PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
        )
        command = [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            "pytest_asyncio.plugin",
            "-p",
            "xdist.plugin",
        ]
        command += ["--basetemp", str(tmp / "pytest")]
        pytest = subprocess.Popen(command + argv, env=env)
        stack.callback(stop, pytest)
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, lambda number, _: pytest.send_signal(number))
        code = pytest.wait()
        if not (output / "matrix.json").exists():
            write_matrix(
                output,
                infrastructure=f"pytest exited with code {code} before writing its report",
            )
        return code


def prepare_dependencies(mode, output):
    modules = []
    if mode != "api":
        modules.append("browser_install")
    if mode != "e2e":
        modules.append("clock_install")
    for module in modules:
        path = output / f"{module}.log"
        try:
            with path.open("wb") as file:
                result = subprocess.run(
                    [sys.executable, "-m", f"acceptance.{module}"],
                    check=False,
                    stdout=file,
                    stderr=subprocess.STDOUT,
                    timeout=300,
                )
            if result.returncode:
                print(
                    f"{module} exited with code {result.returncode}; see {path}",
                    file=sys.stderr,
                )
        except (OSError, subprocess.TimeoutExpired) as exc:
            with path.open("a") as file:
                file.write(f"{exc}\n")
            print(f"{module} failed; see {path}", file=sys.stderr)


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "_bootstrap":
        namespace_stage()
    if len(sys.argv) > 1 and sys.argv[1] == "_inside":
        _, parent_namespace, output, mode, tmp, *argv = sys.argv[1:]
        return run_inside(parent_namespace, Path(output), mode, Path(tmp), argv)

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("all", "api", "e2e"))
    parser.add_argument("pytest_args", nargs=argparse.REMAINDER)
    options = parser.parse_args()
    output = (
        ROOT
        / "output"
        / "acceptance"
        / (time.strftime("%Y%m%d-%H%M%S") + "-" + uuid4().hex[:8])
    )
    output.mkdir(parents=True)
    print(f"Acceptance artifacts: {output}", flush=True)
    prepare_dependencies(options.mode, output)
    with tempfile.TemporaryDirectory(prefix="fine-at-", dir="/tmp") as tmp:
        command = [
            "unshare",
            "--user",
            "--map-root-user",
            "--net",
            "--pid",
            "--fork",
            "--kill-child",
            "--mount-proc",
            sys.executable,
            "-m",
            "acceptance.run",
            "_bootstrap",
            str(os.getuid()),
            str(os.getgid()),
            pid_namespace(),
            str(output),
            options.mode,
            tmp,
            *options.pytest_args,
        ]
        log = output / "runner.log"
        try:
            # Keep pytest interactive while preserving preflight errors.
            with log.open("w") as file:
                process = subprocess.Popen(command, stderr=subprocess.PIPE, text=True)
                interrupted = 0

                def terminate_namespace(number, _):
                    nonlocal interrupted
                    interrupted = number
                    # unshare --kill-child kills the namespace init when its
                    # supervisor dies. The outer runner can then clean its files.
                    process.kill()

                stack_signals = (signal.SIGINT, signal.SIGTERM)
                handlers = {
                    sig: signal.signal(sig, terminate_namespace)
                    for sig in stack_signals
                }
                try:
                    for line in process.stderr:
                        file.write(line)
                        sys.stderr.write(line)
                    code = process.wait()
                    if interrupted:
                        code = 128 + interrupted
                finally:
                    for sig, previous in handlers.items():
                        signal.signal(sig, previous)
        except OSError as exc:
            log.write_text(f"{exc}\n")
            code = 2
    if not (output / "matrix.json").exists():
        from acceptance.traceability import write_matrix

        detail = log.read_text().strip() or f"isolated runner exited with code {code}"
        write_matrix(output, infrastructure=detail)
    return code if code >= 0 else 128 - code


if __name__ == "__main__":
    raise SystemExit(main())
