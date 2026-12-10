#!/usr/bin/env python3
"""Plot the current Linux migration-recency/cache-nice pilot sweep."""
import csv
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

if len(sys.argv) != 2:
    raise SystemExit(f"usage: {sys.argv[0]} RESULT_ROOT")

root = Path(sys.argv[1])
source = root / "linux-knob-summary.csv"
if not source.exists():
    raise SystemExit(f"missing {source}")
trial_source = root / "linux-knob-trials.csv"
if not trial_source.exists():
    raise SystemExit(f"missing {trial_source}")

with source.open(newline="") as handle:
    all_rows = list(csv.DictReader(handle))
rows = [row for row in all_rows
        if row["mode"] == "all" and row["load_pair"] == "all"]

design = {}
design_path = root / "design.txt"
if design_path.exists():
    for line in design_path.read_text().splitlines():
        if "=" in line:
            key, value = line.split("=", 1); design[key] = value
recencies = design.get("recency_values", "0,50000,500000,2000000,default").split(",")
retries = design.get("cache_nice_values", "0,1,2,4,8,default").split(",")

def time_label(value):
    if value == "default": return "default"
    amount = int(value)
    if amount == 0: return "0"
    if amount % 1_000_000 == 0: return f"{amount // 1_000_000} ms"
    if amount % 1_000 == 0: return f"{amount // 1_000} us"
    return f"{amount} ns"

recency_labels = [time_label(value) for value in recencies]
retry_labels = ["topo." if value in ("default", "topology-default") else value
                for value in retries]
lookup = {(row["recency_label"], row["cache_nice_label"]): row for row in rows}

missing = [(r, c) for r in recencies for c in retries if (r, c) not in lookup]
if missing:
    raise SystemExit(f"incomplete sweep: missing {missing}")

with trial_source.open(newline="") as handle:
    trial_rows = list(csv.DictReader(handle))
regret_groups = {}
for row in trial_rows:
    try:
        value = float(row["regret_pct"])
    except (KeyError, TypeError, ValueError):
        continue
    if not np.isfinite(value):
        continue
    key = (row["recency_label"], row["cache_nice_label"])
    regret_groups.setdefault(key, []).append(max(0.0, value))

missing_trials = [(r, c) for r in recencies for c in retries
                  if not regret_groups.get((r, c))]
if missing_trials:
    raise SystemExit(f"incomplete trial sweep: missing regret samples for {missing_trials}")

def regret_matrix(function):
    return np.asarray([[function(regret_groups[(r, c)]) for c in retries]
                       for r in recencies], dtype=float)

metric_arrays = {
    "median_regret_pct": regret_matrix(np.median),
    "mean_regret_pct": regret_matrix(np.mean),
    "p95_regret_pct": regret_matrix(lambda values: np.percentile(values, 95)),
}

fig, axes = plt.subplots(1, 3, figsize=(7.1, 2.45), layout="constrained")
panels = [
    (axes[0], metric_arrays["median_regret_pct"], "(a) Median regret (%)", ".2f"),
    (axes[1], metric_arrays["mean_regret_pct"], "(b) Mean regret (%)", ".1f"),
    (axes[2], metric_arrays["p95_regret_pct"], "(c) p95 regret (%)", ".1f"),
]

for axis, values, title, fmt in panels:
    image = axis.imshow(values, aspect="auto", cmap="magma_r")
    axis.set_title(title, fontsize=9, fontweight="bold", pad=3)
    axis.set_yticks(np.arange(len(recencies)), recency_labels, fontsize=7)
    axis.set_xticks(np.arange(len(retries)), retry_labels, fontsize=7)
    axis.set_ylabel("Recency", fontsize=8)
    for row_index in range(values.shape[0]):
        for column_index in range(values.shape[1]):
            value = values[row_index, column_index]
            normalized = (value - np.nanmin(values)) / max(1e-12, np.nanmax(values) - np.nanmin(values))
            color = "white" if normalized > 0.55 else "#111111"
            axis.text(column_index, row_index, format(value, fmt), ha="center", va="center",
                      fontsize=6.2, color=color)
    for spine in axis.spines.values():
        spine.set_linewidth(0.45)
        spine.set_color("#777777")
    axis.tick_params(length=0)
    bar = fig.colorbar(image, ax=axis, location="right", shrink=0.84, pad=0.025)
    bar.ax.tick_params(labelsize=6)

for axis in axes:
    axis.set_xlabel("cache_nice_tries (topo. = topology default)", fontsize=7.0)
for extension in ("pdf", "png"):
    fig.savefig(root / f"linux-knob-sweep.{extension}", dpi=300, bbox_inches="tight")
plt.close(fig)

print(f"wrote {root / 'linux-knob-sweep.pdf'} and .png")
