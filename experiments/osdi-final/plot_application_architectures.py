#!/usr/bin/env python3
"""Compact grayscale application results on x86 and Arm.

Each workload group is normalized to the better fixed policy (pin or no pin).
The TMAS annotation reports its measured cost difference from both the best
and worst fixed policies. Cost is p99 latency for Redis/Memcached and kernel
time for GAPBS, so lower is better. Missing cells remain visibly pending.
"""

import csv
import math
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np


HERE = Path(__file__).resolve().parent
source = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "application_architecture_summary.csv"
output = Path(sys.argv[2]) if len(sys.argv) > 2 else HERE.parent.parent / "figures" / "application-architectures.pdf"

rows = list(csv.DictReader(source.open(newline="")))
architectures = ("x86", "Arm")
workloads = ("Redis", "Memcached", "GAPBS")
configurations = ("No pin", "Pin", "TMAS")
lookup = {(r["architecture"], r["workload"], r["configuration"]): r for r in rows}

plt.rcParams.update({
    "font.family": "sans-serif",
    "font.sans-serif": ["Helvetica", "Arial", "DejaVu Sans"],
    "font.size": 7.5,
    "axes.labelsize": 7.5,
    "axes.titlesize": 8.5,
    "legend.fontsize": 7,
    "xtick.labelsize": 7.5,
    "ytick.labelsize": 7,
    "pdf.fonttype": 42,
    "ps.fonttype": 42,
})

styles = {
    "No pin": dict(facecolor="white", edgecolor="black", hatch=""),
    "Pin": dict(facecolor="0.72", edgecolor="black", hatch="///"),
    "TMAS": dict(facecolor="0.18", edgecolor="black", hatch=""),
}

fig, axes = plt.subplots(1, 2, figsize=(7.05, 2.75), sharey=True,
                         gridspec_kw={"wspace": 0.10})
x = np.arange(len(workloads))
width = 0.24

for panel, (axis, architecture) in enumerate(zip(axes, architectures)):
    normalized = {}
    annotations = {}
    pending_workloads = set()
    for workload in workloads:
        workload_rows = {
            configuration: lookup[(architecture, workload, configuration)]
            for configuration in configurations
        }
        raw = {
            configuration: (float(row["cost_ratio_to_tmas"])
                            if row["cost_ratio_to_tmas"].strip() else math.nan)
            for configuration, row in workload_rows.items()
        }
        if any(row["status"] == "pending" for row in workload_rows.values()):
            pending_workloads.add(workload)
            for configuration in configurations:
                normalized[(workload, configuration)] = math.nan
            continue
        best_fixed = min(raw["No pin"], raw["Pin"])
        worst_fixed = max(raw["No pin"], raw["Pin"])
        for configuration in configurations:
            normalized[(workload, configuration)] = raw[configuration] / best_fixed
        annotations[workload] = (
            100.0 * (raw["TMAS"] / best_fixed - 1.0),
            100.0 * (raw["TMAS"] / worst_fixed - 1.0),
        )

    for config_index, configuration in enumerate(configurations):
        positions = x + (config_index - 1) * width
        values = [normalized[(workload, configuration)] for workload in workloads]
        bars = axis.bar(positions, np.nan_to_num(values, nan=0.0), width=width,
                        linewidth=0.7, label=configuration, **styles[configuration])
        for workload, bar, value in zip(workloads, bars, values):
            if workload in pending_workloads:
                bar.set_height(0.10)
                bar.set_facecolor("white")
                bar.set_hatch("xx")
                axis.text(bar.get_x() + bar.get_width()/2, 0.13, "pending",
                          rotation=90, ha="center", va="bottom", fontsize=6,
                          color="0.25")
                continue

    for workload_index, workload in enumerate(workloads):
        if workload in pending_workloads:
            continue
        versus_best, versus_worst = annotations[workload]
        group_top = max(normalized[(workload, configuration)]
                        for configuration in configurations)
        axis.text(
            workload_index,
            group_top + 0.08,
            f"TMAS vs best {versus_best:+.1f}%\nvs worst {versus_worst:+.1f}%",
            ha="center",
            va="bottom",
            fontsize=6.1,
            linespacing=1.05,
        )

    axis.axhline(1.0, color="0.25", linewidth=0.7, linestyle=(0, (3, 2)), zorder=0)
    axis.set_xticks(x, workloads)
    axis.set_title(f"({chr(ord('a') + panel)}) {architecture}", fontweight="bold", pad=3)
    axis.set_ylim(0, 2.35)
    axis.set_yticks([0, 0.5, 1.0, 1.5, 2.0])
    axis.grid(axis="y", color="0.88", linewidth=0.5, zorder=0)
    axis.spines["top"].set_visible(False)
    axis.spines["right"].set_visible(False)

axes[0].set_ylabel("Normalized cost (best fixed policy = 1)\nlower is better")
handles, labels = axes[0].get_legend_handles_labels()
fig.legend(handles, labels, loc="upper center", ncol=3, frameon=False,
           bbox_to_anchor=(0.5, 1.02), handlelength=1.6, columnspacing=1.5)
fig.subplots_adjust(top=0.81, bottom=0.18, left=0.10, right=0.995)

output.parent.mkdir(parents=True, exist_ok=True)
fig.savefig(output, bbox_inches="tight")
fig.savefig(output.with_suffix(".png"), dpi=300, bbox_inches="tight")
print(f"wrote {output} and {output.with_suffix('.png')}")
