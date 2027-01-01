import json, struct, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from div4 import integration as ig, inventory, telemetry
from div4.phase1 import azimuth, ferrox, scarlett, vodka

SAMPLE = {"timestamp": 100.0, "voltage_v": 0.908, "vin_12v": 12.1,
          "iin_a_raw": 1.2, "iout_a_raw": 6.0, "pin_w_raw": 4.5,
          "pout_w_raw": 5.2, "vrm_temp_c": 27.0, "current_scale": 1.0}

FL_CPP = """
constexpr std::array<FeatureRow, 3> kFeatureTable{{
    {Feature::kTypedUavR32G32Uint, FeatureSupport::kTranslated, "rewrite"},
    {Feature::kMeshShaders, FeatureSupport::kUnsupported, "no"},
    {Feature::kWaveOps, FeatureSupport::kEmulated, "slow"},
}};
"""

class ChlIntegration(unittest.TestCase):
    def test_raw_default_unresolved_vrm_uncalibrated(self):
        r = ig.chl_report(SAMPLE, now=100.5)
        self.assertTrue(r["live"]); self.assertFalse(r["stale"])
        self.assertEqual(r["scale_status"], "unresolved_raw")
        self.assertIsNone(r["scaled"]["iout"])
        self.assertEqual(r["candidates"]["iout"], {"5.0": 30.0, "10.0": 60.0})
        self.assertEqual(r["raw"]["iout"], 6.0)
        # vendor 27 is raw, not degrees C, not stuck
        self.assertEqual(r["vrm_temp"], {"raw": 27.0, "decoded_c": None,
                                         "status": "uncalibrated", "stuck": False})
        self.assertIsNone(r["csv_row"]["pout_scaled"])
    def test_explicit_x10_and_x5_only(self):
        self.assertEqual(ig.chl_report(SAMPLE, now=100.5, explicit_scale=10.0)
                         ["scaled"]["pout"], 52.0)
        self.assertEqual(ig.chl_report(SAMPLE, now=100.5, explicit_scale=5.0)
                         ["scaled"]["pout"], 26.0)
        with self.assertRaises(Exception):
            ig.chl_report(SAMPLE, now=100.5, explicit_scale=7.0)
        with self.assertRaises(Exception):  # raw default 1.0 is not a scale pick
            ig.chl_report(SAMPLE, now=100.5, explicit_scale=1.0)
    def test_partial_and_stale_never_live(self):
        bad = dict(SAMPLE); bad["iout_a_raw"] = None
        with self.assertRaises(ig.IntegrationError): ig.chl_report(bad, now=100.5)
        r = ig.chl_report(SAMPLE, now=110.0)
        self.assertTrue(r["stale"]); self.assertFalse(r["live"])

class FerroxIntegration(unittest.TestCase):
    def test_table_parse_and_typed_uav_blocker(self):
        table = ig.ferrox_feature_table(FL_CPP)
        self.assertEqual(table["typed_uav_r32g32_uint"], "translated")
        self.assertEqual(table["mesh_shaders"], "unsupported")
        res = ig.ferrox_contract(FL_CPP)
        self.assertFalse(res.ok)
        self.assertEqual(res.missing, ("typed_uav_r32g32_uint",))
        res2 = ig.ferrox_contract(FL_CPP, allow_translated_fallback=True)
        self.assertTrue(res2.ok); self.assertFalse(res2.full)
        self.assertEqual(res2.via_fallback, (("typed_uav_r32g32_uint", "compute"),))
    def test_readonly_gate_and_write_faults(self):
        out = ig.ferrox_readonly_gate([ferrox.MmioAccess(0, 4, "read", 1)])
        self.assertEqual((out["state"], out["writes"]), ("ready_readonly", 0))
        with self.assertRaises(ferrox.FerroxError):
            ig.ferrox_readonly_gate([ferrox.MmioAccess(0, 4, "write", 1)])
    def test_not_fl_cpp_rejected(self):
        with self.assertRaises(ig.IntegrationError): ig.ferrox_feature_table("int main(){}")

