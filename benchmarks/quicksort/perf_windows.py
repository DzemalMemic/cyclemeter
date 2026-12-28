"""Attach a fresh perf stat counter group to each window of one workload process."""

import math
import os
import select
import signal
import subprocess

EVENTS = ("cycles", "instructions")
WINDOWS = 10


# Require one perf stat row each for cycles and instructions. Missing, unexpected or duplicate rows
# raise ValueError. If both rows exist but either count is invalid or coverage differs from 100%,
# return (0, 0) to mark an unusable window.
def parse_counts(output):
    counts = {}
    for line in output.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        fields = line.split(";")
        name = fields[2].split(":")[0] if len(fields) >= 5 else ""
        if name not in EVENTS or name in counts:
            raise ValueError(f"invalid perf stat row: {line[:180]}")
        try:
            count = int(fields[0])
            coverage = float(fields[4])
        except ValueError:
            counts[name] = None
            continue
        counts[name] = (
            count
            if count > 0 and math.isfinite(coverage) and coverage == 100.0
            else None
        )
    if set(counts) != set(EVENTS):
        raise ValueError(f"perf stat missing events: {output[-500:]!r}")
    return tuple(counts[event] for event in EVENTS) if all(counts.values()) else (0, 0)


# Waits briefly on a pipe for an expected acknowledgement token, raising if the read times out or
# returns the wrong bytes so the controller stays synchronized with its child.
def message(fd, expected):
    if not select.select([fd], [], [], 1.8)[0]:
        raise ValueError(f"timed out waiting for {expected!r}")
    response = os.read(fd, 64)
    if response.strip(b"\x00\n\r") != expected:
        raise ValueError(f"expected {expected!r}, received {response!r}")


# Terminate a lingering subprocess and drain its pipes so cleanup can collect its status and
# remaining output after an error.
def stop(proc):
    if proc.poll() is None:
        proc.kill()
    proc.communicate()


# Rewind the shared stats memfd and read it through a duplicate. Closing the stream leaves the
# original descriptor open. The two handles share a file offset.
def read_statistics(fd):
    os.lseek(fd, 0, os.SEEK_SET)
    with os.fdopen(os.dup(fd), encoding="utf-8") as stream:
        return stream.read()


# Drives one perf stat invocation across a workload window by enabling counters around the
# workload's request and acknowledge handshake and returning the parsed counts.
def measure_window(
    pid, workload_requests, workload_acknowledges, perf_command, perf_ack, stats
):
    command_read, command_write = perf_command
    ack_read, ack_write = perf_ack
    os.ftruncate(stats, 0)
    os.lseek(stats, 0, os.SEEK_SET)
    args = [
        "perf",
        "stat",
        "--no-big-num",
        "--no-scale",
        "--no-inherit",
        "--tid",
        str(pid),
        "-D",
        "-1",
        "-x",
        ";",
        "-e",
        "{cycles:u,instructions:u}",
        "--log-fd",
        str(stats),
        "--control",
        f"fd:{command_read},{ack_write}",
    ]
    proc = subprocess.Popen(
        args,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        pass_fds=(command_read, ack_write, stats),
        text=True,
    )
    try:
        os.write(command_write, b"enable\n")
        message(ack_read, b"ack")
        os.write(workload_acknowledges, b"ack\n")
        message(workload_requests, b"disable")
        os.write(command_write, b"disable\n")
        message(ack_read, b"ack")
        proc.send_signal(signal.SIGINT)
        _, stderr = proc.communicate(timeout=1.5)
        output = read_statistics(stats)
        if proc.returncode not in (0, -signal.SIGINT):
            raise ValueError(
                f"perf stat returned {proc.returncode}: {(stderr + output)[-700:]}"
            )
        counts = parse_counts(output)
        os.write(workload_acknowledges, b"ack\n")
        return counts
    except (subprocess.SubprocessError, ValueError) as error:
        details = read_statistics(stats)
        raise ValueError(f"{error}; perf report {details[-700:]!r}") from error
    finally:
        stop(proc)


# Create the control pipes and stats memfd before launching the workload. Collect ten windows,
# return workload output and counter pairs, then clean up the child and descriptors in the finally
# blocks.
def run_perf_on_controller(args):
    request_read, request_write = os.pipe()
    response_read, response_write = os.pipe()
    perf_command = os.pipe()
    perf_ack = os.pipe()
    stats = os.memfd_create("cyclemeter-perf-stat", os.MFD_CLOEXEC)
    descriptors = (
        request_read,
        request_write,
        response_read,
        response_write,
        *perf_command,
        *perf_ack,
        stats,
    )
    env = dict(
        os.environ,
        CYCLEMETER_PERF_COMMAND=str(request_write),
        CYCLEMETER_PERF_ACK=str(response_read),
    )
    try:
        target = subprocess.Popen(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            pass_fds=(request_write, response_read),
            text=True,
            env=env,
        )
        try:
            counts = []
            for _ in range(WINDOWS):
                message(request_read, b"enable")
                counts.append(
                    measure_window(
                        target.pid,
                        request_read,
                        response_write,
                        perf_command,
                        perf_ack,
                        stats,
                    )
                )
            stdout, stderr = target.communicate(timeout=1.5)
            if target.returncode:
                raise ValueError(
                    f"workload returned {target.returncode}: {stderr[-500:]}"
                )
            return stdout, counts
        finally:
            stop(target)
    finally:
        for fd in descriptors:
            os.close(fd)


# Pins the controller to its dedicated CPU and launches the workload under taskset on the single
# worker CPU, restoring the original affinity on exit.
def run_perf(args):
    worker_cpus = os.sched_getaffinity(0)
    if len(worker_cpus) != 1:
        raise ValueError("perf stat workload needs a single CPU")
    worker = next(iter(worker_cpus))
    try:
        os.sched_setaffinity(0, {int(os.environ["CYCLEMETER_PERF_CONTROLLER_CPU"])})
        return run_perf_on_controller(["taskset", "-c", str(worker), *args])
    finally:
        os.sched_setaffinity(0, worker_cpus)
