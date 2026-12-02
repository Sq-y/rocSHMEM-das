#!/usr/bin/env python3
"""Validate fixed 16-PE RS curves and report bandwidth targets, never final acceptance.

Input logs must be successful, uninstrumented runs of the approved standard
149/505 commands. Companion .exit files and SHA256 hashes are required by CLI.
Resource-qualified ABBA selection, correctness and cliff diagnosis remain
separate evidence gates; this tool deliberately cannot certify them.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import statistics

TARGETS = (1048576, 2097152, 4194304, 8388608)
HEADER = ("# Volume (B) Msg Size (B) # of timed Msgs Latency (us) "
          "Bandwidth (GB/s) AlgBwAlignRccl (GB/s) BusBwAlignRccl (GB/s) Msg Rate (Msg/s)")


def parse_curve(text, interface):
    if interface not in ("device", "host"):
        raise ValueError("interface must be device or host")
    lines = text.splitlines()
    complete = [i for i, line in enumerate(lines) if line.strip() == "RS_PERFORMANCE_COMPLETE"]
    if len(complete) != 1:
        raise ValueError("expected exactly one successful run completion marker")
    headers = [i for i, line in enumerate(lines) if " ".join(line.split()) == HEADER]
    if len(headers) != 1 or headers[0] >= complete[0]:
        raise ValueError("missing/reordered standard header or premature completion")
    start, stop, factor, timed = (0, 24, 256, 320) if interface == "device" else (2, 27, 16, 20)
    expected = {2 ** p for p in range(start, stop)}
    rows = {}
    for index, line in enumerate(lines):
        if not re.match(r"^\s*\d+\s+\d+\s+\d+\s+", line):
            continue
        if not headers[0] < index < complete[0]:
            raise ValueError("measurement outside the completed sweep")
        values = line.split()
        if len(values) != 8:
            raise ValueError("malformed numeric row: " + line)
        volume, size, messages = map(int, values[:3])
        latency, raw_bw, alg_bw, bus_bw, rate = map(float, values[3:])
        if not all(math.isfinite(v) and v >= 0 for v in (latency, raw_bw, alg_bw, bus_bw, rate)):
            raise ValueError("nonfinite or negative measurement")
        if latency <= 0:
            raise ValueError("nonpositive latency")
        if size in rows:
            raise ValueError(f"duplicate message size {size}")
        if volume != size * factor or messages != timed:
            raise ValueError(f"workload differs from approved {interface} curve at {size}")
        # Both printed columns are rounded to two decimals.
        if abs(bus_bw - alg_bw * 15 / 16) > 0.011:
            raise ValueError(f"BusBwAlignRccl inconsistent with 16 PEs at {size}")
        rows[size] = {"volume_bytes": volume, "latency_us": latency,
                      "bus_bw_gbs": bus_bw}
    if set(rows) != expected:
        raise ValueError(f"incomplete/unexpected curve: missing={sorted(expected-set(rows))}, "
                         f"extra={sorted(set(rows)-expected)}")
    return rows


def summarize(curves, interface):
    if not curves:
        raise ValueError("no successful curves")
    if interface not in ("host", "device"):
        raise ValueError("unknown interface")
    if any(set(curve) != set(curves[0]) for curve in curves):
        raise ValueError("different message sets")
    points = []
    for size in sorted(curves[0]):
        bw = [curve[size]["bus_bw_gbs"] for curve in curves]
        latencies = [curve[size]["latency_us"] for curve in curves]
        point = {"message_bytes": size, "volume_bytes": curves[0][size]["volume_bytes"],
                 "valid_payload": size >= 4, "bus_bw_samples": bw,
                 "bus_bw_median": statistics.median(bw),
                 "bus_bw_min": min(bw), "bus_bw_max": max(bw),
                 "latency_us_samples": latencies,
                 "latency_us_median": statistics.median(latencies)}
        if interface == "device" and size in TARGETS:
            point["target_gbs"] = 88.0
            point["target_met"] = point["bus_bw_median"] >= 88.0
        points.append(point)
    targets = [point for point in points if "target_met" in point]
    return {"interface": interface, "runs": len(curves), "points": points,
            "device_bandwidth_targets_met": (len(targets) == 4 and all(p["target_met"] for p in targets))
                                             if interface == "device" else None,
            "overall_accepted": False,
            "remaining_evidence": ["5 chronological resource-qualified ABBA groups per interface",
                                   "same-build correctness and ISA validation",
                                   "small-message regression and reproducible cliff/long-tail review"],
            "same_volume_pairs": same_volume_pairs()}


def same_volume_pairs():
    return [{"host_message_bytes": size * 16, "device_message_bytes": size,
             "volume_bytes": size * 256} for size in (524288, 1048576, 2097152, 4194304)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path,
                        help="JSON: interface and runs [{log, exit, sha256, exit_sha256}], paths relative to manifest")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    protected = {args.manifest.resolve()}
    for entry in manifest["runs"]:
        protected.update((args.manifest.parent / entry[field]).resolve() for field in ("log", "exit"))
    if args.output.resolve() in protected:
        raise ValueError("output must not overwrite a manifest, log or exit status")
    curves, inputs, seen, digests, status_paths = [], [], set(), set(), set()
    for entry in manifest["runs"]:
        path = (args.manifest.parent / entry["log"]).resolve()
        if path in seen:
            raise ValueError("same log listed twice: " + str(path))
        seen.add(path)
        data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if digest != entry["sha256"]:
            raise ValueError("log hash mismatch: " + str(path))
        if digest in digests:
            raise ValueError("duplicate log content is not an independent sample")
        digests.add(digest)
        status_path = (args.manifest.parent / entry["exit"]).resolve()
        if status_path in status_paths:
            raise ValueError("exit status sidecar reused across runs")
        status_paths.add(status_path)
        status = status_path.read_bytes()
        status_digest = hashlib.sha256(status).hexdigest()
        if status_digest != entry["exit_sha256"]:
            raise ValueError("exit status hash mismatch: " + str(status_path))
        if status.decode("utf-8").strip() != "0":
            raise ValueError("unsuccessful run: " + str(path))
        curves.append(parse_curve(data.decode("utf-8"), manifest["interface"]))
        inputs.append({"log": str(path), "sha256": digest,
                       "exit": str(status_path), "exit_sha256": status_digest})
    report = summarize(curves, manifest["interface"])
    report["inputs"] = inputs
    report["historical_only"] = manifest.get("historical_only", False)
    report["qualification"] = "unqualified aggregate; selection and external evidence not certified"
    # Exclusive creation also protects hard links and preserves previous reports.
    with args.output.open("x", encoding="utf-8") as output:
        output.write(json.dumps(report, indent=2, allow_nan=False) + "\n")
    print(json.dumps({"runs": len(curves), "device_bandwidth_targets_met": report["device_bandwidth_targets_met"],
                      "historical_only": report["historical_only"],
                      "overall_accepted": False}))


if __name__ == "__main__":
    main()
