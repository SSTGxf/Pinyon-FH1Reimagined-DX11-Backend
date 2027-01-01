"""Division IV Phase II: integrate Phase I models into actual source paths.

Each adapter consumes the real shapes found in the inventoried sources
(see INVENTORY.md) and drives the vendored Phase I contract models in
div4.phase1. Nothing here touches hardware, installs a driver, changes
clocks/voltage/VBIOS/boot, launches a game or frame generation, or writes
to GitHub. CHL current/power scale stays UNRESOLVED (x5 vs x10, explicit
pick only, raw always preserved); VRM temperature decode is UNCALIBRATED
(raw preserved, never presented as a stuck sensor or as degrees C).
"""
from __future__ import annotations
import re
from dataclasses import dataclass
from .phase1 import azimuth, chl8266mon as chl, ferrox, nfg, pinyon_rhi as rhi
from .phase1 import scarlett, splitframe as sf, vodka

class IntegrationError(ValueError): pass

# ---------------------------------------------------------------- CHL8266MON
# Actual path: chl8266mon/src/chl8266mon/{hwinfo.py,monitor.py}
#   hwinfo.parse_snapshot -> list[Reading(sensor,label,type,value,...)]
#   monitor.sample_from_readings -> Sample(voltage_v, vin_12v, iin_a_raw,
#     iout_a_raw, pin_w_raw, pout_w_raw, vrm_temp_c, current_scale)
# Known honesty gaps in that path, closed here at the boundary:
#   * Sample.vrm_temp_c carries the vendor's bad conversion (e.g. 27) as if
#     it were degrees C. Here it is renamed vrm_temp_raw, decoded C is None
#     (uncalibrated), and it is never called stuck.
#   * Sample accepts any current_scale float. Here only an explicit x5 or
#     x10 pick scales anything; default is unresolved raw with both
#     candidates shown. Seth's standing x10 rule is a caller pick, not a
#     silent default baked into data.
#   * Exactly 7 channels are required; a partial sample is an error, not a
#     row with silent blanks presented as live.

def chl_snapshot_from_sample(sample, *, backend=chl.Backend.HWINFO_BRIDGE) -> chl.Snapshot:
    """sample: object/dict with the actual monitor.Sample field names."""
    get = (lambda k: sample.get(k)) if isinstance(sample, dict) else \
          (lambda k: getattr(sample, k, None))
    mapping = {"vin": "vin_12v", "vout": "voltage_v", "iin": "iin_a_raw",
               "iout": "iout_a_raw", "pin": "pin_w_raw", "pout": "pout_w_raw",
               "vrm_temp_raw": "vrm_temp_c"}  # vendor value is raw, not C
    values, missing = {}, []
    for chan, field in mapping.items():
        v = get(field)
        if v is None: missing.append(field)
        else: values[chan] = float(v)
    if missing:
        raise IntegrationError(f"CHL sample missing channels {missing}; "
                               "exactly 7 required, partial is not live data")
    ts = get("timestamp")
    if ts is None: raise IntegrationError("CHL sample has no timestamp")
    return chl.Snapshot(backend, float(ts), values)

def chl_report(sample, *, now: float, explicit_scale=None, max_age_s: float = 2.0) -> dict:
    snap = chl_snapshot_from_sample(sample)
    fresh = chl.freshness(snap, now=now, max_age_s=max_age_s)
    out = {"backend": snap.backend.value, "timestamp": snap.timestamp,
           "age_s": fresh.age_s, "stale": fresh.stale, "live": fresh.live,
           "raw": dict(snap.values), "scale_status": "unresolved_raw",
           "explicit_scale": explicit_scale, "scaled": {}, "candidates": {}}
    for chan in ("iin", "iout", "pin", "pout"):
        r = chl.scale_reading(snap, chan, explicit_scale=explicit_scale)
        out["scaled"][chan] = r.scaled
        out["candidates"][chan] = {str(k): v for k, v in r.candidates.items()}
        out["scale_status"] = r.status
    t = chl.vrm_temperature(snap)
    out["vrm_temp"] = {"raw": t.raw, "decoded_c": t.decoded_c,
                       "status": t.status, "stuck": t.stuck}
    out["csv_row"] = chl.csv_row(snap, now=now, max_age_s=max_age_s)
    return out

