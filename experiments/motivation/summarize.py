#!/usr/bin/env python3
"""Summarize workload CSVs and stock sched_migrate_task traces."""
import csv, glob, os, statistics, sys

root = sys.argv[1] if len(sys.argv) > 1 else "results"
print("run,samples,last_iterations,observed_cpu_changes,trace_migrations,median_sample_ns,p99_sample_ns")
for path in sorted(glob.glob(os.path.join(root, "*.workload.csv"))):
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        continue
    elapsed = [int(r["elapsed_ns"]) for r in rows]
    intervals = [b-a for a,b in zip(elapsed, elapsed[1:])]
    trace = path.replace(".workload.csv", ".trace.csv")
    trace_n = 0
    if os.path.exists(trace):
        with open(trace, errors="replace") as f:
            trace_n = sum(1 for line in f if line.rstrip().endswith(",migrate"))
    p99 = sorted(intervals)[min(len(intervals)-1, int(.99*len(intervals)))] if intervals else 0
    med = int(statistics.median(intervals)) if intervals else 0
    print(f"{os.path.basename(path)},{len(rows)},{rows[-1]['iterations']},"
          f"{rows[-1]['migrations']},{trace_n},{med},{p99}")

print("# This script does not label harmful/missed decisions.", file=sys.stderr)
print("# Join the proposed scam_decision tracepoint with paired forced stay/move runs for oracle labels.", file=sys.stderr)
