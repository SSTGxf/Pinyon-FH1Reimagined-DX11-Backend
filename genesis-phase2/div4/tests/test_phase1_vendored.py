import struct, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from div4.phase1 import azimuth, chl8266mon as chl, ferrox, nfg, pinyon_rhi as rhi
from div4.phase1 import scarlett, splitframe as sf, vodka

class Ferrox(unittest.TestCase):
    RANGES = [ferrox.MmioRange(0, 0x1000), ferrox.MmioRange(0x8000, 0x9000, writable=True)]
    def test_happy_path_readonly_ready(self):
        m = ferrox.InitMachine(expected_vendor=0x10DE, expected_device=0x1080)
        m.begin_probe(); m.identify(0x10DE, 0x1080)
        m.validate_mmio([ferrox.MmioAccess(0, 4, "read", 1),
                         ferrox.MmioAccess(0x10, 4, "read")],
                        bar_size=0x10000, ranges=self.RANGES)
        self.assertEqual(m.ready(), ferrox.State.READY_READONLY)
        self.assertEqual(m.mmio.writes, 0)
    def test_illegal_transition_and_identity_mismatch_faults(self):
        m = ferrox.InitMachine(expected_vendor=1, expected_device=2)
        with self.assertRaises(ferrox.FerroxError): m.ready()
        m.begin_probe()
        with self.assertRaises(ferrox.FerroxError): m.identify(9, 9)
        self.assertEqual(m.state, ferrox.State.FAULTED)
        m.reset(); self.assertEqual(m.state, ferrox.State.IDLE)
    def test_parser_bounds(self):
        bad = [
            [ferrox.MmioAccess(0xFFFC, 8, "read")],          # exceeds BAR
            [ferrox.MmioAccess(2, 4, "read")],               # misaligned
            [ferrox.MmioAccess(0x4000, 4, "read")],          # outside allow-list
            [ferrox.MmioAccess(0, 4, "write", 1)],           # write in RO trace
            [ferrox.MmioAccess(0, 3, "read")],               # bad width
            [ferrox.MmioAccess(0, 1, "read", 256)],          # value overflow
        ]
        for trace in bad:
            with self.assertRaises(ferrox.FerroxError):
                ferrox.parse_mmio_trace(trace, bar_size=0x10000, ranges=self.RANGES)
        with self.assertRaises(ferrox.FerroxError):  # too long
            ferrox.parse_mmio_trace([ferrox.MmioAccess(0, 4, "read")] * 5,
                                    bar_size=0x10000, ranges=self.RANGES, max_records=4)
        # writable range honored only when writes explicitly allowed
        s = ferrox.parse_mmio_trace([ferrox.MmioAccess(0x8000, 4, "write", 7)],
                                    bar_size=0x10000, ranges=self.RANGES, allow_writes=True)
        self.assertEqual(s.writes, 1)
        with self.assertRaises(ferrox.FerroxError):  # write to RO range even if allowed
            ferrox.parse_mmio_trace([ferrox.MmioAccess(0, 4, "write", 7)],
                                    bar_size=0x10000, ranges=self.RANGES, allow_writes=True)

def snap(ts=100.0, backend=chl.Backend.HWINFO_BRIDGE, **over):
    vals = {c: 1.0 for c in chl.CHANNELS}; vals.update(over)
    return chl.Snapshot(backend, ts, vals)

