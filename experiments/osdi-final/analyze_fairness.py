#!/usr/bin/env python3
import csv
import statistics
import sys
from collections import defaultdict
from pathlib import Path

root = Path(sys.argv[1])
runs = list(csv.DictReader((root / "fairness-manifest.csv").open()))
records = []
for run in runs:
    threads = list(csv.DictReader((root / run["result_file"]).open()))
    ops = [float(row["ops"]) for row in threads]
    cpu_ns = [float(row["cpu_time_ns"]) for row in threads]
    total = sum(ops)
    jain = total * total / (len(ops) * sum(value * value for value in ops)) if total else 0
    seconds = float(run["seconds"])
    records.append({**run, "total_ops_per_sec": total / seconds,
                    "jain_ops": jain,
                    "min_to_mean_ops": min(ops) / statistics.mean(ops) if total else 0,
                    "pair_cpu_util_pct": sum(cpu_ns) / (seconds * 1e9 * 2) * 100,
                    "total_migrations": sum(int(row["migrations"]) for row in threads)})
with (root / "fairness-runs.csv").open("w", newline="") as handle:
    writer = csv.DictWriter(handle, fieldnames=records[0].keys())
    writer.writeheader(); writer.writerows(records)
groups = defaultdict(list)
for record in records:
    groups[(record["profile"], record["mode"], record["tasks"])].append(record)
off = {}
for (profile, mode, tasks), values in groups.items():
    if profile == "off":
        off[(mode, tasks)] = statistics.mean(float(value["total_ops_per_sec"]) for value in values)
summary = []
for (profile, mode, tasks), values in sorted(groups.items()):
    throughput = statistics.mean(float(value["total_ops_per_sec"]) for value in values)
    base = off.get((mode, tasks), float("nan"))
    summary.append(dict(profile=profile, mode=mode, tasks=tasks, runs=len(values),
                        mean_total_ops_per_sec=f"{throughput:.6f}",
                        throughput_ratio_vs_off=f"{throughput/base:.6f}" if base > 0 else "nan",
                        mean_jain_ops=f"{statistics.mean(float(v['jain_ops']) for v in values):.6f}",
                        mean_min_to_mean_ops=f"{statistics.mean(float(v['min_to_mean_ops']) for v in values):.6f}",
                        mean_pair_cpu_util_pct=f"{statistics.mean(float(v['pair_cpu_util_pct']) for v in values):.6f}",
                        mean_migrations=f"{statistics.mean(int(v['total_migrations']) for v in values):.6f}"))
with (root / "fairness-summary.csv").open("w", newline="") as handle:
    writer = csv.DictWriter(handle, fieldnames=summary[0].keys())
    writer.writeheader(); writer.writerows(summary)
print(f"wrote {root / 'fairness-summary.csv'}")