# --------------------------------------------------------------------- Ferrox
# Actual path: gtx570-driver/include/gtx570/fl.h + src/fl.cpp
#   Feature enum + kFeatureTable rows {Feature::kX, FeatureSupport::kY, note}
#   Hardware FL 11.0; reported FL is translation, not hardware capability.
# No WDDM DxgkDdi entry/adapter init exists in the inventoried tree, so
# classification is feature-translation core only, not a loadable driver.

_FEATURE_RE = re.compile(
    r"\{Feature::(k\w+),\s*FeatureSupport::(k\w+),", re.S)
_CAMEL = re.compile(r"(?<!^)(?=[A-Z])")

def _snake(name: str) -> str:
    s = _CAMEL.sub("_", name[1:] if name.startswith("k") else name).lower()
    return s.replace("r32_g32", "r32g32")  # kTypedUavR32G32Uint contract name

def ferrox_feature_table(fl_cpp_text: str) -> dict:
    """Parse the actual kFeatureTable rows out of fl.cpp source text."""
    rows = {_snake(f): s[1:].lower() for f, s in _FEATURE_RE.findall(fl_cpp_text)}
    if not rows:
        raise IntegrationError("no kFeatureTable rows found; not the Ferrox fl.cpp path")
    return rows

def ferrox_caps(fl_cpp_text: str) -> rhi.BackendCaps:
    """Caps a contract may rely on: native+translated only. Emulated is a
    declared fallback, unsupported is missing. Typed UAV on Fermi is
    'translated' in the table, so it is NOT native caps; callers must
    declare the rewrite fallback explicitly (see ferrox_contract)."""
    table = ferrox_feature_table(fl_cpp_text)
    native = frozenset(k for k, v in table.items() if v == "native")
    return rhi.BackendCaps("ferrox-fermi-fl11", native, {"max_texture_dim": 16384})

def ferrox_contract(fl_cpp_text: str, *, allow_translated_fallback: bool = False):
    """FH1 DX11 profile vs Ferrox table. Without explicit fallback allowance
    the R32G32_UINT typed-UAV requirement fails loudly, matching the known
    Fermi blocker. With it, satisfaction is reported via_fallback, never full."""
    table = ferrox_feature_table(fl_cpp_text)
    feats = {"swapchain_flip", "compute", "texture_2d"}
    if table.get("typed_uav_r32g32_uint") == "native":
        feats.add("typed_uav_r32g32_uint")
    caps = rhi.BackendCaps("ferrox-fermi-fl11", frozenset(feats),
                           {"max_texture_dim": 16384})
    reqs = [rhi.Requirement("swapchain_flip"),
            rhi.Requirement("typed_uav_r32g32_uint",
                            fallback="compute" if allow_translated_fallback else None),
            rhi.Requirement("compute"),
            rhi.Requirement("texture_2d", min_limit=("max_texture_dim", 8192))]
    return rhi.check_contract(caps, reqs)

def ferrox_readonly_gate(accesses, *, vendor=0x10DE, device=0x1080,
                         bar_size=0x1000000, ranges=None):
    """Drive the Phase I init machine over a synthetic/recorded trace.
    Read-only only; any write faults the machine. No hardware access."""
    ranges = ranges or [ferrox.MmioRange(0, bar_size)]
    m = ferrox.InitMachine(expected_vendor=vendor, expected_device=device)
    m.begin_probe(); m.identify(vendor, device)
    m.validate_mmio(accesses, bar_size=bar_size, ranges=ranges)
    state = m.ready()
    return {"state": state.value, "reads": m.mmio.reads, "writes": m.mmio.writes,
            "history": [e for e, _, _ in m.history]}

# ----------------------------------------------------------------- SplitFrame
# Actual path: splitframe/src/main.cpp (standalone D3D11 two-GPU strip
# prototype; Options/FrameRecord/ConfigSummary, staging transfer, alpha
# frame-id check). That is split rendering, NOT Mirage frame generation
# capture/interpolation; classified separately in INVENTORY.md.
# Integration here is geometry/telemetry accounting only. No capture, no
# GPU launch, no physical FG.

