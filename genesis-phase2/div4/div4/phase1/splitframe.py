"""SplitFrame: NV12 bounded queue + FPS accounting + PresentMon schema.
Offline model only; no capture, no GPU work, no launch."""
from __future__ import annotations
import math, statistics
from collections import deque
from dataclasses import dataclass

class SplitFrameError(ValueError): pass

@dataclass(frozen=True)
class Nv12Frame:
    seq: int; timestamp: float; width: int; height: int
    y_stride: int | None = None; uv_stride: int | None = None
    def __post_init__(self):
        if self.width <= 0 or self.height <= 0 or self.width % 2 or self.height % 2:
            raise SplitFrameError("NV12 width/height must be positive and even")
        ys = self.width if self.y_stride is None else self.y_stride
        uvs = self.width if self.uv_stride is None else self.uv_stride
        if ys < self.width or uvs < self.width:
            raise SplitFrameError("strides must be >= width")
        object.__setattr__(self, "y_stride", ys); object.__setattr__(self, "uv_stride", uvs)
    @property
    def y_bytes(self): return self.y_stride * self.height
    @property
    def uv_bytes(self): return self.uv_stride * (self.height // 2)
    @property
    def total_bytes(self): return self.y_bytes + self.uv_bytes

class Nv12Queue:
    """Bounded FIFO. Overflow policy is explicit: drop_oldest|drop_newest|reject.
    Sequence and timestamps must be monotonic; violations are errors, not drops."""
    def __init__(self, capacity: int, policy: str = "drop_oldest"):
        if capacity <= 0: raise SplitFrameError("capacity must be positive")
        if policy not in ("drop_oldest", "drop_newest", "reject"):
            raise SplitFrameError(f"unknown policy {policy!r}")
        self.capacity, self.policy = capacity, policy
        self._q: deque = deque(); self._last_seq = -1; self._last_ts = -math.inf
        self.enqueued = self.dropped_oldest = self.dropped_newest = self.dequeued = 0
    def __len__(self): return len(self._q)
    def push(self, frame: Nv12Frame) -> bool:
        if frame.seq <= self._last_seq: raise SplitFrameError("seq must increase")
        if frame.timestamp < self._last_ts: raise SplitFrameError("timestamp must not go backwards")
        self._last_seq, self._last_ts = frame.seq, frame.timestamp
        if len(self._q) >= self.capacity:
            if self.policy == "reject": raise SplitFrameError("queue full (reject policy)")
            if self.policy == "drop_newest":
                self.dropped_newest += 1; return False
            self._q.popleft(); self.dropped_oldest += 1
        self._q.append(frame); self.enqueued += 1; return True
    def pop(self) -> Nv12Frame | None:
        if not self._q: return None
        self.dequeued += 1; return self._q.popleft()
    @property
    def queued_bytes(self): return sum(f.total_bytes for f in self._q)
    def stats(self): return {"capacity": self.capacity, "depth": len(self._q),
        "enqueued": self.enqueued, "dequeued": self.dequeued,
        "dropped_oldest": self.dropped_oldest, "dropped_newest": self.dropped_newest,
        "queued_bytes": self.queued_bytes}

@dataclass(frozen=True)
class FpsReport:
    frames: int; duration_s: float; mean_fps: float
    mean_frametime_ms: float; p99_frametime_ms: float; one_percent_low_fps: float

def fps_accounting(timestamps) -> FpsReport:
    ts = list(timestamps)
    if len(ts) < 2: raise SplitFrameError("need at least 2 timestamps")
    if any(b <= a for a, b in zip(ts, ts[1:])):
        raise SplitFrameError("timestamps must strictly increase")
    dts = [b - a for a, b in zip(ts, ts[1:])]
    duration = ts[-1] - ts[0]
    srt = sorted(dts)
    p99 = srt[min(len(srt) - 1, math.ceil(0.99 * len(srt)) - 1)]
    return FpsReport(frames=len(ts), duration_s=duration,
        mean_fps=(len(ts) - 1) / duration,
        mean_frametime_ms=statistics.fmean(dts) * 1000,
        p99_frametime_ms=p99 * 1000,
        one_percent_low_fps=1.0 / p99)

# PresentMon-style schema (subset this project consumes; extra columns allowed)
PRESENTMON_REQUIRED = {
    "Application": str, "ProcessID": int, "SwapChainAddress": str,
    "PresentRuntime": str, "SyncInterval": int, "PresentFlags": int,
    "TimeInSeconds": float, "MsBetweenPresents": float,
    "MsInPresentAPI": float, "MsUntilRenderComplete": float,
    "MsUntilDisplayed": float, "DisplayedTime": float,
}

def validate_presentmon_rows(rows, *, max_rows: int = 100_000) -> list[dict]:
    rows = list(rows)
    if len(rows) > max_rows: raise SplitFrameError(f"too many rows: {len(rows)} > {max_rows}")
    out, last_t = [], -math.inf
    for i, row in enumerate(rows):
        missing = [c for c in PRESENTMON_REQUIRED if c not in row]
        if missing: raise SplitFrameError(f"row {i}: missing columns {missing}")
        parsed = {}
        for col, typ in PRESENTMON_REQUIRED.items():
            try: parsed[col] = typ(row[col])
            except (TypeError, ValueError):
                raise SplitFrameError(f"row {i}: {col}={row[col]!r} is not {typ.__name__}")
        if parsed["MsBetweenPresents"] < 0 or parsed["MsUntilDisplayed"] < 0:
            raise SplitFrameError(f"row {i}: negative frame timing")
        if parsed["TimeInSeconds"] < last_t:
            raise SplitFrameError(f"row {i}: TimeInSeconds went backwards")
        last_t = parsed["TimeInSeconds"]; out.append(parsed)
    return out
