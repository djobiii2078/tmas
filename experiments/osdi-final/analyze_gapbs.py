#!/usr/bin/env python3
"""Parse GAPBS runtime and TMAS decision counts."""
import csv
import os
import re
import statistics
import sys
from collections import defaultdict
from pathlib import Path


root = Path(sys.argv[1])


def benchmark_seconds(path):
    text = Path(path).read_text(errors="replace")
    average = [float(x) for x in re.findall(r"Average Time:\s*([0-9.eE+-]+)", text)]
    if average:
        return average[-1]
    trials = [float(x) for x in re.findall(r"Trial Time:\s*([0-9.eE+-]+)", text)]
    return statistics.fmean(trials) if trials else None


def decisions(path):
    values = dict(candidates=0, accepted=0, blocked=0, memoized=0, actual_migrations=0)
    if not path or not os.path.isfile(path):
        return values
    for row in csv.DictReader(open(path, newline="")):
        if row["kind"] == "migration":
            values["actual_migrations"] += 1
        elif row["kind"] == "candidate":
            values["candidates"] += 1
            values["blocked"] += int(row["block"])
            values["memoized"] += int(row["memoized"])
    values["accepted"] = values["candidates"] - values["blocked"]
    return values


rows = []
for row in csv.DictReader((root / "gapbs-manifest.csv").open(newline="")):
    measured = benchmark_seconds(root / row["stdout_file"])
    rows.append({**row, "benchmark_seconds": "" if measured is None else measured,
                 "iterations_per_second": "" if not measured else 1.0 / measured,
                 **decisions(root / row["decision_csv"])})

fields = list(rows[0]) if rows else []
with (root / "gapbs-trials.csv").open("w", newline="") as handle:
    writer = csv.DictWriter(handle, fieldnames=fields)
    writer.writeheader(); writer.writerows(rows)

keys = ["scheduler", "cas", "tmas_profile", "kernel", "background_load_pct"]
groups = defaultdict(list)
for row in rows:
    groups[tuple(row[k] for k in keys)].append(row)
summary = []
for key, group in sorted(groups.items()):
    times = [float(r["benchmark_seconds"]) for r in group if r["benchmark_seconds"] != ""]
    summary.append({**dict(zip(keys, key)), "trials": len(group),
                    "valid_trials": len(times),
                    "median_benchmark_seconds": statistics.median(times) if times else "",
                    "p95_benchmark_seconds": sorted(times)[max(0, int(0.95 * len(times)) - 1)] if times else "",
                    "candidates": sum(int(r["candidates"]) for r in group),
                    "accepted": sum(int(r["accepted"]) for r in group),
                    "blocked": sum(int(r["blocked"]) for r in group),
                    "memoized": sum(int(r["memoized"]) for r in group),
                    "actual_migrations": sum(int(r["actual_migrations"]) for r in group)})
summary_fields = list(summary[0]) if summary else keys
with (root / "gapbs-summary.csv").open("w", newline="") as handle:
    writer = csv.DictWriter(handle, fieldnames=summary_fields)
    writer.writeheader(); writer.writerows(summary)
print(f"wrote {len(rows)} GAPBS trials and {len(summary)} summaries")