@dataclass(frozen=True)
class StripPlan:
    width: int; height: int; strip_fraction: float
    primary_width: int; strip_width: int; strip_bytes_nv12: int

def splitframe_strip_plan(width: int, height: int, strip_fraction: float) -> StripPlan:
    if width < 64 or height < 64:
        raise IntegrationError("resolution below actual Options minimum 64x64")
    if not (0.0 < strip_fraction < 0.95):
        raise IntegrationError("strip fraction out of actual Options range (0, 0.95)")
    strip_w = int(round(width * strip_fraction))
    strip_w -= strip_w % 2  # NV12 chroma pairs; seam must stay even
    if strip_w <= 0 or strip_w >= width:
        raise IntegrationError("strip width collapses at this resolution/fraction")
    frame = sf.Nv12Frame(0, 0.0, strip_w, height if height % 2 == 0 else height - 1)
    return StripPlan(width, height, strip_fraction, width - strip_w, strip_w,
                     frame.total_bytes)

_FRAME_FIELDS = ("frameId", "e2eMs", "submitMs", "syncWaitMs",
                 "transferMs", "alphaMismatches", "alphaChecked", "bytes")

def splitframe_frame_record_fields(main_cpp_text: str) -> tuple:
    m = re.search(r"struct FrameRecord \{(.*?)\};", main_cpp_text, re.S)
    if not m: raise IntegrationError("FrameRecord not found; not the SplitFrame main.cpp path")
    fields = tuple(re.findall(r"\b(?:int|double|size_t)\s+(\w+)", m.group(1)))
    if fields != _FRAME_FIELDS:
        raise IntegrationError(f"FrameRecord drift: {fields} != {_FRAME_FIELDS}")
    return fields

def splitframe_telemetry_summary(records) -> dict:
    """records: dicts with actual FrameRecord field names. Private/local
    accounting only; alpha mismatches are a correctness failure, not noise."""
    recs = list(records)
    if not recs: raise IntegrationError("no frame records")
    ids = [r["frameId"] for r in recs]
    if ids != sorted(ids) or len(set(ids)) != len(ids):
        raise IntegrationError("frameId must be strictly increasing")
    mism = sum(int(r["alphaMismatches"]) for r in recs)
    checked = sum(int(r["alphaChecked"]) for r in recs)
    ts, t = [], 0.0
    for r in recs:
        if r["e2eMs"] <= 0: raise IntegrationError("e2eMs must be positive")
        t += r["e2eMs"] / 1000.0; ts.append(t)
    fps = sf.fps_accounting([0.0] + ts) if len(ts) >= 1 else None
    return {"frames": len(recs), "alpha_mismatches": mism, "alpha_checked": checked,
            "correct": mism == 0 and checked > 0,
            "mean_fps_from_e2e": fps.mean_fps if fps else None,
            "p99_frametime_ms": fps.p99_frametime_ms if fps else None,
            "bytes_total": sum(int(r["bytes"]) for r in recs),
            "private": True}

# ------------------------------------------------------------ Pinyon DX11/RHI
# Actual paths: shift-engine-dx11/rhi/rhi_d3d11_*.cpp (flip-discard
# swapchain, Format::Rg32Uint -> DXGI_FORMAT_R32G32_UINT mapping) and
# pinyon-dx11-backend/include/rex/graphics/d3d11/*.h. Token presence in
# source is evidence of a code path, not proof of a game run.

_RHI_TOKENS = {
    "swapchain_flip": "DXGI_SWAP_EFFECT_FLIP_DISCARD",
    "typed_uav_r32g32_uint": "DXGI_FORMAT_R32G32_UINT",
    "compute": "D3D11_BIND_UNORDERED_ACCESS",
    "texture_2d": "ID3D11Texture2D",
}

def pinyon_rhi_caps(source_texts: dict, *, name="pinyon-dx11-rhi") -> tuple:
    """source_texts: {path: text}. Returns (BackendCaps, evidence dict)."""
    evidence = {}
    for feat, token in _RHI_TOKENS.items():
        hits = [p for p, t in source_texts.items() if token in t]
        if hits: evidence[feat] = sorted(hits)
    caps = rhi.BackendCaps(name, frozenset(evidence), {"max_texture_dim": 16384})
    return caps, evidence

