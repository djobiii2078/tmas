#!/usr/bin/env python3
import csv
import sys
from pathlib import Path
import matplotlib.pyplot as plt

root = Path(sys.argv[1])
rows = list(csv.DictReader((root / "ablation-summary.csv").open(newline="")))
labels = [r["configuration"].replace("progressive-", "").replace("-", "\n") for r in rows]
values = [float(r["throughput_geomean_oracle_efficiency_pct"]) for r in rows]
fig, ax = plt.subplots(figsize=(7.1, 2.8), constrained_layout=True)
bars = ax.bar(range(len(rows)), values, color=["white", "#999999"] + ["#0072B2"] * max(0, len(rows)-2), edgecolor="black")
bars[0].set_hatch("///")
ax.axhline(100, color="black", linewidth=.8, linestyle="--")
ax.set_ylabel("Oracle efficiency (%)")
ax.set_xticks(range(len(rows)), labels, fontsize=8)
for suffix in ("pdf", "png"):
    fig.savefig(root / f"private-read-ablation.{suffix}", dpi=220)
