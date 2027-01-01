"""Vodka: patch provenance chain + mesh pipeline model. Offline/synthetic.
No game files, no patching of real binaries. Provenance is mandatory:
a patch without source/base/result hashes does not enter the chain."""
from __future__ import annotations
from dataclasses import dataclass

class VodkaError(ValueError): pass

@dataclass(frozen=True)
class Patch:
    patch_id: str; source: str; author: str
    base_hash: str; result_hash: str
    depends_on: tuple = (); opt_in: bool = False; reversible: bool = False
    def __post_init__(self):
        for f in ("patch_id", "source", "author", "base_hash", "result_hash"):
            if not getattr(self, f): raise VodkaError(f"patch missing provenance field {f}")
        if self.base_hash == self.result_hash:
            raise VodkaError(f"patch {self.patch_id}: base_hash == result_hash (no-op)")

def verify_chain(patches, *, initial_hash: str) -> list[str]:
    """Topologically order patches; verify dependency presence, acyclicity,
    and hash continuity from initial_hash through each applied patch.
    Returns applied order. Opt-in patches are included only as listed by the
    caller; this function never enables anything by itself."""
    by_id = {}
    for p in patches:
        if p.patch_id in by_id: raise VodkaError(f"duplicate patch_id {p.patch_id}")
        by_id[p.patch_id] = p
    for p in patches:
        for d in p.depends_on:
            if d not in by_id: raise VodkaError(f"patch {p.patch_id} depends on missing {d}")
    order, state = [], {}
    def visit(pid, stack):
        if state.get(pid) == "done": return
        if state.get(pid) == "visiting":
            raise VodkaError(f"dependency cycle: {' -> '.join(stack + [pid])}")
        state[pid] = "visiting"
        for d in by_id[pid].depends_on: visit(d, stack + [pid])
        state[pid] = "done"; order.append(pid)
    for p in patches: visit(p.patch_id, [])
    current = initial_hash
    for pid in order:
        p = by_id[pid]
        if p.base_hash != current:
            raise VodkaError(f"patch {pid}: base_hash {p.base_hash} != current {current} "
                             f"(chain discontinuity)")
        current = p.result_hash
    return order

# ---- mesh pipeline model -------------------------------------------------
STAGES = ("extract", "decode", "convert", "validate", "ready")

@dataclass
class MeshJob:
    name: str; stage_index: int = 0
    vertex_count: int = 0; indices: tuple = ()
    @property
    def stage(self): return STAGES[self.stage_index]
    def advance(self, *, max_vertices: int = 4_000_000, max_indices: int = 12_000_000):
        if self.stage == "ready": raise VodkaError(f"{self.name}: already ready")
        nxt = STAGES[self.stage_index + 1]
        if nxt == "validate":
            if not (0 < self.vertex_count <= max_vertices):
                raise VodkaError(f"{self.name}: vertex_count {self.vertex_count} out of bounds")
            if len(self.indices) > max_indices or len(self.indices) % 3:
                raise VodkaError(f"{self.name}: index count {len(self.indices)} invalid")
            if self.indices and (min(self.indices) < 0 or max(self.indices) >= self.vertex_count):
                raise VodkaError(f"{self.name}: index out of vertex bounds")
        self.stage_index += 1
        return self.stage

def mesh_stats(job: MeshJob) -> dict:
    tris = [job.indices[i:i+3] for i in range(0, len(job.indices) - 2, 3)]
    degenerate = sum(1 for t in tris if len(set(t)) < 3)
    return {"name": job.name, "stage": job.stage, "vertices": job.vertex_count,
            "triangles": len(tris), "degenerate_triangles": degenerate}