def pinyon_contract(source_texts: dict):
    caps, evidence = pinyon_rhi_caps(source_texts)
    return rhi.check_contract(caps, rhi.FH1_DX11_PROFILE), evidence

# ------------------------------------------------------------------------ NFG
# Actual path: pinyon-nfg/model.py TinyFlow (6x180x320 in, 5x180x320 out,
# host warp) + benchmark_openvino.py --device {NPU,CPU,GPU}, which exits if
# the requested device is unavailable. Integration preserves that: no
# silent CPU fallback, explicit fallback is flagged.

def nfg_select(available_devices, latencies_ms: dict, *, budget_ms=15.0,
               allow_cpu_fallback=False, allow_gpu_fallback=False):
    kind = {"NPU": "npu", "GPU": "gpu", "CPU": "cpu"}
    devs = []
    for name in available_devices:
        k = kind.get(str(name).upper())
        if k is None: raise IntegrationError(f"unknown OpenVINO device {name!r}")
        if k not in latencies_ms:
            raise IntegrationError(f"no latency estimate for {name}; refusing to guess")
        devs.append(nfg.Device(str(name), k, True, float(latencies_ms[k])))
    return nfg.select_device(devs, prefer="npu", budget_ms=budget_ms,
                             allow_cpu_fallback=allow_cpu_fallback,
                             allow_gpu_fallback=allow_gpu_fallback)

def nfg_flow_shape(width=1280, height=720) -> dict:
    """TinyFlow contract from model.py: quarter-res flow, host warp."""
    if width % 4 or height % 4:
        raise IntegrationError("720p-style input must divide by 4 for quarter-res flow")
    return {"input_channels": 6, "flow_width": width // 4, "flow_height": height // 4,
            "output_channels": 5, "host_warp": True, "budget_ms": 15.0}

# -------------------------------------------------------------------- Azimuth
# No Azimuth source tree was inventoried in VM or PC shallow roots; this is
# profile/hitch contract only. Fallback is a recommendation requiring
# confirmation, never auto-applied.

def azimuth_decide(chain, device_features, frametimes_ms):
    profile, index = azimuth.resolve_profile(chain, device_features)
    report = azimuth.classify_hitches(frametimes_ms)
    decision = azimuth.fallback_decision(chain, index, report)
    return {"profile": profile.name, "fallback_index": index,
            "classification": report.classification,
            "recommend_fallback": decision.recommend_fallback,
            "to_profile": decision.to_profile, "reason": decision.reason,
            "requires_confirmation": decision.requires_confirmation,
            "auto_applied": False}

# ---------------------------------------------------------------------- Vodka
# Actual Vodka is a binary mod build (E:\vodka-nomesh-v0.8.11-win64 on PC);
# no source execution path inventoried, and game files are out of scope.
# Integration is provenance/mesh contract only; opt-in stays opt-in.

def vodka_apply_plan(patches, *, initial_hash: str, enable_opt_in=()) -> dict:
    enable = set(enable_opt_in)
    selected = [p for p in patches if not p.opt_in or p.patch_id in enable]
    skipped = [p.patch_id for p in patches if p.opt_in and p.patch_id not in enable]
    order = vodka.verify_chain(selected, initial_hash=initial_hash) if selected else []
    return {"order": order, "skipped_opt_in": skipped,
            "opt_in_enabled": sorted(enable & {p.patch_id for p in patches})}

# -------------------------------------------------------------------- Scarlett
# Actual paths: G:\ScarlettCompat / H:\ScarlettCompat (src/include/tests/
# defs) on PC; VM gta6-compat-layer is ScarlettCompat-adjacent research.
# Integration parses caller-supplied/synthetic PE bytes only and tracks API
# coverage; unregistered reads missing, never assumed implemented.

def scarlett_scan(pe_bytes: bytes, registry: scarlett.ApiRegistry | None = None) -> dict:
    pe = scarlett.parse_pe(pe_bytes)
    out = {"machine": pe.machine, "sections": [s.name for s in pe.sections],
           "import_rva": pe.import_rva, "size_of_image": pe.size_of_image}
    if registry is not None:
        out["coverage"] = registry.coverage()
        out["gaps"] = registry.gaps()
    return out
