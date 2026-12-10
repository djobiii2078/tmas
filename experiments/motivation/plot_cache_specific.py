#!/usr/bin/env python3
"""Plot paired completion-time ratios for the fixed-work sweep."""

import csv
import sys

import matplotlib.pyplot as plt
import numpy as np


def bootstrap_median_ci(values, seed, draws=10_000):
    values = np.asarray(values, dtype=float)
    rng = np.random.default_rng(seed)
    sampled = rng.choice(values, size=(draws, len(values)), replace=True)
    medians = np.median(sampled, axis=1)
    return np.percentile(medians, [2.5, 97.5])


with open(sys.argv[1], newline="") as source:
    rows = list(csv.DictReader(source))

loads = sorted({int(row["workers"]) for row in rows})
palette = ["#0072B2", "#E69F00", "#009E73", "#CC79A7"]
markers = ["o", "s", "^", "D"]
fig, axes = plt.subplots(
    1, 2, figsize=(7.05, 2.55), sharey=True, gridspec_kw={"width_ratios": [2.25, 1]}
)

# Main result: the pointer-chase decision changes with both footprint and load.
ax = axes[0]
for load_index, load in enumerate(loads):
    sizes = sorted(
        {int(row["bytes"]) for row in rows if int(row["workers"]) == load}
    )
    medians, lows, highs = [], [], []
    for size_index, size in enumerate(sizes):
        values = [
            float(row["hot_move_over_stay"])
            for row in rows
            if int(row["workers"]) == load and int(row["bytes"]) == size
        ]
        medians.append(np.median(values))
        low, high = bootstrap_median_ci(
            values, seed=20261124 + load_index * 100 + size_index
        )
        lows.append(low)
        highs.append(high)
    x = np.asarray(sizes, dtype=float) / 1024
    ax.plot(
        x,
        medians,
        color=palette[load_index],
        marker=markers[load_index],
        markersize=3.8,
        linewidth=1.35,
        label=f"{load} worker" if load == 1 else f"{load} workers",
    )
    ax.fill_between(x, lows, highs, color=palette[load_index], alpha=0.13, linewidth=0)
ax.axvline(256, color="#777777", linewidth=0.65, linestyle=":")
ax.set_xscale("log", base=2)
ax.set_xticks([16, 64, 256, 1024, 4096, 16384])
ax.set_xticklabels(["16", "64", "256", "1K", "4K", "16K"])
ax.set_xlabel("Pointer-chase working set (KiB)")
ax.set_title("(a) Warm pointer chase", fontsize=9.2, pad=4)

# Control: collapse the nominal-size repetitions per rep because the arithmetic
# loop does not access the allocation. This avoids treating nine labels as nine
# independent working-set measurements.
ax = axes[1]
for load_index, load in enumerate(loads):
    rep_values = sorted({int(row["rep"]) for row in rows if int(row["workers"]) == load})
    per_rep = [
        np.median(
            [
                float(row["compute_move_over_stay"])
                for row in rows
                if int(row["workers"]) == load and int(row["rep"]) == rep
            ]
        )
        for rep in rep_values
    ]
    low, high = bootstrap_median_ci(per_rep, seed=20262124 + load_index)
    median = np.median(per_rep)
    ax.errorbar(
        load,
        median,
        yerr=[[median - low], [high - median]],
        color=palette[load_index],
        marker=markers[load_index],
        markersize=5,
        linewidth=1.25,
        capsize=2.5,
    )
ax.set_xticks(loads)
ax.set_xlabel("Source workers")
ax.set_title("(b) Compute control", fontsize=9.2, pad=4)

for ax in axes:
    ax.axhline(1.0, color="#333333", linewidth=0.9, linestyle="--")
    ax.set_ylim(0.0, 1.55)
    ax.grid(axis="y", color="#dddddd", linewidth=0.55)
    ax.tick_params(labelsize=7.5)

axes[0].set_ylabel("Completion time: move / stay")
axes[0].text(18, 0.08, "move wins", fontsize=7, color="#555555")
axes[0].text(18, 1.44, "stay wins", fontsize=7, color="#555555")
handles, labels = axes[0].get_legend_handles_labels()
fig.legend(
    handles,
    labels,
    loc="upper center",
    bbox_to_anchor=(0.5, 1.02),
    ncol=4,
    frameon=False,
    fontsize=7.5,
    handlelength=2.1,
    columnspacing=1.2,
)
fig.tight_layout(rect=(0, 0, 1, 0.91), w_pad=1.15)
fig.savefig(sys.argv[2], bbox_inches="tight")
