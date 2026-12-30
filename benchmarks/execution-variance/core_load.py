"""Select an SMT pair between complete rounds using Linux CPU time only."""

import os
from pathlib import Path
import resource
import time

TOPOLOGY = Path("/sys/devices/system/cpu")


def validate_pairs(pairs, allowed):
    """Accept only disjoint, available two-thread cores on one package."""
    used = set()
    packages = set()
    for cpu, sibling in pairs:
        pair = {cpu, sibling}
        if len(pair) != 2 or pair & used or not pair <= allowed:
            raise ValueError("expected distinct available cores")
        for index in pair:
            path = TOPOLOGY / f"cpu{index}/topology"
            mask = (path / "thread_siblings").read_text().strip().replace(",", "")
            if int(mask, 16) != (1 << cpu) | (1 << sibling):
                raise ValueError("unexpected SMT topology")
            packages.add((path / "physical_package_id").read_text().strip())
        used.update(pair)
    if len(packages) != 1:
        raise ValueError("expected a single CPU package")


def decide(loads, current, previous, *, direct=False):
    """Move only after two successive rounds with a materially quieter alternative."""
    if direct:
        # A busy sibling alone need not displace the benchmark. Both threads
        # still contribute to the cost of a prospective destination.
        active = loads[2 * current]
        totals = [a + b for a, b in zip(loads[::2], loads[1::2], strict=True)]
    else:
        active = loads[current]
        totals = loads
    best = min(range(len(totals)), key=totals.__getitem__)
    pressure = active >= 0.20 and active - totals[best] >= 0.15
    if previous and pressure:
        return best, False
    return current, pressure


def pair_loads(start, end, own_ticks, current, *, direct=False):
    """Subtract the single-threaded controller and its waited children from its CPU."""
    loads = []
    for i, ((busy, total), (new_busy, new_total)) in enumerate(
        zip(start, end, strict=True)
    ):
        duration = new_total - total
        if duration < 1 or new_busy < busy:
            return None
        other = new_busy - busy - (own_ticks if i == 2 * current else 0)
        if direct or i % 2 == 0:
            loads.append(0.0)
        loads[-1] += min(1.0, max(0.0, other / duration))
    return loads


def cpu_seconds():
    own = resource.getrusage(resource.RUSAGE_SELF)
    children = resource.getrusage(resource.RUSAGE_CHILDREN)
    return own.ru_utime + own.ru_stime + children.ru_utime + children.ru_stime


class RoundPlacement:
    """One synchronous controller. Each native process inherits a single CPU."""

    def __init__(self, pairs, *, direct=False):
        self.direct = direct
        self.pairs = pairs
        self.cpus = [cpu for pair in pairs for cpu in pair]
        self.hz = os.sysconf("SC_CLK_TCK")
        self.history = []
        self.current = 0
        self.previous = False
        self.start = None

    def __call__(self):
        if self.direct and self.start is None:
            # The caller charges both waits to the first round. The third
            # observation selects the CPU used for its first native process.
            for _ in range(2):
                self._observe()
                time.sleep(0.060)
        self._observe()

    def _observe(self):
        from placement_study import cpu_ticks

        if self.start is None:
            os.sched_setaffinity(0, {self.pairs[0][0]})
        now = cpu_ticks(self.cpus)
        own = cpu_seconds()
        loads = None
        if self.start is not None:
            loads = pair_loads(
                self.start,
                now,
                (own - self.own) * self.hz,
                self.current,
                direct=self.direct,
            )
            target, self.previous = (
                decide(loads, self.current, self.previous, direct=self.direct)
                if loads
                else (self.current, False)
            )
            if target != self.current:
                os.sched_setaffinity(0, {self.pairs[target][0]})
                self.current = target
        if os.sched_getaffinity(0) != {self.pairs[self.current][0]}:
            raise RuntimeError("unexpected CPU affinity")
        self.start, self.own = now, own
        self.history.append((self.current, loads))
