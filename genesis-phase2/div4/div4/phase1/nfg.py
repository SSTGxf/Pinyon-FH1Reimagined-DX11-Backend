"""NFG (Neural Frame Generation): bounded queue + device selection.
Hard rule: NO silent CPU fallback. If the preferred device is unavailable,
selection fails unless the caller explicitly allows fallback, and then the
result is flagged fallback_used with the reason. Offline model only."""
from __future__ import annotations
from collections import deque
from dataclasses import dataclass

class NfgError(ValueError): pass

@dataclass(frozen=True)
class Device:
    name: str; kind: str            # "npu" | "gpu" | "cpu"
    available: bool; est_latency_ms: float
    def __post_init__(self):
        if self.kind not in ("npu", "gpu", "cpu"): raise NfgError(f"bad kind {self.kind!r}")
        if self.est_latency_ms <= 0: raise NfgError("est_latency_ms must be positive")

@dataclass(frozen=True)
class Selection:
    device: Device; fallback_used: bool; reason: str

def select_device(devices, *, prefer: str = "npu", budget_ms: float = 15.0,
                  allow_cpu_fallback: bool = False,
                  allow_gpu_fallback: bool = False) -> Selection:
    if budget_ms <= 0: raise NfgError("budget_ms must be positive")
    usable = [d for d in devices if d.available and d.est_latency_ms <= budget_ms]
    preferred = [d for d in usable if d.kind == prefer]
    if preferred:
        best = min(preferred, key=lambda d: d.est_latency_ms)
        return Selection(best, False, f"preferred {prefer} within {budget_ms}ms budget")
    # Preferred path failed: only explicitly-allowed fallbacks may proceed.
    order = []
    if prefer != "gpu" and allow_gpu_fallback: order.append("gpu")
    if prefer != "cpu" and allow_cpu_fallback: order.append("cpu")
    for kind in order:
        cands = [d for d in usable if d.kind == kind]
        if cands:
            best = min(cands, key=lambda d: d.est_latency_ms)
            return Selection(best, True,
                f"preferred {prefer} unavailable/over-budget; explicit {kind} fallback")
    raise NfgError(f"no usable {prefer} within {budget_ms}ms and no explicit "
                   f"fallback allowed (no silent CPU fallback)")

@dataclass(frozen=True)
class Job:
    seq: int; enqueued_at: float; width: int; height: int
    def __post_init__(self):
        if self.width <= 0 or self.height <= 0: raise NfgError("bad dimensions")

class BoundedQueue:
    """Capacity-bounded; jobs older than max_age_ms at pop time are stale,
    evicted and counted, never processed late as if fresh."""
    def __init__(self, capacity: int, max_age_ms: float = 15.0):
        if capacity <= 0: raise NfgError("capacity must be positive")
        if max_age_ms <= 0: raise NfgError("max_age_ms must be positive")
        self.capacity, self.max_age_ms = capacity, max_age_ms
        self._q: deque = deque(); self._last_seq = -1
        self.enqueued = self.dropped_full = self.evicted_stale = self.dequeued = 0
    def __len__(self): return len(self._q)
    def push(self, job: Job) -> bool:
        if job.seq <= self._last_seq: raise NfgError("seq must increase")
        self._last_seq = job.seq
        if len(self._q) >= self.capacity:
            self.dropped_full += 1; return False
        self._q.append(job); self.enqueued += 1; return True
    def pop(self, *, now: float) -> Job | None:
        while self._q:
            job = self._q[0]
            if (now - job.enqueued_at) * 1000 > self.max_age_ms:
                self._q.popleft(); self.evicted_stale += 1; continue
            self.dequeued += 1; return self._q.popleft()
        return None
    def stats(self): return {"capacity": self.capacity, "depth": len(self._q),
        "enqueued": self.enqueued, "dequeued": self.dequeued,
        "dropped_full": self.dropped_full, "evicted_stale": self.evicted_stale}
