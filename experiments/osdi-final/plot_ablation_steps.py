#!/usr/bin/env python3
"""Plot ablation efficiency and label every configuration relative to Linux."""

import csv
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np


source = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("results/final-ablation-private/ablation-summary.csv")
output = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("figures/private-read-ablation.pdf")
rows = list(csv.DictReader(source.open(newline="")))
order = [
    ("pin", "Pin"),
    ("linux", "Linux"),
    ("progressive-0-full", "Full\nTMAS"),
    ("progressive-1-no-memory", "$-$ memory"),
    ("progressive-2-no-memory-no-coherence", "$-$ memory,\ncoherence"),
    ("progressive-3-no-memory-no-cache", "$-$ memory,\nall cache"),
    ("progressive-4-benefit-only", "Benefit\nonly"),
]
lookup = {row["configuration"]: row for row in rows}
linux = float(lookup["linux"]["throughput_geomean_oracle_efficiency_pct"])

values, low, high, labels = [], [], [], []
for key, label in order:
    row = lookup[key]
    value = float(row["throughput_geomean_oracle_efficiency_pct"])
    values.append(value)
    low.append(float(row["throughput_efficiency_ci_low_pct"]))
    high.append(float(row["throughput_efficiency_ci_high_pct"]))
    labels.append(label)

plt.rcParams.update({
    "font.family": "sans-serif",
    "font.sans-serif": ["Helvetica", "Arial", "DejaVu Sans"],
    "font.size": 7.2,
    "pdf.fonttype": 42,
    "ps.fonttype": 42,
})
fig, axis = plt.subplots(figsize=(7.05, 2.15))
x = np.arange(len(values))
yerr = np.array([np.array(values) - np.array(low), np.array(high) - np.array(values)])
colors = ["white", "0.82", "0.18", "0.48", "0.62", "0.72", "0.88"]
bars = axis.bar(x, values, width=0.67, color=colors, edgecolor="black", linewidth=0.75,
                yerr=yerr, error_kw=dict(ecolor="black", lw=0.7, capsize=2, capthick=0.7))
for bar, value in zip(bars, values):
    delta = 100.0 * (value / linux - 1.0)
    axis.text(bar.get_x() + bar.get_width()/2, value + 3.2,
              f"{delta:+.2f}%", ha="center", va="bottom", fontsize=6.6,
              fontweight="bold")
axis.axhline(linux, color="0.15", linewidth=0.8, linestyle=(0, (3, 2)),
             label="Linux")
axis.set_xticks(x, labels)
axis.set_ylabel("Oracle efficiency (%)")
axis.set_ylim(75, 96)
axis.set_yticks([75, 80, 85, 90, 95])
axis.grid(axis="y", color="0.88", linewidth=0.5, zorder=0)
axis.spines["top"].set_visible(False)
axis.spines["right"].set_visible(False)
axis.text(0.995, 0.02, "Labels: change relative to Linux",
          transform=axis.transAxes, ha="right", va="bottom", fontsize=6.5,
          color="0.25")
fig.tight_layout(pad=0.5)
output.parent.mkdir(parents=True, exist_ok=True)
fig.savefig(output, bbox_inches="tight")
fig.savefig(output.with_suffix(".png"), dpi=300, bbox_inches="tight")
print(f"wrote {output}")
