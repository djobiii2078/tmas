#!/usr/bin/env python3
"""Plot overall default Linux, best observed Linux knob pair, and TMAS."""
import csv
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

if len(sys.argv) != 2:
    raise SystemExit(f"usage: {sys.argv[0]} RESULT_ROOT")
root = Path(sys.argv[1])
with (root / "policy-summary.csv").open(newline="") as handle:
    rows = [row for row in csv.DictReader(handle)
            if row["mode"] == "all" and row["load_pair"] == "all"]
linux = [row for row in rows if row["policy"] == "linux"]
tmas = [row for row in rows if row["policy"] == "tmas"]
if not tmas:
    print("note: no TMAS block; linux-vs-tmas plot omitted", file=sys.stderr)
    raise SystemExit(0)
default = next((row for row in linux if row["recency_label"] == "default"
                and row["cache_nice_label"] in ("default", "topology-default")), None)
if default is None:
    raise SystemExit("missing native/default Linux summary")
best = max(linux, key=lambda row: (float(row["balanced_accuracy_pct"]),
                                   -float(row["p95_regret_pct"])))
selected = [default, best, tmas[0]]
best_recency = (f'{best["recency_label"]} ns' if best["recency_label"] != "default"
                else f'default ({best["recency_ns"]} ns)')
labels = ["Linux\ndefault",
          f'Linux best observed\n{best_recency} / nice={best["cache_nice_label"]}',
          "TMAS"]
colors = ["#777777", "#56B4E9", "#009E73"]
metrics = [
    ("balanced_accuracy_pct", "(a) Balanced accuracy", "Accuracy (%)", True),
    ("p95_regret_pct", "(b) Tail regret", "p95 regret (%)", False),
    ("oracle_efficiency_geomean_pct", "(c) Oracle efficiency", "Efficiency (%)", True),
]
fig, axes = plt.subplots(1, 3, figsize=(7.1, 2.55), layout="constrained")
x = np.arange(3)
for axis, (field, title, ylabel, _higher) in zip(axes, metrics):
    values = [float(row[field]) for row in selected]
    bars = axis.bar(x, values, color=colors, edgecolor="#333333", linewidth=0.45)
    axis.bar_label(bars, labels=[f"{value:.1f}" for value in values], fontsize=7, padding=2)
    axis.set_title(title, fontsize=9, fontweight="bold")
    axis.set_ylabel(ylabel, fontsize=8)
    axis.set_xticks(x, labels, fontsize=6.5)
    low, high = min(values), max(values)
    pad = max(1.0, (high-low)*0.35)
    axis.set_ylim(max(0.0, low-pad), high+pad*1.35)
    axis.grid(axis="y", color="#D9D9D9", linewidth=0.5)
    axis.set_axisbelow(True)
    axis.spines["top"].set_visible(False); axis.spines["right"].set_visible(False)
fig.text(0.5, -0.02,
         "Best observed Linux is selected on this matrix and is not a held-out tuned baseline.",
         ha="center", fontsize=7, color="#444444")
for extension in ("pdf", "png"):
    fig.savefig(root / f"linux-vs-tmas.{extension}", dpi=300, bbox_inches="tight")
plt.close(fig)
print(f"wrote {root / 'linux-vs-tmas.pdf'} and .png")

paired_path = root / "linux-vs-tmas-paired-summary.csv"
with paired_path.open(newline="") as handle:
    paired = [row for row in csv.DictReader(handle)
              if row["load_pair"] == "all"]
paired.sort(key=lambda row: (row["mode"] != "all", row["mode"]))
names = ["Overall" if row["mode"] == "all"
         else row["mode"].replace("-", " ") for row in paired]
values = np.array([float(row["tmas_over_linux_delta_pct"]) for row in paired])
low = np.array([float(row["delta_ci_low_pct"]) for row in paired])
high = np.array([float(row["delta_ci_high_pct"]) for row in paired])
errors = np.vstack((values - low, high - values))
fig, axis = plt.subplots(figsize=(3.35, max(1.9, 0.32 * len(paired) + 0.7)),
                         layout="constrained")
y = np.arange(len(paired))
bar_colors = ["#009E73" if value >= 0 else "#D55E00" for value in values]
axis.barh(y, values, xerr=errors, color=bar_colors, edgecolor="#333333",
          linewidth=0.4, error_kw={"elinewidth": 0.8, "capsize": 2})
axis.axvline(0, color="#333333", linewidth=0.7)
axis.set_yticks(y, names, fontsize=7.5)
axis.invert_yaxis()
axis.set_xlabel("TMAS throughput vs. native Linux (%)", fontsize=8)
axis.set_title("Matched performance (95% bootstrap CI)", fontsize=9,
               fontweight="bold")
axis.grid(axis="x", color="#D9D9D9", linewidth=0.5)
axis.set_axisbelow(True)
axis.spines["top"].set_visible(False); axis.spines["right"].set_visible(False)
for extension in ("pdf", "png"):
    fig.savefig(root / f"linux-vs-tmas-throughput.{extension}", dpi=300,
                bbox_inches="tight")
plt.close(fig)
print(f"wrote {root / 'linux-vs-tmas-throughput.pdf'} and .png")
