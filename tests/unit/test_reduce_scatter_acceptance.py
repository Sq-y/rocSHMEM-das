"""CPU-only tests for report validation; these do not test GPU correctness."""
import importlib.util
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "rs_acceptance", ROOT / "scripts/functional_tests/reduce_scatter_acceptance.py")
rs = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(rs)


def curve_text(interface="device", bw=90.0):
    start, stop, factor, timed = (0, 24, 256, 320) if interface == "device" else (2, 27, 16, 20)
    lines = ["# Volume (B) Msg Size (B) # of timed Msgs Latency (us) "
             "Bandwidth (GB/s) AlgBwAlignRccl (GB/s) BusBwAlignRccl (GB/s) Msg Rate (Msg/s)"]
    for p in range(start, stop):
        size = 2 ** p
        lines.append(f"{size*factor} {size} {timed} 100 123 {bw*16/15:.2f} {bw} 10000")
    return "\n".join(lines) + "\nRS_PERFORMANCE_COMPLETE\n"


class ParseTests(unittest.TestCase):
    def test_bus_column_not_raw_bandwidth(self):
        rows = rs.parse_curve(curve_text(), "device")
        self.assertEqual(rows[1048576]["bus_bw_gbs"], 90)

    def test_host_volume(self):
        rows = rs.parse_curve(curve_text("host"), "host")
        self.assertEqual(rows[67108864]["volume_bytes"], 1073741824)

    def test_incomplete_curve_rejected(self):
        lines = curve_text().splitlines()
        del lines[-2]
        with self.assertRaises(ValueError):
            rs.parse_curve("\n".join(lines), "device")

    def test_duplicate_size_rejected(self):
        text = curve_text()
        with self.assertRaises(ValueError):
            rs.parse_curve(text + text.splitlines()[5] + "\n", "device")

    def test_missing_completion_rejected(self):
        with self.assertRaises(ValueError):
            rs.parse_curve(curve_text().replace("RS_PERFORMANCE_COMPLETE", ""), "device")

    def test_diagnostic_marker_is_not_completion(self):
        with self.assertRaises(ValueError):
            rs.parse_curve(curve_text().replace("RS_PERFORMANCE_COMPLETE", "missing RS_PERFORMANCE_COMPLETE"), "device")

    def test_premature_marker_rejected(self):
        text = "RS_PERFORMANCE_COMPLETE\n" + curve_text().replace("RS_PERFORMANCE_COMPLETE", "")
        with self.assertRaises(ValueError):
            rs.parse_curve(text, "device")

    def test_reordered_columns_rejected(self):
        text = curve_text().replace("AlgBwAlignRccl", "TEMP").replace("BusBwAlignRccl", "AlgBwAlignRccl").replace("TEMP", "BusBwAlignRccl")
        with self.assertRaises(ValueError):
            rs.parse_curve(text, "device")

    def test_changed_workload_rejected(self):
        with self.assertRaises(ValueError):
            rs.parse_curve(curve_text().replace(" 320 ", " 160 "), "device")

    def test_nonfinite_rejected(self):
        with self.assertRaises(ValueError):
            rs.parse_curve(curve_text().replace(" 90.0 ", " nan "), "device")

    def test_wrong_volume_rejected(self):
        text = curve_text().replace("268435456 1048576", "134217728 1048576")
        with self.assertRaises(ValueError):
            rs.parse_curve(text, "device")


