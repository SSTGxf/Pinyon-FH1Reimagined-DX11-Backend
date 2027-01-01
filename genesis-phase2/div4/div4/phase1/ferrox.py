"""Ferrox: init state machine + bounded MMIO trace parser.

Offline/synthetic only. Parses recorded/synthetic traces; never touches
hardware, never installs a driver, never changes clocks/voltage/VBIOS.
READY means "ready for read-only observation in this model", nothing more.
No DX12/Vulkan capability is claimed or implied.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum

class FerroxError(ValueError): pass

class State(Enum):
    IDLE = "idle"; PROBING = "probing"; IDENTIFIED = "identified"
    MMIO_VALIDATED = "mmio_validated"; READY_READONLY = "ready_readonly"
    FAULTED = "faulted"; STOPPED = "stopped"

# event -> {from_state: to_state}
_TRANSITIONS = {
    "begin_probe": {State.IDLE: State.PROBING},
    "identify":    {State.PROBING: State.IDENTIFIED},
    "validate_mmio": {State.IDENTIFIED: State.MMIO_VALIDATED},
    "ready":       {State.MMIO_VALIDATED: State.READY_READONLY},
    "fault":       {s: State.FAULTED for s in State if s not in (State.FAULTED, State.STOPPED)},
    "stop":        {s: State.STOPPED for s in State if s is not State.STOPPED},
    "reset":       {State.FAULTED: State.IDLE, State.STOPPED: State.IDLE},
}

@dataclass(frozen=True)
class MmioAccess:
    offset: int; width: int; op: str; value: int = 0  # op: "read"|"write"

@dataclass(frozen=True)
class MmioRange:
    start: int; end: int; writable: bool = False  # [start, end)
    def __post_init__(self):
        if not (0 <= self.start < self.end):
            raise FerroxError(f"bad range {self.start:#x}..{self.end:#x}")
    def contains(self, off: int, width: int) -> bool:
        return self.start <= off and off + width <= self.end

@dataclass
class ParseSummary:
    reads: int = 0; writes: int = 0; max_end: int = 0
    offsets: list = field(default_factory=list)

def parse_mmio_trace(accesses, *, bar_size: int, ranges, max_records: int = 4096,
                     allow_writes: bool = False) -> ParseSummary:
    """Validate a bounded trace against BAR size and an allow-list of ranges.
    Raises FerroxError with the offending index on the first violation."""
    if bar_size <= 0 or bar_size & (bar_size - 1):
        raise FerroxError("bar_size must be a positive power of two")
    if max_records <= 0:
        raise FerroxError("max_records must be positive")
    accesses = list(accesses)
    if len(accesses) > max_records:
        raise FerroxError(f"trace too long: {len(accesses)} > {max_records}")
    if not ranges:
        raise FerroxError("at least one allow-listed range is required")
    s = ParseSummary()
    for i, a in enumerate(accesses):
        def fail(msg): raise FerroxError(f"access[{i}]: {msg}")
        if a.width not in (1, 2, 4, 8): fail(f"width {a.width} not in 1/2/4/8")
        if a.op not in ("read", "write"): fail(f"unknown op {a.op!r}")
        if a.offset < 0: fail("negative offset")
        if a.offset % a.width: fail(f"offset {a.offset:#x} misaligned for width {a.width}")
        if a.offset + a.width > bar_size: fail(f"offset {a.offset:#x}+{a.width} exceeds BAR {bar_size:#x}")
        if not (0 <= a.value < (1 << (8 * a.width))): fail("value does not fit width")
        hit = [r for r in ranges if r.contains(a.offset, a.width)]
        if not hit: fail(f"offset {a.offset:#x} outside allow-listed ranges")
        if a.op == "write":
            if not allow_writes: fail("write in read-only trace")
            if not any(r.writable for r in hit): fail(f"write to read-only range at {a.offset:#x}")
            s.writes += 1
        else:
            s.reads += 1
        s.max_end = max(s.max_end, a.offset + a.width)
        s.offsets.append(a.offset)
    return s

class InitMachine:
    """Guarded init: READY_READONLY requires identify + a clean read-only
    MMIO validation. Any fault/stop is terminal until explicit reset."""
    def __init__(self, *, expected_vendor: int, expected_device: int):
        self.expected_vendor = expected_vendor
        self.expected_device = expected_device
        self.state = State.IDLE
        self.history: list[tuple[str, State, State]] = []
        self.identity: tuple[int, int] | None = None
        self.mmio: ParseSummary | None = None

    def _go(self, event: str) -> State:
        table = _TRANSITIONS.get(event)
        if table is None or self.state not in table:
            raise FerroxError(f"illegal transition {event!r} from {self.state.value}")
        old, self.state = self.state, table[self.state]
        self.history.append((event, old, self.state))
        return self.state

    def begin_probe(self): return self._go("begin_probe")
    def identify(self, vendor: int, device: int):
        if (vendor, device) != (self.expected_vendor, self.expected_device):
            self._go("fault")
            raise FerroxError(f"identity mismatch {vendor:#06x}:{device:#06x}, "
                              f"expected {self.expected_vendor:#06x}:{self.expected_device:#06x}")
        self.identity = (vendor, device)
        return self._go("identify")
    def validate_mmio(self, accesses, *, bar_size, ranges, max_records=4096):
        if self.state is not State.IDENTIFIED:
            raise FerroxError(f"validate_mmio requires identified, not {self.state.value}")
        try:
            self.mmio = parse_mmio_trace(accesses, bar_size=bar_size, ranges=ranges,
                                         max_records=max_records, allow_writes=False)
        except FerroxError:
            self._go("fault"); raise
        return self._go("validate_mmio")
    def ready(self):
        if self.mmio is None or self.mmio.writes:
            raise FerroxError("ready requires a clean read-only MMIO validation")
        return self._go("ready")
    def fault(self): return self._go("fault")
    def stop(self): return self._go("stop")
    def reset(self):
        st = self._go("reset"); self.identity = None; self.mmio = None; return st
