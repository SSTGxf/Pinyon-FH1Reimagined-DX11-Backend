"""Pinyon/Shift RHI capability contracts. Offline model.
A requirement is either met by a backend or reported missing. There is no
silent downgrade: a fallback path must be declared in the contract and is
reported as a fallback, never as full satisfaction."""
from __future__ import annotations
from dataclasses import dataclass, field

class RhiError(ValueError): pass

@dataclass(frozen=True)
class BackendCaps:
    name: str                       # e.g. "dx11", "dx12", "vulkan", "metal"
    features: frozenset             # e.g. {"typed_uav_r32g32_uint", "compute"}
    limits: dict = field(default_factory=dict)  # e.g. {"max_texture_dim": 16384}

@dataclass(frozen=True)
class Requirement:
    feature: str
    fallback: str | None = None     # declared fallback feature, if any
    min_limit: tuple | None = None  # (limit_name, minimum)

@dataclass(frozen=True)
class ContractResult:
    backend: str; satisfied: tuple; via_fallback: tuple; missing: tuple
    @property
    def ok(self): return not self.missing
    @property
    def full(self): return not self.missing and not self.via_fallback

def check_contract(caps: BackendCaps, requirements) -> ContractResult:
    sat, fb, miss = [], [], []
    for r in requirements:
        limit_ok = True
        if r.min_limit:
            name, minimum = r.min_limit
            limit_ok = caps.limits.get(name, 0) >= minimum
        if r.feature in caps.features and limit_ok:
            sat.append(r.feature)
        elif r.fallback and r.fallback in caps.features and limit_ok:
            fb.append((r.feature, r.fallback))
        else:
            miss.append(r.feature)
    return ContractResult(caps.name, tuple(sat), tuple(fb), tuple(miss))

def negotiate(backends, requirements, *, allow_fallback: bool = False) -> ContractResult:
    """First backend (caller order = preference) meeting the contract.
    Fallback-satisfying backends count only if allow_fallback is explicit."""
    results = [check_contract(b, requirements) for b in backends]
    for r in results:
        if r.full or (allow_fallback and r.ok):
            return r
    detail = "; ".join(f"{r.backend}: missing={list(r.missing)} fallback={list(r.via_fallback)}"
                       for r in results) or "no backends"
    raise RhiError(f"no backend satisfies contract ({detail})")

# Illustrative FH1-on-DX11 style profile. The typed-UAV entry models the known
# Fermi-class blocker shape: absent feature => contract fails, loudly.
FH1_DX11_PROFILE = (
    Requirement("swapchain_flip"),
    Requirement("typed_uav_r32g32_uint"),          # no declared fallback
    Requirement("compute"),
    Requirement("texture_2d", min_limit=("max_texture_dim", 8192)),
)
