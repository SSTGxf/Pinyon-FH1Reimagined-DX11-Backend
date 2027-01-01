"""ScarlettCompat: synthetic PE bounds parser + API coverage registry.
Parses only caller-supplied bytes (tests build synthetic PEs); every offset
is bounds-checked, overflow/truncation is an error, never a guess."""
from __future__ import annotations
import struct
from dataclasses import dataclass

class ScarlettError(ValueError): pass

@dataclass(frozen=True)
class Section:
    name: str; virtual_size: int; virtual_address: int
    raw_size: int; raw_ptr: int

@dataclass(frozen=True)
class PeInfo:
    machine: int; num_sections: int; sections: tuple
    import_rva: int; import_size: int; size_of_image: int

def _need(data: bytes, off: int, size: int, what: str):
    if off < 0 or size < 0 or off + size > len(data):
        raise ScarlettError(f"{what} out of bounds: off={off} size={size} file={len(data)}")

def parse_pe(data: bytes, *, max_sections: int = 96) -> PeInfo:
    if len(data) < 0x40: raise ScarlettError("file too small for DOS header")
    if data[0:2] != b"MZ": raise ScarlettError("missing MZ signature")
    (e_lfanew,) = struct.unpack_from("<I", data, 0x3C)
    _need(data, e_lfanew, 4 + 20, "PE signature + COFF header")
    if data[e_lfanew:e_lfanew+4] != b"PE\0\0": raise ScarlettError("missing PE signature")
    coff = e_lfanew + 4
    machine, num_sections = struct.unpack_from("<HH", data, coff)
    (opt_size,) = struct.unpack_from("<H", data, coff + 16)
    if num_sections == 0 or num_sections > max_sections:
        raise ScarlettError(f"section count {num_sections} out of bounds (max {max_sections})")
    opt = coff + 20
    _need(data, opt, opt_size, "optional header")
    if opt_size < 96: raise ScarlettError("optional header too small for data directories")
    (magic,) = struct.unpack_from("<H", data, opt)
    if magic not in (0x10B, 0x20B): raise ScarlettError(f"bad optional-header magic {magic:#x}")
    dd_base = opt + (96 if magic == 0x10B else 112)
    _need(data, dd_base, 16, "data directories (export+import)")
    import_rva, import_size = struct.unpack_from("<II", data, dd_base + 8)
    (size_of_image,) = struct.unpack_from("<I", data, opt + 56)
    sec_off = opt + opt_size
    _need(data, sec_off, num_sections * 40, "section table")
    sections = []
    for i in range(num_sections):
        o = sec_off + i * 40
        name = data[o:o+8].split(b"\0")[0].decode("ascii", "replace")
        vsize, vaddr, raw_size, raw_ptr = struct.unpack_from("<IIII", data, o + 8)
        if raw_size:
            _need(data, raw_ptr, raw_size, f"section {name} raw data")
        sections.append(Section(name, vsize, vaddr, raw_size, raw_ptr))
    return PeInfo(machine, num_sections, tuple(sections), import_rva, import_size, size_of_image)

def rva_to_offset(pe: PeInfo, rva: int, size: int = 1) -> int:
    if rva < 0 or size <= 0: raise ScarlettError("bad rva/size")
    for s in pe.sections:
        span = max(s.virtual_size, s.raw_size)
        if s.virtual_address <= rva and rva + size <= s.virtual_address + span:
            off = s.raw_ptr + (rva - s.virtual_address)
            if rva - s.virtual_address + size > s.raw_size:
                raise ScarlettError(f"rva {rva:#x} in virtual-only tail of {s.name}")
            return off
    raise ScarlettError(f"rva {rva:#x}+{size} not inside any section")

# ---- API coverage registry ------------------------------------------------
STATUSES = ("implemented", "stub", "missing")

class ApiRegistry:
    def __init__(self): self._apis = {}  # (module, name) -> status
    def register(self, module: str, name: str, status: str):
        if status not in STATUSES: raise ScarlettError(f"bad status {status!r}")
        key = (module, name)
        if key in self._apis and self._apis[key] != status:
            raise ScarlettError(f"conflicting status for {module}!{name}: "
                                f"{self._apis[key]} vs {status}")
        self._apis[key] = status
    def status(self, module: str, name: str) -> str:
        return self._apis.get((module, name), "missing")  # unregistered == missing, loudly
    def coverage(self, module: str | None = None) -> dict:
        items = [(k, v) for k, v in self._apis.items() if module is None or k[0] == module]
        total = len(items)
        counts = {s: sum(1 for _, v in items if v == s) for s in STATUSES}
        return {"module": module, "total": total, **counts,
                "implemented_pct": (100.0 * counts["implemented"] / total) if total else 0.0}
    def gaps(self, module: str | None = None) -> list:
        return sorted(f"{m}!{n}:{s}" for (m, n), s in self._apis.items()
                      if s != "implemented" and (module is None or m == module))
