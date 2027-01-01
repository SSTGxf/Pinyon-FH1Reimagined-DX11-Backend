"""Division IV Phase II, Genesis Phase II.

Integrates vendored Phase I contract models (div4.phase1, preserved exact,
see phase1/MANIFEST.json) into actual inventoried source execution paths.
No GitHub writes/pushes, no driver install, no VBIOS/clock/voltage/boot
changes, no physical frame-generation or game launches. Synthetic/WARP
tests only. CHL x5/x10 unresolved, VRM decode uncalibrated, telemetry
private and local only.
"""
from . import integration, inventory, telemetry
from . import phase1

__all__ = ["integration", "inventory", "telemetry", "phase1"]
__version__ = "2.0.0"
