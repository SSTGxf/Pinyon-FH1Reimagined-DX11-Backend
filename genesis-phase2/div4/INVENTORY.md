# Division IV Phase II inventory and classification

Inventoried 2026-12-31. VM roots under `~/workspace`, PC roots by SSH
shallow listing only. No GitHub writes, no launches, no hardware actions.
Counts from `tools/scan_inventory.py` (source extensions only, binaries
and game data skipped, symlinks not followed).

| Area | Actual source path | Files / source | Classification | Honest non-claims |
|---|---|---|---|---|
| Ferrox | VM `gtx570-driver` (`include/gtx570/fl.h`, `src/fl.cpp`) | 8 / 6 | Feature-level translation core, plain C++ | No WDDM DxgkDdi entry or adapter init inventoried; not a loadable driver; no DX12/Vulkan claim earned; typed UAV translated, mesh/RT/VRS not native |
| CHL8266MON | VM `chl8266mon` (`hwinfo.py`, `monitor.py`, `nvapi_probe.py`, tests) | 10 / 9 | HWiNFO shared-memory bridge + read-only NVAPI probe | x5 vs x10 current/power UNRESOLVED; VRM temp decode UNCALIBRATED (not stuck); Ferrox kernel backend unavailable; physical run still pending |
| SplitFrame | VM `splitframe/src/main.cpp` | 3 / 3 | Standalone D3D11 two-GPU split-render strip prototype | This tree is split rendering, not Mirage capture/interpolation FG; no physical FG run in Phase II; telemetry stays private/local |
| Pinyon DX11 | VM `pinyon-dx11-backend` | 52 / 51 | DX11 backend headers, docs, executor surfaces | FH1 playable proof is historical (2026-12-10); Phase II token evidence is not a new game run |
| Pinyon RHI | VM `shift-engine-dx11/rhi` (device/cmd/rt) | 4 / 4 | D3D11 RHI implementation sources | Flip-discard and R32G32_UINT mapping present in source; Fermi typed-UAV blocker remains a hardware contract failure, not solved by mapping |
| NFG | VM `pinyon-nfg` (`model.py`, `benchmark_openvino.py`) | 8 / 6 | TinyFlow quarter-res flow, host warp, OpenVINO NPU benchmark | Sub-15ms 720p pipeline is historical; no NPU run in Phase II; no silent CPU fallback |
| Azimuth | none inventoried (VM or PC shallow roots) | 0 | Contract model only | No source execution path to integrate; profile fallback is recommendation-only |
| Vodka | PC `E:\vodka-nomesh-v0.8.11-win64` (binary build) | n/a | Provenance/mesh contract only | No source path; game files untouched; opt-in patches never auto-enabled |
| Scarlett | PC `G:\ScarlettCompat`, `H:\ScarlettCompat` (src/include/tests/defs); VM `gta6-compat-layer` | 180 / 147 (VM tree) | Compat layer sources + research | Synthetic PE parse only in Phase II; unregistered API = missing |
| Pinyon PC trees | PC `H:\pinyon d11\source`, `H:\PinyonShift`, `H:\DLS from C\shift-engine-main` | shallow list only | Present on PC | `D:\DLS` does not exist on PC now; do not assume that path |

Phase I preserved: PC `D:\SSTGxf\genesis-overhaul\div4` (8 modules +
20 tests) untouched by Phase II; vendored copies under `div4/phase1/`
hash-verified against the Phase I tree.
