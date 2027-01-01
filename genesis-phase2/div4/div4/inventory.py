"""Read-only inventory/classification scanner for Division IV Phase II.

Scans caller-supplied local roots, counts source files by extension, and
classifies each known area. Never writes into scanned roots, never follows
symlinks, caps file count, and skips binaries/game data by extension.
Output is a plain dict suitable for private local JSON.
"""
from __future__ import annotations
import os
from pathlib import Path

SOURCE_EXTS = {".cpp", ".h", ".hpp", ".c", ".py", ".cs", ".rs", ".hlsl",
               ".toml", ".cmake", ".txt", ".md", ".json", ".ps1"}
SKIP_DIRS = {".git", "__pycache__", "node_modules", ".freebuff", "out",
             "build", "build-temp", "target", ".vs"}

AREAS = {
    "ferrox": ("gtx570-driver", "feature-translation core; no WDDM entry inventoried"),
    "chl8266mon": ("chl8266mon", "HWiNFO bridge + NVAPI probe; calibration unresolved"),
    "splitframe": ("splitframe", "D3D11 split-render strip prototype; not Mirage FG"),
    "pinyon_dx11": ("pinyon-dx11-backend", "DX11 backend headers/docs; game proof historical"),
    "pinyon_rhi": ("shift-engine-dx11/rhi", "D3D11 RHI device/cmd/rt sources"),
    "nfg": ("pinyon-nfg", "TinyFlow model + OpenVINO benchmark; NPU proof historical"),
    "azimuth": (None, "no source tree inventoried; contract model only"),
    "vodka": (None, "binary mod build on PC; no source path; provenance model only"),
    "scarlett": ("gta6-compat-layer", "compat research tree; PC ScarlettCompat src/include/tests"),
}

def scan_root(root, *, max_files=20000) -> dict:
    root = Path(root)
    if not root.exists():
        return {"root": str(root), "exists": False, "files": 0, "source_files": 0,
                "by_ext": {}, "truncated": False}
    files = source = 0
    by_ext: dict[str, int] = {}
    truncated = False
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            files += 1
            if files > max_files:
                truncated = True
                break
            ext = Path(name).suffix.lower()
            if ext in SOURCE_EXTS:
                source += 1
                by_ext[ext] = by_ext.get(ext, 0) + 1
        if truncated:
            break
    return {"root": str(root), "exists": True, "files": files,
            "source_files": source, "by_ext": dict(sorted(by_ext.items())),
            "truncated": truncated}

def classify(base) -> dict:
    base = Path(base)
    out = {}
    for area, (rel, note) in AREAS.items():
        if rel is None:
            out[area] = {"path": None, "exists": False, "classification": note}
        else:
            scan = scan_root(base / rel)
            out[area] = {**scan, "path": rel, "classification": note}
    return out
