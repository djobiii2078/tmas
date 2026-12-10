#!/usr/bin/env python3
"""Pair fixed-work stay/move trials without mixing workload time scales."""

import csv
import glob
import os
import re
import sys


root, out = sys.argv[1:3]
rows = []
for path in sorted(glob.glob(os.path.join(root, "*.csv"))):
    with open(path, newline="") as f:
        record = next(csv.DictReader(f))
    match = re.search(r"-r(\d+)\.csv$", path)
    if not match:
        raise SystemExit(f"cannot parse repetition from {path}")
    record["rep"] = int(match.group(1))
    rows.append(record)

keyed = {}
for record in rows:
    key = (
        record["mode"],
        record["placement"],
        int(record["workers"]),
        int(record["bytes"]),
        record["rep"],
    )
    if key in keyed:
        raise SystemExit(f"duplicate trial: {key}")
    keyed[key] = float(record["ns_per_op"])

workers_values = sorted({int(r["workers"]) for r in rows})
size_values = sorted({int(r["bytes"]) for r in rows})
rep_values = sorted({r["rep"] for r in rows})
samples = []
missing = []
for workers in workers_values:
    for size in size_values:
        for rep in rep_values:
            trial = {}
            for mode in ("hot", "compute"):
                for placement in ("stay", "move"):
                    key = (mode, placement, workers, size, rep)
                    if key not in keyed:
                        missing.append(key)
                    else:
                        trial[f"{mode}_{placement}_ns_op"] = keyed[key]
            if len(trial) != 4:
                continue
            hot_ratio = trial["hot_move_ns_op"] / trial["hot_stay_ns_op"]
            compute_ratio = trial["compute_move_ns_op"] / trial["compute_stay_ns_op"]
            samples.append(
                {
                    "workers": workers,
                    "bytes": size,
                    "rep": rep,
                    **trial,
                    "hot_move_over_stay": hot_ratio,
                    "compute_move_over_stay": compute_ratio,
                    # Retained as a scale-free diagnostic, not a causal cache residual.
                    "ratio_of_ratios": hot_ratio / compute_ratio,
                }
            )

if missing:
    preview = ", ".join(map(str, missing[:5]))
    raise SystemExit(f"{len(missing)} missing trial(s), including {preview}")
if not samples:
    raise SystemExit("no complete hot/compute stay/move pairs")

with open(out, "w", newline="") as f:
    writer = csv.DictWriter(f, fieldnames=samples[0].keys())
    writer.writeheader()
    writer.writerows(samples)
print(f"wrote {len(samples)} complete paired trials to {out}", file=sys.stderr)