class AcceptanceTests(unittest.TestCase):
    def test_exact_88_is_allowed_and_each_point_required(self):
        curves = [rs.parse_curve(curve_text(bw=88), "device") for _ in range(10)]
        report = rs.summarize(curves, "device")
        self.assertTrue(report["device_bandwidth_targets_met"])
        for curve in curves:
            curve[2097152]["bus_bw_gbs"] = 87.99
        self.assertFalse(rs.summarize(curves, "device")["device_bandwidth_targets_met"])

    def test_no_five_percent_discount(self):
        curves = [rs.parse_curve(curve_text(bw=83.6), "device") for _ in range(10)]
        self.assertFalse(rs.summarize(curves, "device")["device_bandwidth_targets_met"])

    def test_512k_not_hard_target(self):
        curves = [rs.parse_curve(curve_text(), "device") for _ in range(10)]
        for curve in curves:
            curve[524288]["bus_bw_gbs"] = 40
        self.assertTrue(rs.summarize(curves, "device")["device_bandwidth_targets_met"])

    def test_single_fast_run_cannot_pass_median(self):
        curves = [rs.parse_curve(curve_text(bw=bw), "device") for bw in [80]*9 + [150]]
        self.assertFalse(rs.summarize(curves, "device")["device_bandwidth_targets_met"])

    def test_throughput_pass_is_not_overall_acceptance(self):
        report = rs.summarize([rs.parse_curve(curve_text(), "device")], "device")
        self.assertFalse(report["overall_accepted"])
        self.assertEqual(report["runs"], 1)

    def test_same_volume_mapping_does_not_extend_host_range(self):
        mapping = rs.same_volume_pairs()
        self.assertEqual(mapping[-1], {"host_message_bytes": 67108864,
                                      "device_message_bytes": 4194304,
                                      "volume_bytes": 1073741824})
        self.assertEqual(len(mapping), 4)


class CliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.log = self.folder / "run-performance.log"
        self.log.write_text(curve_text(), encoding="utf-8")
        (self.folder / "run.exit").write_text("0", encoding="utf-8")
        self.manifest = self.folder / "manifest.json"
        self.data = {"interface": "device", "historical_only": True, "runs": [
            {"log": self.log.name, "exit": "run.exit",
             "exit_sha256": hashlib.sha256((self.folder / "run.exit").read_bytes()).hexdigest(),
             "sha256": hashlib.sha256(self.log.read_bytes()).hexdigest()}]}
        self.output = self.folder / "report.json"

    def run_cli(self):
        self.manifest.write_text(json.dumps(self.data), encoding="utf-8")
        return subprocess.run([sys.executable, str(SPEC.origin), str(self.manifest),
                               "--output", str(self.output)], capture_output=True, text=True)

    def test_historical_provenance_survives(self):
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(self.output.read_text())
        self.assertTrue(report.get("historical_only", False))
        self.assertTrue(json.loads(result.stdout).get("historical_only", False))
        self.assertFalse(report["overall_accepted"])

    def test_output_cannot_destroy_input_log(self):
        original = self.log.read_bytes()
        self.output = self.log
        self.assertNotEqual(self.run_cli().returncode, 0)
        self.assertEqual(self.log.read_bytes(), original)

    def test_hash_mismatch_rejected(self):
        self.data["runs"][0]["sha256"] = "0" * 64
        self.assertNotEqual(self.run_cli().returncode, 0)
        self.assertFalse(self.output.exists())

    def test_failed_exit_rejected(self):
        (self.folder / "run.exit").write_text("134")
        self.assertNotEqual(self.run_cli().returncode, 0)
        self.assertFalse(self.output.exists())

    def test_repeated_log_rejected(self):
        self.data["runs"] *= 2
        self.assertNotEqual(self.run_cli().returncode, 0)
        self.assertFalse(self.output.exists())

    def test_hard_link_output_cannot_destroy_log(self):
        original = self.log.read_bytes()
        os.link(self.log, self.output)
        self.assertNotEqual(self.run_cli().returncode, 0)
        self.assertEqual(self.log.read_bytes(), original)

    def test_copied_log_is_not_another_sample(self):
        copy = self.folder / "copy.log"
        copy.write_bytes(self.log.read_bytes())
        (self.folder / "copy.exit").write_bytes((self.folder / "run.exit").read_bytes())
        self.data["runs"].append(dict(self.data["runs"][0], log=copy.name, exit="copy.exit"))
        self.assertNotEqual(self.run_cli().returncode, 0)
        self.assertFalse(self.output.exists())

    def test_status_modified_after_manifest_is_rejected(self):
        # The manifest captured a failed run, but someone replaced its status.
        self.data["runs"][0]["exit_sha256"] = hashlib.sha256(b"134").hexdigest()
        self.assertNotEqual(self.run_cli().returncode, 0)
        self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()