class Chl(unittest.TestCase):
    def test_stale_never_live_and_future_rejected(self):
        self.assertTrue(chl.freshness(snap(), now=101.0).live)
        f = chl.freshness(snap(), now=103.0)
        self.assertTrue(f.stale); self.assertFalse(f.live)
        with self.assertRaises(chl.ChlError): chl.freshness(snap(), now=99.0)
    def test_scale_unresolved_by_default(self):
        r = chl.scale_reading(snap(iout=2.0), "iout")
        self.assertIsNone(r.scaled); self.assertEqual(r.status, "unresolved_raw")
        self.assertEqual(r.candidates, {5.0: 10.0, 10.0: 20.0})
        r10 = chl.scale_reading(snap(iout=2.0), "iout", explicit_scale=10.0)
        self.assertEqual((r10.scaled, r10.status), (20.0, "explicit_scale"))
        with self.assertRaises(chl.ChlError):
            chl.scale_reading(snap(), "iout", explicit_scale=7.0)
    def test_vrm_temp_not_stuck_uncalibrated(self):
        t = chl.vrm_temperature(snap(vrm_temp_raw=27.0))
        self.assertIsNone(t.decoded_c); self.assertEqual(t.status, "uncalibrated")
        self.assertFalse(t.stuck)
        cal = chl.vrm_temperature(snap(vrm_temp_raw=150.0),
                                  calibration=[(100, 40.0), (200, 80.0)])
        self.assertEqual(cal.decoded_c, 60.0)
    def test_exactly_seven_channels_and_unavailable_backend(self):
        with self.assertRaises(chl.ChlError):
            chl.Snapshot(chl.Backend.HWINFO_BRIDGE, 0, {"vin": 1})
        with self.assertRaises(chl.ChlError): snap(backend=chl.Backend.FERROX_KERNEL)
        row = chl.csv_row(snap(), now=100.5)
        self.assertIsNone(row["pout_scaled"]); self.assertEqual(row["vrm_temp_status"], "uncalibrated")

