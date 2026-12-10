#!/usr/bin/env python3
"""Generate paper-ready controlled-motivation figures from corrected results."""
import csv
import glob
import os
import re
import statistics
import sys

import matplotlib.pyplot as plt
import numpy as np

if len(sys.argv) != 3:
    raise SystemExit(f"usage: {sys.argv[0]} DATA_DIR FIGURE_DIR")

data_dir, figure_dir = sys.argv[1:3]
os.makedirs(figure_dir, exist_ok=True)
loads = [0, 1, 2, 4]
modes = ["compute", "hot", "shared"]
mode_titles = {"compute": "Compute control", "hot": "Private working set", "shared": "Coherence sharing"}
mode_colors = {"compute": "#6B7280", "hot": "#2563A6", "shared": "#D97706"}
placements = ["stay", "move", "linux"]
placement_labels = {"stay": "Stay", "move": "Forced move", "linux": "Linux"}
placement_colors = {"stay": "#3B6FB6", "move": "#D1495B", "linux": "#2A9D6F"}
placement_markers = {"stay": "o", "move": "s", "linux": "^"}


def read_csv(path):
    with open(path, newline="") as stream:
        return list(csv.DictReader(stream))


def median_iqr(values):
    values = np.asarray(values, dtype=float)
    return np.median(values), np.percentile(values, 25), np.percentile(values, 75)


def median_ci(values, seed):
    """Deterministic percentile-bootstrap 95% CI for a median."""
    values = np.asarray(values, dtype=float)
    rng = np.random.default_rng(seed)
    boots = np.median(rng.choice(values, size=(4000, len(values)), replace=True), axis=1)
    return np.median(values), np.percentile(boots, 2.5), np.percentile(boots, 97.5)


def finish(fig, name):
    fig.savefig(os.path.join(figure_dir, name + ".pdf"), bbox_inches="tight")
    fig.savefig(os.path.join(figure_dir, name + ".png"), dpi=240, bbox_inches="tight")
    plt.close(fig)


plt.rcParams.update({
    "font.size": 8,
    "axes.titlesize": 9,
    "axes.labelsize": 8,
    "legend.fontsize": 7,
    "xtick.labelsize": 7,
    "ytick.labelsize": 7,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.linewidth": 0.7,
    "grid.color": "#D1D5DB",
    "grid.linewidth": 0.45,
    "grid.alpha": 0.65,
    "pdf.fonttype": 42,
    "ps.fonttype": 42,
})

# Figure 1: absolute steady-state throughput and tail-like window time/op.
trials = read_csv(os.path.join(data_dir, "trial-summary.csv"))
fig, axes = plt.subplots(2, 3, figsize=(7.05, 3.75), sharex="col")
for col, mode in enumerate(modes):
    for placement in placements:
        throughput, p99_window_time = [], []
        for load in loads:
            values = [float(r["steady_ops_s"]) for r in trials
                      if r["mode"] == mode and int(r["load"]) == load and r["placement"] == placement]
            throughput.append(median_iqr([v / 1e6 for v in values]))
            tail_values = [float(r["steady_p99_window_ns_op"]) for r in trials
                           if r["mode"] == mode and int(r["load"]) == load and r["placement"] == placement]
            p99_window_time.append(median_iqr(tail_values))
        for row, summaries in enumerate((throughput, p99_window_time)):
            med = np.array([x[0] for x in summaries])
            low = np.array([x[1] for x in summaries])
            high = np.array([x[2] for x in summaries])
            ax = axes[row, col]
            ax.plot(loads, med, color=placement_colors[placement], marker=placement_markers[placement],
                    markersize=3.8, linewidth=1.35, label=placement_labels[placement])
            ax.fill_between(loads, low, high, color=placement_colors[placement], alpha=0.12, linewidth=0)
    axes[0, col].set_title(f"({chr(97 + col)}) {mode_titles[mode]}", fontweight="semibold")
    axes[1, col].set_xlabel("Source workers")
    axes[1, col].set_xticks(loads)
    for row in range(2):
        axes[row, col].grid(axis="y")
        axes[row, col].margins(x=0.05)
axes[0, 0].set_ylabel("Throughput (Mop/s)")
axes[1, 0].set_ylabel("p99 window time (ns/op)")
handles, labels = axes[0, 0].get_legend_handles_labels()
fig.legend(handles, labels, loc="upper center", bbox_to_anchor=(0.5, 1.01), ncol=3, frameon=False)
fig.tight_layout(rect=(0, 0, 1, 0.94), h_pad=1.05, w_pad=1.0)
finish(fig, "motivation-absolute-performance")

