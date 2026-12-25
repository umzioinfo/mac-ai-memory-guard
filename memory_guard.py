#!/usr/bin/env python3
"""Read-only macOS memory preflight; this is a heuristic, not a launch permit."""
import argparse
import datetime as dt
import json
import math
import os
import platform
import re
import subprocess
import sys
import time
from dataclasses import dataclass

VERSION = "0.1.0"
GIB = 2 ** 30
DEADLINE = 10.0
PRESSURE = {1: "normal", 2: "warning", 4: "critical"}
SYSCTL = "/usr/sbin/sysctl"
VM_STAT = "/usr/bin/vm_stat"
PRESSURE_KEY = "kern.memorystatus_vm_pressure_level"


class MeasurementError(Exception):
    """The snapshot is absent, malformed, or too old to use."""


@dataclass(frozen=True)
class Snapshot:
    total_bytes: int
    page_size: int
    free_pages: int
    inactive_pages: int
    pressure_before: int
    pressure_after: int
    elapsed_seconds: float


def _integer(raw, label):
    if not isinstance(raw, str) or not re.fullmatch(r"[0-9]{1,20}", raw.strip()):
        raise MeasurementError(f"invalid_{label}")
    return int(raw.strip())


def parse_vm_stat(raw, page_size):
    headers = re.findall(r"^Mach Virtual Memory Statistics:\s*\(page size of ([0-9]+) bytes\)\s*\.?\s*$", raw, re.M)
    if len(headers) != 1 or _integer(headers[0], "page_size") != page_size:
        raise MeasurementError("vm_stat_page_size_mismatch")
    counts = {}
    for key in ("free", "inactive"):
        matches = re.findall(rf"^\s*Pages {key}:\s*([0-9]+)\.?\s*$", raw, re.M)
        if len(matches) != 1:
            raise MeasurementError(f"missing_or_duplicate_{key}_pages")
        counts[key] = _integer(matches[0], key)
    return counts["free"], counts["inactive"]


def read_snapshot(run=subprocess.run, clock=time.monotonic, system=platform.system):
    if system() != "Darwin":
        raise MeasurementError("unsupported_os")
    start = clock()

    def query(*args):
        remaining = DEADLINE - (clock() - start)
        if remaining <= 0:
            raise MeasurementError("measurement_deadline")
        try:
            result = run(args, check=True, capture_output=True, text=True,
                         timeout=min(2.0, remaining),
                         env={"LC_ALL": "C", "PATH": "/usr/bin:/usr/sbin:/bin"})
        except subprocess.TimeoutExpired as exc:
            raise MeasurementError("command_timeout") from exc
        except (OSError, subprocess.SubprocessError, UnicodeError) as exc:
            raise MeasurementError("command_unavailable_or_failed") from exc
        return result.stdout

    before = _integer(query(SYSCTL, "-n", PRESSURE_KEY), "pressure")
    total = _integer(query(SYSCTL, "-n", "hw.memsize"), "physical_memory")
    size = _integer(query(SYSCTL, "-n", "hw.pagesize"), "page_size")
    if total < GIB or total > 2 ** 60 or size < 4096 or size > 65536 or size & (size - 1):
        raise MeasurementError("invalid_physical_memory_or_page_size")
    free, inactive = parse_vm_stat(query(VM_STAT), size)
    after = _integer(query(SYSCTL, "-n", PRESSURE_KEY), "pressure")
    elapsed = clock() - start
    if not math.isfinite(elapsed) or elapsed < 0 or elapsed > DEADLINE:
        raise MeasurementError("measurement_deadline")
    if before not in PRESSURE or after not in PRESSURE:
        raise MeasurementError("unrecognized_pressure_level")
    if (free + inactive) * size > total:
        raise MeasurementError("page_counts_exceed_physical_memory")
    return Snapshot(total, size, free, inactive, before, after, elapsed)


def evaluate(snapshot, budget_gib, reserve_gib, include_inactive=False):
    """Pure decision function. Budgets represent additional peak allocation."""
    if not math.isfinite(budget_gib) or not math.isfinite(reserve_gib) or budget_gib <= 0 or reserve_gib < 0 or budget_gib > 1048576 or reserve_gib > 1048576:
        raise ValueError("invalid_budget_or_reserve")
    free = snapshot.free_pages * snapshot.page_size
    inactive = snapshot.inactive_pages * snapshot.page_size
    considered = free + (inactive if include_inactive else 0)
    required = math.ceil((budget_gib + reserve_gib) * GIB)
    reasons = []
    if snapshot.pressure_before != 1 or snapshot.pressure_after != 1:
        reasons.append("memory_pressure_not_normal")
    if required > snapshot.total_bytes:
        reasons.append("requirement_exceeds_physical_memory")
    if considered < required:
        reasons.append("insufficient_estimated_headroom")
    return {
        "status": "BLOCK" if reasons else "PASS_HEURISTIC",
        "reasons": reasons,
        "policy": "free_plus_inactive_estimate" if include_inactive else "free_pages_only",
        "budget_gib": budget_gib,
        "reserve_gib": reserve_gib,
        "required_bytes": required,
        "physical_bytes": snapshot.total_bytes,
        "page_size_bytes": snapshot.page_size,
        "free_bytes": free,
        "inactive_bytes": inactive,
        "considered_bytes": considered,
        "pressure_before": PRESSURE[snapshot.pressure_before],
        "pressure_after": PRESSURE[snapshot.pressure_after],
        "sample_duration_seconds": round(snapshot.elapsed_seconds, 4),
    }


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(64, f"{self.prog}: {message}\n")


def bounded_number(value, *, positive):
    try:
        n = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a finite number in GiB") from exc
    if not math.isfinite(n) or n > 1048576 or n < 0 or (positive and n == 0):
        raise argparse.ArgumentTypeError("must be finite and in the allowed range")
    return n


def main(argv=None, snapshot_reader=read_snapshot, out=None):
    if out is None:
        out = sys.stdout
    parser = Parser(description=__doc__)
    parser.add_argument("--version", action="version", version=VERSION)
    parser.add_argument("--budget-gib", required=True, type=lambda s: bounded_number(s, positive=True),
                        help="additional peak workload memory, in GiB")
    parser.add_argument("--reserve-gib", default=8.0, type=lambda s: bounded_number(s, positive=False),
                        help="extra headroom, default 8 GiB; tune for workload")
    parser.add_argument("--include-inactive", action="store_true",
                        help="opt in to a less conservative free+inactive estimate")
    args = parser.parse_args(argv)
    try:
        reading = evaluate(snapshot_reader(), args.budget_gib, args.reserve_gib, args.include_inactive)
    except MeasurementError as exc:
        reading = {"status": "UNKNOWN", "reasons": [str(exc)],
                   "policy": "free_plus_inactive_estimate" if args.include_inactive else "free_pages_only",
                   "budget_gib": args.budget_gib, "reserve_gib": args.reserve_gib}
    reading.update({
        "schema_version": 1,
        "tool_version": VERSION,
        "reported_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "scope": "memory_snapshot_only",
        "launch_authorized": False,
        "reuse_snapshot": False,
    })
    print(json.dumps(reading, allow_nan=False, sort_keys=True), file=out)
    return {"PASS_HEURISTIC": 0, "BLOCK": 2, "UNKNOWN": 3}[reading["status"]]


if __name__ == "__main__":
    sys.exit(main())