class SplitFrame(unittest.TestCase):
    def test_nv12_sizes_and_validation(self):
        f = sf.Nv12Frame(0, 0.0, 1920, 1080)
        self.assertEqual(f.total_bytes, 1920 * 1080 * 3 // 2)
        with self.assertRaises(sf.SplitFrameError): sf.Nv12Frame(0, 0, 1919, 1080)
        with self.assertRaises(sf.SplitFrameError): sf.Nv12Frame(0, 0, 64, 64, y_stride=32)
    def test_queue_policies_and_monotonic(self):
        q = sf.Nv12Queue(2)
        for i in range(3): q.push(sf.Nv12Frame(i, i / 60, 64, 64))
        self.assertEqual((len(q), q.dropped_oldest, q.pop().seq), (2, 1, 1))
        with self.assertRaises(sf.SplitFrameError): q.push(sf.Nv12Frame(2, 1.0, 64, 64))
        q2 = sf.Nv12Queue(1, "reject"); q2.push(sf.Nv12Frame(0, 0, 64, 64))
        with self.assertRaises(sf.SplitFrameError): q2.push(sf.Nv12Frame(1, 0.1, 64, 64))
    def test_fps_and_presentmon(self):
        r = sf.fps_accounting([i / 60 for i in range(61)])
        self.assertAlmostEqual(r.mean_fps, 60.0, places=6)
        row = {c: "1" for c in sf.PRESENTMON_REQUIRED}
        row.update(Application="game", SwapChainAddress="0x1", PresentRuntime="DXGI",
                   TimeInSeconds="0.0", MsBetweenPresents="16.7")
        parsed = sf.validate_presentmon_rows([row])
        self.assertEqual(parsed[0]["ProcessID"], 1)
        bad = dict(row); del bad["MsUntilDisplayed"]
        with self.assertRaises(sf.SplitFrameError): sf.validate_presentmon_rows([bad])

class Rhi(unittest.TestCase):
    DX11 = rhi.BackendCaps("dx11", frozenset({"swapchain_flip", "typed_uav_r32g32_uint",
                                              "compute", "texture_2d"}),
                           {"max_texture_dim": 16384})
    FERMI = rhi.BackendCaps("dx11-fermi", frozenset({"swapchain_flip", "compute", "texture_2d"}),
                            {"max_texture_dim": 16384})
    def test_contract_and_fermi_blocker_is_loud(self):
        self.assertTrue(rhi.check_contract(self.DX11, rhi.FH1_DX11_PROFILE).full)
        res = rhi.check_contract(self.FERMI, rhi.FH1_DX11_PROFILE)
        self.assertFalse(res.ok); self.assertEqual(res.missing, ("typed_uav_r32g32_uint",))
        with self.assertRaises(rhi.RhiError):
            rhi.negotiate([self.FERMI], rhi.FH1_DX11_PROFILE)
        self.assertEqual(rhi.negotiate([self.FERMI, self.DX11], rhi.FH1_DX11_PROFILE).backend, "dx11")
    def test_fallback_must_be_declared_and_allowed(self):
        req = [rhi.Requirement("mesh_shaders", fallback="compute")]
        caps = rhi.BackendCaps("x", frozenset({"compute"}))
        res = rhi.check_contract(caps, req)
        self.assertTrue(res.ok); self.assertFalse(res.full)
        with self.assertRaises(rhi.RhiError): rhi.negotiate([caps], req)
        self.assertTrue(rhi.negotiate([caps], req, allow_fallback=True).ok)

class Nfg(unittest.TestCase):
    DEVS = [nfg.Device("npu0", "npu", True, 9.0), nfg.Device("cpu", "cpu", True, 40.0)]
    def test_no_silent_cpu_fallback(self):
        self.assertEqual(nfg.select_device(self.DEVS).device.kind, "npu")
        dead = [nfg.Device("npu0", "npu", False, 9.0), nfg.Device("cpu", "cpu", True, 10.0)]
        with self.assertRaises(nfg.NfgError): nfg.select_device(dead)
        sel = nfg.select_device(dead, allow_cpu_fallback=True)
        self.assertTrue(sel.fallback_used); self.assertEqual(sel.device.kind, "cpu")
        over = [nfg.Device("npu0", "npu", True, 99.0)]  # over 15ms budget
        with self.assertRaises(nfg.NfgError): nfg.select_device(over)
    def test_bounded_queue_stale_eviction(self):
        q = nfg.BoundedQueue(2, max_age_ms=15)
        self.assertTrue(q.push(nfg.Job(0, 0.0, 1280, 720)))
        self.assertTrue(q.push(nfg.Job(1, 0.010, 1280, 720)))
        self.assertFalse(q.push(nfg.Job(2, 0.011, 1280, 720)))  # full
        job = q.pop(now=0.020)  # seq0 age 20ms stale, seq1 age 10ms fresh
        self.assertEqual(job.seq, 1); self.assertEqual(q.evicted_stale, 1)

class Azimuth(unittest.TestCase):
    CHAIN = [azimuth.Profile("ultra", {}, frozenset({"rt"})),
             azimuth.Profile("balanced", {}, frozenset()),
             azimuth.Profile("safe", {}, frozenset())]
    def test_profile_fallback_visible(self):
        p, i = azimuth.resolve_profile(self.CHAIN, {"compute"})
        self.assertEqual((p.name, i), ("balanced", 1))
        with self.assertRaises(azimuth.AzimuthError):
            azimuth.resolve_profile([self.CHAIN[0]], set())
    def test_hitch_classifier_and_decision(self):
        smooth = azimuth.classify_hitches([16.7] * 100)
        self.assertEqual(smooth.classification, "smooth")
        hitchy = azimuth.classify_hitches([16.7] * 90 + [60.0] * 10)
        self.assertIn(hitchy.classification, ("hitchy", "severe"))
        d = azimuth.fallback_decision(self.CHAIN, 1, hitchy)
        self.assertTrue(d.recommend_fallback); self.assertEqual(d.to_profile, "safe")
        self.assertTrue(d.requires_confirmation)
        few = azimuth.classify_hitches([16.7, 500.0])
        self.assertEqual(few.classification, "insufficient_data")
        self.assertFalse(azimuth.fallback_decision(self.CHAIN, 1, few).recommend_fallback)

class Vodka(unittest.TestCase):
    def test_provenance_chain(self):
        a = vodka.Patch("a", "src", "dev", "h0", "h1")
        b = vodka.Patch("b", "src", "dev", "h1", "h2", depends_on=("a",), opt_in=True)
        self.assertEqual(vodka.verify_chain([b, a], initial_hash="h0"), ["a", "b"])
        with self.assertRaises(vodka.VodkaError):  # discontinuity
            vodka.verify_chain([vodka.Patch("c", "s", "d", "hx", "hy")], initial_hash="h0")
        with self.assertRaises(vodka.VodkaError):  # missing provenance
            vodka.Patch("d", "", "dev", "h0", "h1")
        cyc = [vodka.Patch("x", "s", "d", "h0", "h1", depends_on=("y",)),
               vodka.Patch("y", "s", "d", "h1", "h2", depends_on=("x",))]
        with self.assertRaises(vodka.VodkaError): vodka.verify_chain(cyc, initial_hash="h0")
    def test_mesh_pipeline_bounds(self):
        job = vodka.MeshJob("m", vertex_count=4, indices=(0, 1, 2, 0, 2, 2))
        for _ in range(4): job.advance()
        self.assertEqual(job.stage, "ready")
        self.assertEqual(vodka.mesh_stats(job)["degenerate_triangles"], 1)
        bad = vodka.MeshJob("bad", vertex_count=3, indices=(0, 1, 9))
        bad.advance(); bad.advance()  # extract -> decode -> convert
        with self.assertRaises(vodka.VodkaError): bad.advance()  # validate stage

def synthetic_pe() -> bytes:
    data = bytearray(0x400)
    data[0:2] = b"MZ"
    struct.pack_into("<I", data, 0x3C, 0x80)
    data[0x80:0x84] = b"PE\0\0"
    struct.pack_into("<HH", data, 0x84, 0x8664, 1)       # machine, 1 section
    struct.pack_into("<H", data, 0x84 + 16, 240)         # optional header size
    opt = 0x84 + 20
    struct.pack_into("<H", data, opt, 0x20B)             # PE32+
    struct.pack_into("<I", data, opt + 56, 0x2000)       # size of image
    struct.pack_into("<II", data, opt + 112 + 8, 0x1000, 40)  # import dir
    sec = opt + 240
    data[sec:sec+5] = b".text"
    struct.pack_into("<IIII", data, sec + 8, 0x100, 0x1000, 0x100, 0x300)
    return bytes(data)

class Scarlett(unittest.TestCase):
    def test_pe_bounds(self):
        pe = scarlett.parse_pe(synthetic_pe())
        self.assertEqual(pe.machine, 0x8664)
        self.assertEqual(scarlett.rva_to_offset(pe, 0x1010, 4), 0x310)
        with self.assertRaises(scarlett.ScarlettError): scarlett.rva_to_offset(pe, 0x9000)
        with self.assertRaises(scarlett.ScarlettError): scarlett.parse_pe(b"MZ" + b"\0" * 10)
        with self.assertRaises(scarlett.ScarlettError): scarlett.parse_pe(synthetic_pe()[:0x100])
        bad = bytearray(synthetic_pe()); struct.pack_into("<I", bad, 0x3C, 0xFFFFFFF0)
        with self.assertRaises(scarlett.ScarlettError): scarlett.parse_pe(bytes(bad))
    def test_api_registry(self):
        r = scarlett.ApiRegistry()
        r.register("kernel", "CreateFile", "implemented")
        r.register("kernel", "OddCall", "stub")
        r.register("gpu", "Present", "missing")
        self.assertEqual(r.status("kernel", "Unregistered"), "missing")
        cov = r.coverage("kernel")
        self.assertEqual((cov["total"], cov["implemented_pct"]), (2, 50.0))
        self.assertIn("kernel!OddCall:stub", r.gaps())
        with self.assertRaises(scarlett.ScarlettError):
            r.register("kernel", "CreateFile", "stub")

if __name__ == "__main__":
    unittest.main()
