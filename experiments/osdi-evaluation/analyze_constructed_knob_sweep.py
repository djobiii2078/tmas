#!/usr/bin/env python3
"""Aggregate independently validated constructed-oracle knob cells."""
import csv
import math
import sys
from pathlib import Path

if len(sys.argv) != 2:
    raise SystemExit(f"usage: {sys.argv[0]} RESULT_ROOT")
root = Path(sys.argv[1])

def read_kv(path):
    return dict(line.split("=", 1) for line in path.read_text().splitlines() if "=" in line)

rows = []
for summary_path in sorted(root.glob("recency-*_cache-nice-*/constructed-oracle-summary.csv")):
    meta = read_kv(summary_path.parent / "sweep-meta.txt")
    validation = list(csv.DictReader(open(summary_path.parent / "constructed-oracle-validation.csv", newline="")))
    if len(validation) != 2 or any(row["construction_valid"] != "1" for row in validation):
        raise SystemExit(f"invalid construction in {summary_path.parent}")
    for row in csv.DictReader(open(summary_path, newline="")):
        row.update(meta); rows.append(row)
if not rows:
    raise SystemExit(f"no completed knob cells below {root}")

with (root / "constructed-knob-summary.csv").open("w", newline="") as handle:
    writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
    writer.writeheader(); writer.writerows(rows)

overall = [row for row in rows if row["scenario"] == "all" and row["policy"] == "linux"]
overall.sort(key=lambda row: (-float(row["accuracy_pct"]), float(row["p95_regret_pct"])))
with (root / "constructed-knob-ranking.txt").open("w") as handle:
    for index, row in enumerate(overall, 1):
        handle.write(
            f'{index:2d}. recency={row["recency_label"]} ({row["recency_ns"]} ns), '
            f'cache_nice={row["cache_nice_label"]} ({row["cache_nice_tries"]}), '
            f'accuracy={float(row["accuracy_pct"]):.1f}%, '
            f'median/mean/p95 regret={float(row["median_regret_pct"]):.2f}/'
            f'{float(row["mean_regret_pct"]):.2f}/{float(row["p95_regret_pct"]):.2f}%\n')

try:
    import matplotlib.pyplot as plt
    import numpy as np
except ImportError:
    print(f"wrote {len(rows)} rows; matplotlib unavailable")
    raise SystemExit(0)
labels = [f'r={row["recency_label"]}\nn={row["cache_nice_label"]}' for row in overall]
x = np.arange(len(overall))
median = [float(row["median_regret_pct"]) for row in overall]
mean = [float(row["mean_regret_pct"]) for row in overall]
p95 = [float(row["p95_regret_pct"]) for row in overall]
fig, ax = plt.subplots(figsize=(7.1, 2.6), layout="constrained")
ax.plot(x, p95, color="#D55E00", marker="^", markersize=3, linewidth=.8, label="p95")
ax.plot(x, mean, color="#0072B2", marker="s", markersize=3, linewidth=.8, label="Mean")
ax.plot(x, median, color="#009E73", marker="o", markersize=3, linewidth=.8, label="Median")
ax.set_xticks(x, labels, rotation=45, ha="right", fontsize=6)
ax.set_ylabel("Oracle regret (%)"); ax.set_xlabel("Linux recency / cache-nice setting")
ax.grid(axis="y", color="#D9D9D9", linewidth=.5); ax.set_axisbelow(True)
ax.spines["top"].set_visible(False); ax.spines["right"].set_visible(False)
ax.legend(frameon=False, ncol=3, fontsize=7)
for ext in ("pdf", "png"):
    fig.savefig(root / f"constructed-knob-regret.{ext}", dpi=300, bbox_inches="tight")
plt.close(fig)
print(f"wrote {len(rows)} rows and constructed-knob-regret.pdf/png")
