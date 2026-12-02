"""Extra disk-scheduling features: seek-time models, fairness metrics, online (timed-arrival) simulation.

* Seek models: ``linear`` (ms per cylinder) and ``realistic`` (settle + b*sqrt(distance)),
  closer to how real drives accelerate/brake.
* Fairness: per-request waiting time when all requests are queued at t=0, with mean, max,
  standard deviation and Jain's fairness index (1.0 = perfectly even waits).
* Online simulation: requests arrive over time; the head moves one cylinder per tick and the
  policy chooses where to go next with only the requests that have arrived so far.
"""
import json
import math
import random
from dataclasses import dataclass, field
from typing import List

from modules.disk import DISK_ALGORITHMS, normalise_algo, schedule_disk
from modules.logger import get_logger
from modules.validation import ValidationError, validate_disk

log = get_logger("disk_extra")

SEEK_MODELS = ("linear", "realistic")


# ------------------------------------------------------------------ seek models
def seek_time(distance, model="linear", ms_per_cyl=1.0, settle_ms=1.0, coeff=0.2):
    """Time in ms to move the head ``distance`` cylinders."""
    if distance <= 0:
        return 0.0
    if model == "linear":
        return distance * ms_per_cyl
    if model == "realistic":
        return settle_ms + coeff * math.sqrt(distance)
    raise ValidationError("Unknown seek model %r (choose linear or realistic)." % model)


def path_time(path, model="linear", **kw):
    return sum(seek_time(abs(b - a), model, **kw) for a, b in zip(path, path[1:]))


# ------------------------------------------------------------------ fairness
@dataclass
class Fairness:
    algo: str
    waits: List[float]
    total_ms: float
    mean: float = 0.0
    worst: float = 0.0
    stdev: float = 0.0
    jain: float = 1.0
    order: List[int] = field(default_factory=list)


def fairness(algo, requests, head, size, direction="up", model="linear", **kw):
    """Waiting time of every request (queued at t=0) under ``algo`` and summary statistics."""
    res = schedule_disk(algo, requests, head, size, direction, quiet=True)
    clock, waits, pending = 0.0, [], list(res.service_order)
    at = {}
    for a, b in zip(res.path, res.path[1:]):
        clock += seek_time(abs(b - a), model, **kw)
        at[b] = clock
    for r in pending:
        waits.append(at.get(r, 0.0))
    n = len(waits)
    mean = sum(waits) / n if n else 0.0
    var = sum((w - mean) ** 2 for w in waits) / n if n else 0.0
    sq = sum(w * w for w in waits)
    jain = (sum(waits) ** 2) / (n * sq) if n and sq else 1.0
    return Fairness(res.algo, waits, clock, mean, max(waits) if waits else 0.0, math.sqrt(var), jain, pending)


def compare_fairness(requests, head, size, direction="up", model="linear", **kw):
    return [fairness(a, requests, head, size, direction, model, **kw) for a in DISK_ALGORITHMS]


# ------------------------------------------------------------------ online simulation
@dataclass
class OnlineResult:
    algo: str
    served: list            # (cylinder, arrival, served_at)
    movement: int
    end_time: int

    @property
    def waits(self):
        return [s - a for _, a, s in self.served]

    @property
    def mean_wait(self):
        w = self.waits
        return sum(w) / len(w) if w else 0.0

    @property
    def max_wait(self):
        return max(self.waits) if self.waits else 0

    @property
    def throughput(self):
        """Requests completed per 100 ticks."""
        return 100.0 * len(self.served) / self.end_time if self.end_time else 0.0


def parse_timed(queue, arrivals, size):
    """Pair cylinders with arrival ticks.  Missing arrivals default to 0."""
    reqs = validate_disk(queue, 0, size, "up")[0]
    try:
        arr = [int(x) for x in str(arrivals).replace(",", " ").split()] if arrivals not in (None, "") else []
    except ValueError:
        raise ValidationError("Arrival times must be whole numbers.")
    if any(a < 0 for a in arr):
        raise ValidationError("Arrival times cannot be negative.")
    if len(arr) > len(reqs):
        raise ValidationError("More arrival times (%d) than requests (%d)." % (len(arr), len(reqs)))
    arr += [0] * (len(reqs) - len(arr))
    return list(zip(reqs, arr))


