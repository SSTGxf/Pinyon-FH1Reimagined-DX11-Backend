"""CHL8266MON: backend staleness + calibration model.

Facts encoded, not resolved here:
- Current/power scale is UNRESOLVED between x5 and x10. Default output is
  raw; a scaled value exists only when a caller explicitly picks a factor,
  and the pick is recorded as provenance. Neither factor is "settled".
- VRM temperature is NOT stuck; the vendor conversion is wrong, so the
  decode is UNCALIBRATED. Raw is preserved, decoded C is None until a
  calibration table is supplied. Repeated identical raw != stuck.
Offline/synthetic only; no PMBus/NVAPI/HWiNFO access.
"""
from __future__ import annotations
from dataclasses import dataclass
from enum import Enum

class ChlError(ValueError): pass

class Backend(Enum):
    HWINFO_BRIDGE = "hwinfo_bridge"        # bridge backend, available in model
    NVAPI_PROBE = "nvapi_probe"            # read-only probe; cannot reach internal bus on old driver
    FERROX_KERNEL = "ferrox_kernel"        # future direct route, not available

BACKEND_AVAILABLE = {Backend.HWINFO_BRIDGE: True, Backend.NVAPI_PROBE: True,
                     Backend.FERROX_KERNEL: False}

CHANNELS = ("vin", "vout", "iin", "iout", "pin", "pout", "vrm_temp_raw")  # exactly 7

@dataclass(frozen=True)
class Snapshot:
    backend: Backend
    timestamp: float            # seconds, caller's clock
    values: dict                # channel -> raw float, all 7 required
    def __post_init__(self):
        missing = [c for c in CHANNELS if c not in self.values]
        extra = [c for c in self.values if c not in CHANNELS]
        if missing or extra:
            raise ChlError(f"channels must be exactly {CHANNELS}; missing={missing} extra={extra}")
        if not BACKEND_AVAILABLE[self.backend]:
            raise ChlError(f"backend {self.backend.value} is not available")

@dataclass(frozen=True)
class Freshness:
    age_s: float; stale: bool; live: bool  # live == not stale; stale is never presented live

def freshness(snap: Snapshot, *, now: float, max_age_s: float = 2.0) -> Freshness:
    if max_age_s <= 0: raise ChlError("max_age_s must be positive")
    age = now - snap.timestamp
    if age < 0: raise ChlError("snapshot timestamp is in the future")
    stale = age > max_age_s
    return Freshness(age_s=age, stale=stale, live=not stale)

CANDIDATE_SCALES = (5.0, 10.0)  # unresolved; do not treat either as settled

@dataclass(frozen=True)
class ScaledReading:
    channel: str; raw: float; scale: float | None; scaled: float | None
    status: str  # "unresolved_raw" | "explicit_scale"
    candidates: dict  # {5.0: raw*5, 10.0: raw*10} for comparison only

def scale_reading(snap: Snapshot, channel: str, *, explicit_scale: float | None = None) -> ScaledReading:
    if channel not in ("iin", "iout", "pin", "pout"):
        raise ChlError(f"scale question applies to current/power, not {channel!r}")
    raw = float(snap.values[channel])
    cand = {f: raw * f for f in CANDIDATE_SCALES}
    if explicit_scale is None:
        return ScaledReading(channel, raw, None, None, "unresolved_raw", cand)
    if explicit_scale not in CANDIDATE_SCALES:
        raise ChlError(f"explicit_scale must be one of {CANDIDATE_SCALES} (the unresolved candidates)")
    return ScaledReading(channel, raw, explicit_scale, raw * explicit_scale,
                         "explicit_scale", cand)

@dataclass(frozen=True)
class VrmTemp:
    raw: float; decoded_c: float | None; status: str  # "uncalibrated" | "calibrated"
    stuck: bool = False  # never inferred from repeated raw; decode is the problem

def vrm_temperature(snap: Snapshot, *, calibration=None) -> VrmTemp:
    """calibration: sorted [(raw, celsius), ...] with >=2 points, else uncalibrated.
    Interpolation is clamped to the table; no extrapolation is invented."""
    raw = float(snap.values["vrm_temp_raw"])
    if not calibration:
        return VrmTemp(raw, None, "uncalibrated")
    pts = sorted(calibration)
    if len(pts) < 2: raise ChlError("calibration needs at least 2 points")
    if any(pts[i][0] >= pts[i+1][0] for i in range(len(pts)-1)):
        raise ChlError("calibration raw points must be strictly increasing")
    if raw <= pts[0][0]: return VrmTemp(raw, float(pts[0][1]), "calibrated")
    if raw >= pts[-1][0]: return VrmTemp(raw, float(pts[-1][1]), "calibrated")
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x0 <= raw <= x1:
            return VrmTemp(raw, y0 + (y1 - y0) * (raw - x0) / (x1 - x0), "calibrated")
    raise AssertionError("unreachable")

def csv_row(snap: Snapshot, *, now: float, max_age_s: float = 2.0) -> dict:
    """Raw and scaled side by side; scaled columns stay empty while unresolved."""
    f = freshness(snap, now=now, max_age_s=max_age_s)
    row = {"backend": snap.backend.value, "timestamp": snap.timestamp,
           "age_s": f.age_s, "stale": f.stale}
    for c in CHANNELS: row[f"{c}_raw"] = snap.values[c]
    for c in ("iin", "iout", "pin", "pout"):
        r = scale_reading(snap, c)
        row[f"{c}_scaled"] = r.scaled; row[f"{c}_scale_status"] = r.status
    t = vrm_temperature(snap)
    row["vrm_temp_c"] = t.decoded_c; row["vrm_temp_status"] = t.status
    return row
