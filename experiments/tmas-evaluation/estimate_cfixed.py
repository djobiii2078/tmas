#!/usr/bin/env python3
"""Estimate a conservative migration handoff floor from natural migrations."""
import csv, math, os, statistics, sys

source, output = sys.argv[1:]
values = sorted(int(row["migration_to_run_ns"]) for row in csv.DictReader(open(source))
                if int(row["migration_to_run_ns"]) >= 0)
if len(values) < 10:
    raise SystemExit(f"need at least 10 natural migrations, found {len(values)}")

def quantile(q):
    position = (len(values) - 1) * q
    lo, hi = math.floor(position), math.ceil(position)
    return round(values[lo] + (values[hi] - values[lo]) * (position - lo))

# The lower decile approximates the uncontended handoff floor while avoiding a
# single minimum/outlier. The cap catches broken traces or queueing-dominated runs.
estimate = quantile(.10)
if not 500 <= estimate <= 1_000_000:
    raise SystemExit(f"implausible C_fixed estimate {estimate} ns; inspect the trace")
os.makedirs(output, exist_ok=True)
with open(os.path.join(output, "cfixed-ns.txt"), "w") as stream:
    stream.write(f"{estimate}\n")
with open(os.path.join(output, "cfixed-calibration.csv"), "w", newline="") as stream:
    writer = csv.DictWriter(stream, fieldnames=["samples", "min_ns", "p10_ns",
                                                 "median_ns", "p95_ns", "max_ns"])
    writer.writeheader()
    writer.writerow({"samples": len(values), "min_ns": values[0],
                     "p10_ns": estimate, "median_ns": statistics.median(values),
                     "p95_ns": quantile(.95), "max_ns": values[-1]})