class SplitFrameIntegration(unittest.TestCase):
    def test_strip_plan_even_seam_nv12(self):
        p = ig.splitframe_strip_plan(1280, 720, 0.25)
        self.assertEqual((p.strip_width, p.primary_width), (320, 960))
        self.assertEqual(p.strip_bytes_nv12, 320 * 720 * 3 // 2)
        with self.assertRaises(ig.IntegrationError): ig.splitframe_strip_plan(1280, 720, 0.99)
        with self.assertRaises(ig.IntegrationError): ig.splitframe_strip_plan(32, 720, 0.25)
    def test_frame_record_drift_and_telemetry(self):
        src = ("struct FrameRecord { int frameId; double e2eMs; double submitMs;"
               " double syncWaitMs; double transferMs; int alphaMismatches;"
               " int alphaChecked; size_t bytes; };")
        self.assertEqual(ig.splitframe_frame_record_fields(src)[0], "frameId")
        with self.assertRaises(ig.IntegrationError):
            ig.splitframe_frame_record_fields("struct FrameRecord { int frameId; };")
        recs = [{"frameId": i, "e2eMs": 16.7, "submitMs": 1, "syncWaitMs": 1,
                 "transferMs": 1, "alphaMismatches": 0, "alphaChecked": 100,
                 "bytes": 1000} for i in range(60)]
        s = ig.splitframe_telemetry_summary(recs)
        self.assertTrue(s["correct"]); self.assertTrue(s["private"])
        self.assertAlmostEqual(s["mean_fps_from_e2e"], 59.88, places=1)
        recs[3]["alphaMismatches"] = 2
        self.assertFalse(ig.splitframe_telemetry_summary(recs)["correct"])

class PinyonNfgAzimuth(unittest.TestCase):
    def test_rhi_evidence_contract(self):
        texts = {"rhi_d3d11_device.cpp":
                 "DXGI_SWAP_EFFECT_FLIP_DISCARD DXGI_FORMAT_R32G32_UINT "
                 "D3D11_BIND_UNORDERED_ACCESS ID3D11Texture2D"}
        res, ev = ig.pinyon_contract(texts)
        self.assertTrue(res.full); self.assertIn("typed_uav_r32g32_uint", ev)
        res2, _ = ig.pinyon_contract({"x.cpp": "DXGI_SWAP_EFFECT_FLIP_DISCARD"})
        self.assertFalse(res2.ok)
    def test_nfg_no_silent_cpu(self):
        sel = ig.nfg_select(["NPU", "CPU"], {"npu": 9.0, "cpu": 40.0})
        self.assertEqual(sel.device.kind, "npu"); self.assertFalse(sel.fallback_used)
        with self.assertRaises(Exception):
            ig.nfg_select(["CPU"], {"cpu": 10.0})
        sel2 = ig.nfg_select(["CPU"], {"cpu": 10.0}, allow_cpu_fallback=True)
        self.assertTrue(sel2.fallback_used)
        self.assertEqual(ig.nfg_flow_shape()["flow_width"], 320)
    def test_azimuth_never_auto_applies(self):
        chain = [azimuth.Profile("ultra", {}, frozenset({"rt"})),
                 azimuth.Profile("balanced", {}, frozenset()),
                 azimuth.Profile("safe", {}, frozenset())]
        d = ig.azimuth_decide(chain, {"compute"}, [16.7] * 90 + [60.0] * 10)
        self.assertEqual(d["profile"], "balanced")
        self.assertFalse(d["auto_applied"]); self.assertTrue(d["requires_confirmation"])

class VodkaScarlettInventory(unittest.TestCase):
    def test_opt_in_never_auto_enabled(self):
        a = vodka.Patch("a", "src", "dev", "h0", "h1")
        b = vodka.Patch("b", "src", "dev", "h1", "h2", depends_on=("a",), opt_in=True)
        plan = ig.vodka_apply_plan([a, b], initial_hash="h0")
        self.assertEqual(plan["order"], ["a"]); self.assertEqual(plan["skipped_opt_in"], ["b"])
        plan2 = ig.vodka_apply_plan([a, b], initial_hash="h0", enable_opt_in=("b",))
        self.assertEqual(plan2["order"], ["a", "b"])
    def test_scarlett_synthetic_pe(self):
        data = bytearray(0x400); data[0:2] = b"MZ"
        struct.pack_into("<I", data, 0x3C, 0x80); data[0x80:0x84] = b"PE\0\0"
        struct.pack_into("<HH", data, 0x84, 0x8664, 1)
        struct.pack_into("<H", data, 0x84 + 16, 240)
        opt = 0x84 + 20; struct.pack_into("<H", data, opt, 0x20B)
        struct.pack_into("<I", data, opt + 56, 0x2000)
        sec = opt + 240; data[sec:sec+5] = b".text"
        struct.pack_into("<IIII", data, sec + 8, 0x100, 0x1000, 0x100, 0x300)
        reg = scarlett.ApiRegistry(); reg.register("gpu", "Present", "missing")
        out = ig.scarlett_scan(bytes(data), reg)
        self.assertEqual(out["sections"], [".text"])
        self.assertEqual(out["gaps"], ["gpu!Present:missing"])
    def test_inventory_missing_and_present(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); (root / "chl8266mon").mkdir()
            (root / "chl8266mon" / "a.py").write_text("x=1\n")
            (root / "chl8266mon" / "b.exe").write_bytes(b"MZ")
            out = inventory.classify(root)
            self.assertTrue(out["chl8266mon"]["exists"])
            self.assertEqual(out["chl8266mon"]["source_files"], 1)
            self.assertFalse(out["azimuth"]["exists"])

class PrivateTelemetry(unittest.TestCase):
    def test_local_only_monotonic_no_secrets(self):
        with tempfile.TemporaryDirectory() as td:
            sink = telemetry.PrivateTelemetrySink(Path(td) / "telemetry-private")
            r0 = sink.emit("splitframe.frame", 1.0, {"frame": 0, "e2e_ms": 16.7})
            r1 = sink.emit("chl.sample", 2.0, {"iout_raw": 6.0, "scale_status": "unresolved_raw"})
            self.assertEqual((r0["seq"], r1["seq"]), (0, 1))
            self.assertTrue(all(r["private"] for r in sink.read_all()))
            with self.assertRaises(telemetry.TelemetryError):
                sink.emit("x", 3.0, {"api_token": "no"})
            with self.assertRaises(telemetry.TelemetryError):
                sink.emit("x", 3.0, {"url": "https://example.invalid"})
            with self.assertRaises(telemetry.TelemetryError):
                sink.emit("x", 0.5, {})
            # resume continues seq, never reuses
            sink2 = telemetry.PrivateTelemetrySink(Path(td) / "telemetry-private")
            self.assertEqual(sink2.emit("x", 4.0, {})["seq"], 2)
    def test_public_path_refused(self):
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(telemetry.TelemetryError):
                telemetry.PrivateTelemetrySink(Path(td) / "public")
            with self.assertRaises(telemetry.TelemetryError):
                telemetry.PrivateTelemetrySink("https://example.invalid/telemetry-private")

if __name__ == "__main__":
    unittest.main()
