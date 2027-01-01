# Division IV Phase II, Genesis Phase II

Local only: PC `D:\SSTGxf\genesis-phase2\div4`, VM mirror
`~/workspace/genesis-phase2/div4`. Phase I (`D:\SSTGxf\genesis-overhaul\div4`)
is preserved unmodified; its modules are vendored exact under
`div4/phase1/` with SHA256 in `div4/phase1/MANIFEST.json`.

No GitHub writes or pushes. No driver install, VBIOS, clock, voltage, or
boot changes. No physical frame generation, no game launches. Synthetic
and WARP (D3D11 software rasterizer) tests only.

## What Phase II adds over Phase I

Phase I was offline contract models. Phase II integrates those contracts
into the actual inventoried source execution paths (`div4/integration.py`):

| Area | Actual path integrated | Boundary enforced |
|---|---|---|
| Ferrox | `gtx570-driver/src/fl.cpp` kFeatureTable parsed live | typed UAV is translated, not native; FH1 contract fails loudly without explicit fallback, via_fallback (never full) with it; read-only MMIO gate faults on any write |
| CHL8266MON | `chl8266mon` monitor.Sample / hwinfo.Reading shapes | exactly 7 channels; raw always preserved; x5 vs x10 UNRESOLVED, explicit pick only; vendor VRM value renamed raw, decode UNCALIBRATED, never stuck, never degrees C; stale never live |
| SplitFrame | `splitframe/src/main.cpp` Options/FrameRecord | strip geometry with even NV12 seam; FrameRecord drift detection; alpha mismatches are correctness failure; telemetry private/local |
| Pinyon DX11/RHI | `shift-engine-dx11/rhi/rhi_d3d11_*.cpp` tokens | flip-discard, R32G32_UINT mapping, UAV bind, Texture2D evidence by file; token presence is code-path evidence, not game proof |
| NFG | `pinyon-nfg/model.py` TinyFlow + OpenVINO device names | quarter-res flow shape; no silent CPU fallback, explicit fallback flagged |
| Azimuth | no source tree inventoried | profile/hitch contract only; fallback requires confirmation, never auto-applied |
| Vodka | binary mod build on PC, no source path | provenance chain only; opt-in never auto-enabled; no game files touched |
| Scarlett | PC `G:\ScarlettCompat`/`H:\ScarlettCompat`, VM compat tree | synthetic PE bounds parse; API registry, unregistered = missing |

Private telemetry: `div4/telemetry.py`, local JSONL under a
`telemetry-private` directory only. URLs, credential-like keys, and
non-monotonic timestamps are refused. Nothing is uploaded; the private
SplitFrame telemetry repo is not written to.

Synthetic WARP: `warp/warp_synth.cpp` creates a `D3D_DRIVER_TYPE_WARP`
device, reports R32G32_UINT typed-UAV support (WARP capability says
nothing about Fermi), and verifies an NV12 64x64 Y-plane checksum through
a staging copy. No swapchain, no present, no physical GPU.

## Run

VM or PC, serialized, one at a time:

```powershell
python -m compileall div4 tests tools
python -m unittest discover -s tests -v
cmake -S warp -B warp\build -G "Visual Studio 17 2022" -A x64
cmake --build warp\build --config Release
.\warp\build\Release\warp_synth.exe
```

Or `.\run_pc.ps1` on the PC, which does exactly that in order and stops
on first failure.