# Figure 2: decision anatomy for all three modes.
paired = read_csv(os.path.join(data_dir, "paired-comparisons.csv"))
pattern = re.compile(r"r\d+-(compute|hot|shared)-l(\d+)-linux\.csv$")
delays = {(m, l): [] for m in modes for l in loads}
regrets = {(m, l): [] for m in modes for l in loads}


def total_rate(path):
    rows = read_csv(path)
    return sum(int(r["delta_ops"]) for r in rows) * 1e9 / sum(int(r["window_ns"]) for r in rows)


for path in glob.glob(os.path.join(data_dir, "r*-*-l*-linux.csv")):
    match = pattern.search(os.path.basename(path))
    if not match:
        continue
    mode, load_text = match.groups()
    load = int(load_text)
    rows = read_csv(path)
    first = next((int(r["elapsed_ns"]) / 1e6 for r in rows if int(r["migrations"]) > 0), None)
    if first is not None:
        delays[(mode, load)].append(first)
    stay = path.replace("-linux.csv", "-stay.csv")
    move = path.replace("-linux.csv", "-move.csv")
    linux_rate, stay_rate, move_rate = total_rate(path), total_rate(stay), total_rate(move)
    best = max(stay_rate, move_rate)
    regrets[(mode, load)].append((best - linux_rate) / best * 100)

fig, axes = plt.subplots(1, 4, figsize=(7.05, 2.15))
for panel, horizon in enumerate(("immediate", "steady")):
    ax = axes[panel]
    for mode in modes:
        summaries = []
        for load in loads:
            values = [float(r["move_vs_stay_pct"]) for r in paired
                      if r["mode"] == mode and int(r["load"]) == load and r["horizon"] == horizon]
            summaries.append(median_ci(values, 1000 + panel * 100 + modes.index(mode) * 10 + load))
        med = np.array([x[0] for x in summaries]); low = np.array([x[1] for x in summaries]); high = np.array([x[2] for x in summaries])
        ax.plot(loads, med, color=mode_colors[mode], marker="o", markersize=3.5, linewidth=1.3,
                label=mode_titles[mode])
        ax.fill_between(loads, low, high, color=mode_colors[mode], alpha=0.12, linewidth=0)
    ax.axhline(0, color="#111827", linewidth=0.7)
    ax.set_title(f"({chr(97 + panel)}) {'Immediate penalty' if panel == 0 else 'Steady-state gain'}", fontweight="semibold")
    ax.set_xlabel("Source workers"); ax.set_xticks(loads); ax.grid(axis="y")
    ax.set_ylabel("Move vs. stay (\%)" if panel == 0 else "")

for panel, (metric, ylabel, title) in enumerate(((delays, "First migration (ms)", "Linux delay"),
                                                 (regrets, "Regret vs. oracle (\%)", "Cumulative regret")), start=2):
    ax = axes[panel]
    xloads = [1, 2, 4]
    for mode in modes:
        summaries = [median_ci(metric[(mode, load)], 2000 + panel * 100 + modes.index(mode) * 10 + load) for load in xloads]
        med = np.array([x[0] for x in summaries]); low = np.array([x[1] for x in summaries]); high = np.array([x[2] for x in summaries])
        ax.plot(xloads, med, color=mode_colors[mode], marker="o", markersize=3.5, linewidth=1.3)
        ax.fill_between(xloads, low, high, color=mode_colors[mode], alpha=0.12, linewidth=0)
    if panel == 3:
        ax.axhline(0, color="#111827", linewidth=0.7)
    ax.set_title(f"({chr(97 + panel)}) {title}", fontweight="semibold")
    ax.set_xlabel("Source workers"); ax.set_xticks(xloads); ax.set_ylabel(ylabel); ax.grid(axis="y")

handles, labels = axes[0].get_legend_handles_labels()
fig.legend(handles, labels, loc="upper center", bbox_to_anchor=(0.5, 1.03), ncol=3, frameon=False)
fig.tight_layout(rect=(0, 0, 1, 0.91), w_pad=1.1)
finish(fig, "motivation-decision-anatomy")

print(f"wrote motivation figures to {figure_dir}")
