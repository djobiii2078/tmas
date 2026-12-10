#!/usr/bin/env python3
import csv
import math
import random
import statistics
import sys
import zlib
from collections import defaultdict
from pathlib import Path


root = Path(sys.argv[1])
rows = list(csv.DictReader((root / "micro-trials.csv").open(newline="")))
expanded = []
for row in rows:
    profile = row["tmas_profile"]
    if profile == "off":
        configs = (("pin", "stay_ops_s"), ("linux", "policy_ops_s"))
    else:
        configs = ((profile, "policy_ops_s"),)
    oracle = max(float(row["stay_ops_s"]), float(row["move_ops_s"]))
    for label, field in configs:
        throughput = float(row[field])
        if label == "pin":
            harmful_move = 0
            missed_move = int(row["oracle_action"] == "move")
        else:
            harmful_move = int(row["harmful_move"])
            missed_move = int(row["missed_move"])
        expanded.append({**row, "configuration": label,
                         "selected_throughput_ops_s": throughput,
                         "oracle_throughput_ops_s": oracle,
                         "oracle_efficiency_ratio": throughput / oracle if oracle else math.nan,
                         "regret_pct": max(0.0, 100.0 * (oracle - throughput) / oracle) if oracle else math.nan,
                         "configuration_harmful_move": harmful_move,
                         "configuration_missed_move": missed_move})

fields = list(expanded[0]) if expanded else []
with (root / "ablation-trials.csv").open("w", newline="") as handle:
    writer = csv.DictWriter(handle, fieldnames=fields); writer.writeheader(); writer.writerows(expanded)

groups = defaultdict(list)
for row in expanded:
    groups[row["configuration"]].append(row)
summary = []
for label, group in groups.items():
    efficiency = [float(r["oracle_efficiency_ratio"]) for r in group]
    geomean = math.exp(statistics.fmean(math.log(v) for v in efficiency if v > 0))
    rng = random.Random(zlib.crc32(label.encode())); boot = []
    if len(efficiency) > 1:
        for _ in range(2000):
            draw = [efficiency[rng.randrange(len(efficiency))] for _ in efficiency]
            boot.append(100 * math.exp(statistics.fmean(math.log(v) for v in draw if v > 0)))
        boot.sort(); ci_low, ci_high = boot[int(.025*len(boot))], boot[int(.975*len(boot))]
    else: ci_low = ci_high = math.nan
    summary.append({"configuration": label, "trials": len(group),
                    "throughput_geomean_oracle_efficiency_pct": 100.0 * geomean,
                    "throughput_efficiency_ci_low_pct": ci_low,
                    "throughput_efficiency_ci_high_pct": ci_high,
                    "mean_regret_pct": statistics.fmean(float(r["regret_pct"]) for r in group),
                    "median_regret_pct": statistics.median(float(r["regret_pct"]) for r in group),
                    "harmful_moves": sum(int(r["configuration_harmful_move"]) for r in group),
                    "missed_beneficial_moves": sum(int(r["configuration_missed_move"]) for r in group),
                    "candidates": sum(int(r["candidates"]) for r in group if label != "pin"),
                    "accepted": sum(int(r["accepted"]) for r in group if label != "pin"),
                    "blocked": sum(int(r["blocked"]) for r in group if label != "pin")})
order = {name: index for index, name in enumerate([
    "pin", "linux", "progressive-0-full", "progressive-1-no-memory",
    "progressive-2-no-memory-no-coherence", "progressive-3-no-memory-no-cache",
    "progressive-4-benefit-only"])}
summary.sort(key=lambda r: order.get(r["configuration"], 999))
summary_fields = list(summary[0]) if summary else ["configuration"]
with (root / "ablation-summary.csv").open("w", newline="") as handle:
    writer = csv.DictWriter(handle, fieldnames=summary_fields); writer.writeheader(); writer.writerows(summary)
print(f"wrote {len(expanded)} ablation observations and {len(summary)} summaries")