def random_arrivals(n, size, span=200, seed=None):
    rng = random.Random(seed)
    return sorted(((rng.randrange(size), rng.randrange(span)) for _ in range(n)), key=lambda x: x[1])


def online_simulate(algo, timed, head, size, direction="up"):
    """Tick-based simulation: 1 cylinder per tick; C-SCAN/C-LOOK return jumps cost their distance."""
    key = normalise_algo(algo)
    future = sorted(timed, key=lambda x: x[1])      # stable: ties keep input order
    pending, served = [], []         # pending: (cyl, arrival)
    t, h, move = 0, head, 0
    d = 1 if direction == "up" else -1
    if key in ("C-SCAN", "C-LOOK"):
        d = 1
    guard = (len(timed) + 2) * (size + 2) * 4 + (max((a for _, a in timed), default=0) + 1)
    while (future or pending) and guard > 0:
        guard -= 1
        while future and future[0][1] <= t:
            pending.append(future.pop(0))
        here = [p for p in pending if p[0] == h]
        if key == "FCFS" and here:      # strict FCFS: never serve out of arrival order
            here = [pending[0]] if pending[0][0] == h else []
        for p in here:
            pending.remove(p)
            served.append((p[0], p[1], t))
        if not pending:
            if future:
                t = max(t, future[0][1])
                continue
            break
        ahead = [p for p in pending if (p[0] - h) * d > 0]
        if key == "FCFS":
            h2 = min(pending, key=lambda p: p[1])[0]
            step = 1 if h2 > h else -1
        elif key == "SSTF":
            h2 = min(pending, key=lambda p: abs(p[0] - h))[0]
            step = 1 if h2 > h else -1
        elif key in ("SCAN", "LOOK"):
            edge = size - 1 if d == 1 else 0
            if not ahead and (key == "LOOK" or h == edge):
                d = -d
            step = d
        else:                         # C-SCAN / C-LOOK: sweep upward only
            if not ahead:
                dest = 0 if key == "C-SCAN" else min(p[0] for p in pending)
                if key == "C-SCAN" and h != size - 1:
                    step = 1
                else:
                    cost = abs(h - dest)
                    move += cost
                    t += cost
                    h = dest
                    continue
            else:
                step = 1
        h += step
        move += 1
        t += 1
    if guard <= 0:
        raise RuntimeError("online simulation did not terminate")
    log.info("online %s requests=%d movement=%d end=%d", key, len(timed), move, t)
    return OnlineResult(key, served, move, t)


def compare_online(timed, head, size, direction="up"):
    return [online_simulate(a, timed, head, size, direction) for a in DISK_ALGORITHMS]


# ------------------------------------------------------------------ export
def export_json(path, requests, head, size, direction="up", model="linear", **kw):
    """Write every algorithm's path, totals and fairness stats to a JSON file."""
    results = []
    for f in compare_fairness(requests, head, size, direction, model, **kw):
        r = schedule_disk(f.algo, requests, head, size, direction, quiet=True)
        results.append({"algo": r.algo, "path": r.path, "service_order": r.service_order,
                        "total_movement": r.total, "avg_seek": round(r.avg_seek, 2),
                        "total_ms": round(f.total_ms, 2), "mean_wait_ms": round(f.mean, 2),
                        "max_wait_ms": round(f.worst, 2), "jain_fairness": round(f.jain, 4)})
    doc = {"head": head, "disk_size": size, "direction": direction, "seek_model": model,
           "requests": list(requests), "results": results}
    with open(path, "w") as fh:
        json.dump(doc, fh, indent=2)
    return path
