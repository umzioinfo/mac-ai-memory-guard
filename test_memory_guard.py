import io
import json
import subprocess
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import memory_guard as mg

SIZE = 16384
TOTAL = 64 * mg.GIB
BASIC = mg.Snapshot(TOTAL, SIZE, 20 * mg.GIB // SIZE, 20 * mg.GIB // SIZE, 1, 1, 0.3)
VM = f"Mach Virtual Memory Statistics: (page size of {SIZE} bytes)\nPages free: {BASIC.free_pages}.\nPages inactive: {BASIC.inactive_pages}.\n"


def mocked_query(pressure=(1, 1), vm=VM, size=SIZE, total=TOTAL):
    responses = iter([str(pressure[0]), str(total), str(size), vm, str(pressure[1])])
    def run(args, **kw):
        assert args[0] in (mg.SYSCTL, mg.VM_STAT)
        assert not kw.get("shell")
        assert kw["check"] and kw["timeout"] <= 2
        return subprocess.CompletedProcess(args, 0, stdout=next(responses), stderr="")
    return run


class Parsing(unittest.TestCase):
    def test_normal(self):
        self.assertEqual(mg.parse_vm_stat(VM, SIZE), (BASIC.free_pages, BASIC.inactive_pages))

    def test_page_size_mismatch(self):
        with self.assertRaises(mg.MeasurementError):
            mg.parse_vm_stat(VM, 4096)

    def test_missing_field(self):
        with self.assertRaises(mg.MeasurementError):
            mg.parse_vm_stat(VM.split("Pages inactive")[0], SIZE)

    def test_duplicate_field(self):
        with self.assertRaises(mg.MeasurementError):
            mg.parse_vm_stat(VM + "Pages free: 5.\n", SIZE)

    def test_negative_field(self):
        with self.assertRaises(mg.MeasurementError):
            mg.parse_vm_stat(VM.replace(str(BASIC.free_pages), "-2"), SIZE)

    def test_malformed_header(self):
        with self.assertRaises(mg.MeasurementError):
            mg.parse_vm_stat(VM.replace("bytes)", "bits)"), SIZE)


class Measurements(unittest.TestCase):
    def read(self, **kw):
        return mg.read_snapshot(run=mocked_query(**kw), system=lambda: "Darwin")

    def test_normal(self):
        snap = self.read()
        self.assertEqual(snap.total_bytes, TOTAL)
        self.assertEqual(snap.free_pages, BASIC.free_pages)

    def test_unsupported_no_commands(self):
        def forbidden(*args, **kw):
            self.fail("unsupported OS must not spawn commands")
        with self.assertRaisesRegex(mg.MeasurementError, "unsupported_os"):
            mg.read_snapshot(run=forbidden, system=lambda: "Linux")

    def test_unrecognized_pressure(self):
        with self.assertRaisesRegex(mg.MeasurementError, "unrecognized"):
            self.read(pressure=(1, 8))

    def test_invalid_page_size(self):
        with self.assertRaises(mg.MeasurementError):
            self.read(size=12345)

    def test_over_physical(self):
        with self.assertRaisesRegex(mg.MeasurementError, "exceed"):
            self.read(total=mg.GIB)

    def test_timeout(self):
        def slow(*args, **kw):
            raise subprocess.TimeoutExpired(args, 2)
        with self.assertRaisesRegex(mg.MeasurementError, "timeout"):
            mg.read_snapshot(run=slow, system=lambda: "Darwin")

    def test_missing_command(self):
        with patch("memory_guard.subprocess.run", side_effect=FileNotFoundError) as run:
            with self.assertRaises(mg.MeasurementError):
                mg.read_snapshot(run=run, system=lambda: "Darwin")

    def test_nonzero_command(self):
        def broken(*args, **kw):
            raise subprocess.CalledProcessError(1, args, stderr="private diagnostic")
        with self.assertRaisesRegex(mg.MeasurementError, "^command_unavailable_or_failed$"):
            mg.read_snapshot(run=broken, system=lambda: "Darwin")

    def test_deadline(self):
        times = iter([0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 11.0])
        with self.assertRaisesRegex(mg.MeasurementError, "deadline"):
            mg.read_snapshot(run=mocked_query(), clock=lambda: next(times), system=lambda: "Darwin")


class Decisions(unittest.TestCase):
    def test_pass_boundary(self):
        self.assertEqual(mg.evaluate(BASIC, 12, 8)["status"], "PASS_HEURISTIC")

    def test_free_only_default(self):
        self.assertEqual(mg.evaluate(BASIC, 13, 8)["status"], "BLOCK")

    def test_explicit_inactive_estimate(self):
        result = mg.evaluate(BASIC, 32, 8, True)
        self.assertEqual(result["status"], "PASS_HEURISTIC")
        self.assertEqual(result["policy"], "free_plus_inactive_estimate")

    def test_pressure_first(self):
        self.assertIn("memory_pressure_not_normal", mg.evaluate(replace(BASIC, pressure_before=2), 1, 0)["reasons"])

    def test_pressure_last(self):
        self.assertEqual(mg.evaluate(replace(BASIC, pressure_after=4), 1, 0)["status"], "BLOCK")

    def test_more_than_physical(self):
        self.assertIn("requirement_exceeds_physical_memory", mg.evaluate(BASIC, 64, 8)["reasons"])

    def test_all_reasons(self):
        self.assertEqual(len(mg.evaluate(replace(BASIC, pressure_after=4), 65, 8)["reasons"]), 3)

    def test_invalid_numbers(self):
        for budget, reserve in ((float("nan"), 0), (1, float("inf")), (-1, 0), (0, 0), (1, -1), (10**9, 0)):
            with self.subTest(budget=budget, reserve=reserve), self.assertRaises(ValueError):
                mg.evaluate(BASIC, budget, reserve)


class CLI(unittest.TestCase):
    def capture(self, args, reader):
        out = io.StringIO()
        exit_code = mg.main(args, snapshot_reader=reader, out=out)
        return exit_code, json.loads(out.getvalue())

    def test_pass_exit_and_no_launch_permission(self):
        code, result = self.capture(["--budget-gib", "12"], lambda: BASIC)
        self.assertEqual(code, 0)
        self.assertFalse(result["launch_authorized"])
        self.assertFalse(result["reuse_snapshot"])

    def test_block_exit(self):
        code, result = self.capture(["--budget-gib", "30"], lambda: BASIC)
        self.assertEqual((code, result["status"]), (2, "BLOCK"))

    def test_unknown_exit(self):
        def absent():
            raise mg.MeasurementError("unsupported_os")
        code, result = self.capture(["--budget-gib", "12"], absent)
        self.assertEqual((code, result["status"]), (3, "UNKNOWN"))

    def test_reserve_zero(self):
        code, result = self.capture(["--budget-gib", "20", "--reserve-gib", "0"], lambda: BASIC)
        self.assertEqual(code, 0)
        self.assertEqual(result["reserve_gib"], 0)

    def test_numeric_validation(self):
        for arg in ("NaN", "inf", "0", "-1", "999999999", "abc"):
            with self.subTest(arg=arg), patch("sys.stderr", io.StringIO()), self.assertRaises(SystemExit) as exc:
                mg.main(["--budget-gib", arg], snapshot_reader=lambda: self.fail("invalid inputs should not measure"))
            self.assertEqual(exc.exception.code, 64)

    def test_actual_process(self):
        if sys.platform == "darwin":
            self.skipTest("host memory readings are variable; exercise separately on a real Mac")
        p = subprocess.run([sys.executable, str(Path(mg.__file__)), "--budget-gib", "12"], capture_output=True, text=True)
        self.assertEqual(p.returncode, 3)
        self.assertEqual(json.loads(p.stdout)["reasons"], ["unsupported_os"])
        self.assertEqual(p.stderr, "")


if __name__ == "__main__":
    unittest.main()
