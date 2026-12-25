# Validation and limitations – v0.1.0

The utility reports a memory snapshot heuristic, not model fit, allocation, or a launch permit. All tests below were run without creating artificial memory pressure or launching models.

## Evidence (2026-12-25)

| Environment | Result |
| --- | --- |
| Linux, Python 3.12.16 | 29 offline tests passed; the actual CLI returned UNKNOWN on unsupported OS. |
| Apple Silicon Mac Studio, 96 GiB, macOS 27.2.1, Python 3.9.6 | 28 tests passed; one host-specific test intentionally skipped and exercised separately through the native CLI. |
| Native CLI, 12 GiB example budget + 8 GiB reserve | BLOCK (exit 2), insufficient free-page estimate; normal pressure. |
| Native CLI, impossible 1,048,576 GiB example budget | BLOCK (exit 2), exceeds physical memory; no allocation attempted. |
| Native CLI, 1 GiB budget + 1 GiB reserve | PASS_HEURISTIC (exit 0); no launch authorization or allocation. |
| Native CLI, NaN budget | Rejected (exit 64). |

Physical memory, page size and pressure readings were cross-checked against independent read-only macOS commands. The data are one machine and time, not a model benchmark. The examples are arithmetic-only budgets, not measured memory requirements of specific models.

## Reproduce safely

1. Run `python3 -m unittest discover -s tests -v`.
2. Run `python3 memory_guard.py --budget-gib 12` and record the JSON and exit status; do not assume PASS.
3. Run `python3 memory_guard.py --budget-gib 1048576`; expect BLOCK or UNKNOWN, never PASS. This does not allocate memory.
4. Check `vm_stat` and Activity Monitor separately, and record OS/Python version and pressure. Do not start a heavy task merely to test.

## Limits

- No live model fit, GPU utilization, throughput, predictive accuracy, Intel Mac or other macOS version claims.
- Default free-page policy is conservative; inactive pages are optionally counted but not necessarily immediately reclaimable.
- A snapshot may become stale as other workloads run. An unknown pressure sysctl fails closed; the tool never authorizes or initiates a launch.
- Tested source files are unchanged from the private candidate; the release documentation summarizes verified tests without distributing private project files, original local scripts, or device-specific identifiers.
