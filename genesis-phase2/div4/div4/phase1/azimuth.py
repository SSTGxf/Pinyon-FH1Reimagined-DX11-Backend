"""Azimuth: profile fallback chain + hitch classifier. Offline model.
Fallback is a recommendation requiring confirmation, never auto-applied."""
from __future__ import annotations
import statistics
from dataclasses import dataclass

class AzimuthError(ValueError): pass

@dataclass(frozen=True)
class Profile:
    name: str; settings: dict; requires: frozenset = frozenset()

def resolve_profile(chain, device_features) -> tuple[Profile, int]:
    """First profile in the explicit chain whose requirements the device meets.
    Returns (profile, index); index>0 means a fallback was taken, visibly."""
    if not chain: raise AzimuthError("empty profile chain")
    for i, p in enumerate(chain):
        if p.requires <= set(device_features):
            return p, i
    raise AzimuthError("no profile in chain is satisfiable by this device")

@dataclass(frozen=True)
class HitchReport:
    frames: int; median_ms: float; hitches: int; severe: int
    hitch_rate: float; classification: str  # smooth|hitchy|severe|insufficient_data

def classify_hitches(frametimes_ms, *, hitch_factor: float = 2.0,
                     severe_factor: float = 4.0, min_frames: int = 30) -> HitchReport:
    """A hitch is a frame > hitch_factor x median; severe > severe_factor x median.
    Median-relative, so a uniformly slow profile is not misread as hitchy."""
    ft = [float(x) for x in frametimes_ms]
    if any(x <= 0 for x in ft): raise AzimuthError("frametimes must be positive")
    if not (1 < hitch_factor < severe_factor): raise AzimuthError("need 1 < hitch < severe factor")
    if len(ft) < min_frames:
        med = statistics.median(ft) if ft else 0.0
        return HitchReport(len(ft), med, 0, 0, 0.0, "insufficient_data")
    med = statistics.median(ft)
    severe = sum(1 for x in ft if x > severe_factor * med)
    hitches = sum(1 for x in ft if hitch_factor * med < x <= severe_factor * med)
    rate = (hitches + severe) / len(ft)
    cls = "severe" if severe / len(ft) > 0.01 else ("hitchy" if rate > 0.02 else "smooth")
    return HitchReport(len(ft), med, hitches, severe, rate, cls)

@dataclass(frozen=True)
class FallbackDecision:
    recommend_fallback: bool; from_profile: str; to_profile: str | None
    reason: str; requires_confirmation: bool = True

def fallback_decision(chain, current_index: int, report: HitchReport) -> FallbackDecision:
    if not (0 <= current_index < len(chain)): raise AzimuthError("current_index out of range")
    cur = chain[current_index].name
    if report.classification == "insufficient_data":
        return FallbackDecision(False, cur, None, "insufficient data; do not fall back on noise")
    if report.classification == "smooth":
        return FallbackDecision(False, cur, None, "profile is smooth")
    if current_index + 1 >= len(chain):
        return FallbackDecision(False, cur, None,
            f"{report.classification} but no further fallback profile exists")
    return FallbackDecision(True, cur, chain[current_index + 1].name,
        f"{report.classification}: hitch_rate={report.hitch_rate:.3f} "
        f"median={report.median_ms:.2f}ms")
