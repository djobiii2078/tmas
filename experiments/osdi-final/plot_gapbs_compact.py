#!/usr/bin/env python3
"""Compact GAPBS overview from the provisional application matrix."""

import csv
import math
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np


HERE = Path(__file__).resolve().parent
source = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "application_detail_existing.csv"
output = (Path(sys.argv[2]) if len(sys.argv) > 2 else
          HERE.parent.parent / "figures" / "application-gapbs-compact.pdf")
rows = list(csv.DictReader(source.open(newline="")))


def geomean(values):
    values = list(values)
    return math.exp(sum(math.log(value) for value in values) / len(values))


workloads = (("gapbs-bfs", "BFS"), ("gapbs-pr", "PageRank"))
policies = (("nopin", "No pin"), ("pin", "Pin"), ("tmas", "TMAS"))
styles = {
    "nopin": dict(facecolor="white", edgecolor="black", hatch=""),
    "pin": dict(facecolor="0.72", edgecolor="black", hatch="///"),
    "tmas": dict(facecolor="0.18", edgecolor="black", hatch=""),
}

plt.rcParams.update({
    "font.family": "sans-serif",
    "font.sans-serif": ["Helvetica", "Arial", "DejaVu Sans"],
    "font.size": 7.0,
    "axes.labelsize": 7.0,
    "xtick.labelsize": 7.0,
    "ytick.labelsize": 6.5,
    "legend.fontsize": 6.8,
    "pdf.fonttype": 42,
    "ps.fonttype": 42,
})

x = np.arange(len(workloads))
width = 0.24
fig, axis = plt.subplots(figsize=(3.35, 1.55), layout="constrained")
values = {}
for policy_index, (policy, label) in enumerate(policies):
    heights = []
    for workload, _ in workloads:
        samples = [float(row["value"]) for row in rows
                   if row["architecture"] == "arm"
                   and row["workload"] == workload
                   and row["configuration"] == policy]
        if not samples:
            raise SystemExit(f"missing Arm {workload}/{policy} samples")
        value = geomean(samples)
        values[(workload, policy)] = value
        heights.append(value)
    axis.bar(x + (policy_index - 1) * width, heights, width=width,
             label=label, linewidth=0.65, **styles[policy])

for index, (workload, _) in enumerate(workloads):
    fixed = (values[(workload, "nopin")], values[(workload, "pin")])
    best, worst = min(fixed), max(fixed)
    tmas = values[(workload, "tmas")]
    axis.text(index, max(worst, tmas) * 1.10,
              f"vs best {100 * (tmas / best - 1):+.1f}%\n"
              f"vs worst {100 * (tmas / worst - 1):+.1f}%",
              ha="center", va="bottom", fontsize=5.8, linespacing=1.0)

axis.set_yscale("log")
axis.set_xticks(x, [label for _, label in workloads])
axis.set_ylabel("Execution time (ms)\nlower is better")
axis.grid(axis="y", color="0.88", linewidth=0.45)
axis.set_axisbelow(True)
axis.spines["top"].set_visible(False)
axis.spines["right"].set_visible(False)
axis.legend(frameon=False, ncol=3, loc="upper center",
            bbox_to_anchor=(0.5, -0.18), columnspacing=1.1)

output.parent.mkdir(parents=True, exist_ok=True)
fig.savefig(output, bbox_inches="tight")
fig.savefig(output.with_suffix(".png"), dpi=300, bbox_inches="tight")
plt.close(fig)
print(f"wrote {output} and {output.with_suffix('.png')}")
