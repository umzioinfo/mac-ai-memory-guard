# Mac AI Memory Guard

**v0.1.0 — tested on an Apple Silicon Mac Studio; see validation limits below.**

A small, dependency-free Python command-line utility that makes a conservative memory decision immediately before a resource-heavy local AI task. It reads macOS memory pressure and page counts. It does **not** start or stop models, reserve memory, allocate test blocks, purge caches, change settings, or access the network.

## Quick start

Requirements: a Mac with Python 3.9 or later and the built-in `sysctl` and `vm_stat` commands. Intended for Apple Silicon; tested on macOS 27.2.1 using Python 3.9.6. Intel and other macOS versions are not yet verified.

```bash
python3 memory_guard.py --budget-gib 28 --reserve-gib 8
```

Set the budget to the **additional peak memory demand** of your workload (including context, temporary buffers and parallelism). Do not use the model file size alone. The examples below are illustrative and are not measurements of a specific model. Inputs use GiB, not decimal GB.

Output is a single JSON record. Its status and process exit code are intended for wrappers such as a local model dispatcher, n8n command runner or agent framework.

| Exit code | Status | Meaning |
|---:|---|---|
| 0 | PASS_HEURISTIC | Both pressure samples were normal; the selected page-count heuristic meets budget + reserve. Not a guarantee. |
| 2 | BLOCK | Pressure was not normal, or the estimated headroom/physical memory was insufficient. |
| 3 | UNKNOWN | Unsupported operating system, missing or malformed readings, timeout or unknown pressure value. |
| 64 | — | Invalid command-line usage; no measurement attempted. |

By default, only free pages count. This deliberately conservative policy can block tasks that macOS could accommodate by reclaiming caches. If you have tested your own workload and accept that uncertainty, opt in to counting inactive pages:

```bash
python3 memory_guard.py --budget-gib 28 --reserve-gib 8 --include-inactive
```

Inactive pages are not necessarily instantly reclaimable, and this estimate does not include every kind of reclaimable memory. The default 8 GiB reserve is a starting policy, not a measured universal requirement. There is no built-in model-specific sizing table.

## Safety and integration

- Fixed, read-only system queries with per-command timeout, total measurement deadline, two pressure samples, page-size cross-check and a physical-memory sanity check.
- No dependencies outside Python standard library or macOS built-in measurement commands.
- No writes, telemetry or raw subprocess diagnostics. The caller decides whether to redirect output to a file.
- Every run takes a new snapshot. Do not cache a PASS or interpret it as a reservation. The JSON explicitly reports `launch_authorized: false` and `reuse_snapshot: false`.
- Treat BLOCK, UNKNOWN, invalid output and unexpected exit codes as a reason not to launch. A PASS is only one prerequisite; check workload-specific limits, actual GPU allocation, existing model residency, concurrency and any required approvals separately.
- All snapshots can race with concurrent workloads. Recheck immediately before a real launch and monitor memory during execution. This utility is not a production scheduler or substitute for macOS memory management.
- The pressure sysctl is a platform-dependent implementation detail. If unavailable, the tool returns UNKNOWN rather than guessing; do not change the system to make it work.

## Offline tests

```bash
python3 -m unittest discover -s tests -v
```

The test suite uses simulated macOS command output, exercises failure/timeout paths and checks the public CLI on Linux. It does not create memory pressure or run a model. A separate native smoke test on an Apple Silicon Mac Studio exercised PASS_HEURISTIC, BLOCK and invalid input without allocating workload memory. See [VALIDATION.md](VALIDATION.md).

## Why this design?

Apple's Activity Monitor memory pressure considers free memory, swap, wired and cached pages, rather than a single RAM number. Our threshold is an intentionally limited, transparent heuristic, not the Activity Monitor calculation. The pressure values are based on XNU's dispatch-pressure mapping; the sysctl is not a promised stable public interface.

Sources:
- [Apple: View memory usage in Activity Monitor](https://support.apple.com/guide/activity-monitor/view-memory-usage-actmntr1004/mac)
- [Apple: Virtual memory statistics / vm_stat](https://developer.apple.com/library/archive/documentation/Performance/Conceptual/ManagingMemory/Articles/VMPages.html)
- [Apple XNU: pressure sysctl implementation](https://github.com/apple-oss-distributions/xnu/blob/main/bsd/kern/kern_memorystatus_notify.c)

## License

MIT. See [LICENSE](LICENSE). This is a standalone implementation with no dependency on another local AI project or model runtime.

[Deutsche Anleitung](README.de.md) · [Validation and limitations](VALIDATION.md)
