#!/usr/bin/env python3
import csv
import statistics
import sys
from collections import defaultdict
from pathlib import Path

root = Path(sys.argv[1])
manifest = list(csv.DictReader((root / "phase-manifest.csv").open()))
points = []
transitions = []
for run in manifest:
    rows = list(csv.DictReader((root / run["result_file"]).open()))
    by_phase = defaultdict(list)
    for row in rows:
        rate = float(row["ops"]) * 1e9 / float(row["elapsed_ns"])
        points.append({**run, "phase": row["phase"], "mode": row["mode"],
                       "window": row["window"], "ops_per_sec": rate,
                       "migrations": int(row["migrations"]),
                       "start_cpu": row["start_cpu"], "end_cpu": row["end_cpu"]})
        by_phase[int(row["phase"])].append((int(row["window"]), rate, int(row["migrations"]), row["mode"]))
    for phase, windows in sorted(by_phase.items()):
        if phase == 0:
            continue
        windows.sort()
        rates = [entry[1] for entry in windows]
        steady = statistics.median(rates[len(rates)//2:])
        threshold = 0.95 * steady
        recovery = next((window for window, rate, _, _ in windows if rate >= threshold), len(windows))
        transitions.append({**run, "phase": phase, "mode": windows[0][3],
                            "first_window_ratio": rates[0] / steady if steady else 0,
                            "recovery_window_95pct": recovery,
                            "steady_ops_per_sec": steady,
                            "phase_migrations": sum(entry[2] for entry in windows)})
with (root / "phase-points.csv").open("w", newline="") as handle:
    writer = csv.DictWriter(handle, fieldnames=points[0].keys())
    writer.writeheader(); writer.writerows(points)
with (root / "phase-transitions.csv").open("w", newline="") as handle:
    writer = csv.DictWriter(handle, fieldnames=transitions[0].keys())
    writer.writeheader(); writer.writerows(transitions)
groups = defaultdict(list)
for transition in transitions:
    groups[(transition["profile"], transition["sequence"], transition["mode"])].append(transition)
summary = []
for (profile, sequence, mode), values in sorted(groups.items()):
    ratios = sorted(float(value["first_window_ratio"]) for value in values)
    migrations = [int(value["phase_migrations"]) for value in values]
    recoveries = [int(value["recovery_window_95pct"]) for value in values]
    p05_index = max(0, int(0.05 * len(ratios)) - 1)
    summary.append(dict(profile=profile, sequence=sequence, mode=mode,
                        phase_samples=len(values),
                        median_first_window_ratio=f"{statistics.median(ratios):.6f}",
                        p05_first_window_ratio=f"{ratios[p05_index]:.6f}",
                        median_recovery_window_95pct=f"{statistics.median(recoveries):.6f}",
                        mean_migrations_per_phase=f"{statistics.mean(migrations):.6f}"))
with (root / "phase-summary.csv").open("w", newline="") as handle:
    writer = csv.DictWriter(handle, fieldnames=summary[0].keys())
    writer.writeheader(); writer.writerows(summary)
print(f"wrote {root / 'phase-summary.csv'}")
