#!/usr/bin/env python3
"""Generate the introduction and evaluation figures from a constructed oracle."""
import csv
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Patch

if len(sys.argv) != 2:
    raise SystemExit(f"usage: {sys.argv[0]} RESULT_ROOT")
root = Path(sys.argv[1])
with (root / "constructed-oracle-summary.csv").open(newline="") as handle:
    rows = list(csv.DictReader(handle))
lookup = {(r["scenario"], r["policy"]): r for r in rows}

plt.rcParams.update({"font.family": "sans-serif", "font.size": 8,
                     "axes.linewidth": .6, "pdf.fonttype": 42,
                     "ps.fonttype": 42})
edge = "#303030"
harmful_color, missed_color = "#D55E00", "#E6AB02"

# Introduction: pinning and default Linux each fail in a different direction.
policies = ["pin", "linux"]
labels = ["Pinned", "Linux"]
harmful = [int(lookup[("stay", p)]["incorrect_decisions"]) for p in policies]
missed = [int(lookup[("move", p)]["incorrect_decisions"]) for p in policies]
x = np.arange(len(policies))
fig, ax = plt.subplots(figsize=(3.25, 2.2), layout="constrained")
b1 = ax.bar(x, harmful, .58, color=harmful_color, edgecolor=edge, linewidth=.5,
            hatch="xx", label="Harmful-migration run")
b2 = ax.bar(x, missed, .58, bottom=harmful, color=missed_color,
            edgecolor=edge, linewidth=.5, hatch="///",
            label="Missed-benefit run")
for bars in (b1, b2):
    for bar in bars:
        value = bar.get_height()
        if value:
            ax.text(bar.get_x() + bar.get_width()/2,
                    bar.get_y() + value/2, f"{int(value)}",
                    ha="center", va="center", fontsize=8, fontweight="bold")
        else:
            ax.text(bar.get_x() + bar.get_width()/2, .35, "0",
                    ha="center", va="bottom", fontsize=7)
ax.set_xticks(x, labels); ax.set_ylabel("Incorrect runs (# / 30)")
ax.set_ylim(0, 33); ax.grid(axis="y", color="#D9D9D9", linewidth=.5)
ax.set_axisbelow(True)
for side in ("top", "right"):
    ax.spines[side].set_visible(False)
ax.legend(frameon=False, fontsize=7, loc="upper left")
for ext in ("pdf", "png"):
    fig.savefig(root / f"introduction-constructed-pin-linux.{ext}", dpi=300,
                bbox_inches="tight")
plt.close(fig)

# Evaluation: action accuracy and fixed-work execution time versus the oracle.
policies = ["pin", "linux", "tmas"]
labels = ["Pinned", "Linux", "TMAS"]
colors = ["#999999", "#0072B2", "#009E73"]
scenarios = ["stay", "move"]
fig, axes = plt.subplots(1, 2, figsize=(7.0, 2.35), layout="constrained")
width = .35
for i, scenario in enumerate(scenarios):
    offset = (i - .5) * width
    accuracy = [float(lookup[(scenario, p)]["accuracy_pct"]) for p in policies]
    axes[0].bar(np.arange(3) + offset, accuracy, width, color=colors,
                edgecolor=edge, linewidth=.45,
                hatch="///" if scenario == "stay" else None,
                label="Cache-sensitive (stay)" if scenario == "stay" else
                      "Compute (move)")
axes[0].set_ylabel("Correct run-level actions (%)"); axes[0].set_ylim(0, 108)
axes[0].set_xticks(np.arange(3), labels)
axes[0].legend(frameon=False, fontsize=7, loc="lower right")
axes[0].set_title("(a) Placement outcome", fontweight="bold", fontsize=8)

eval_policies = ["linux", "tmas"]
positions = np.arange(2)
for i, scenario in enumerate(scenarios):
    offset = (i - .5) * width
    means = [float(lookup[(scenario, p)]["mean_execution_ratio_to_oracle"])
             for p in eval_policies]
    p95s = [float(lookup[(scenario, p)]["p95_execution_ratio_to_oracle"])
            for p in eval_policies]
    bars = axes[1].bar(positions + offset, means, width,
                       color=[colors[1], colors[2]], edgecolor=edge,
                       linewidth=.45, hatch="///" if scenario == "stay" else None)
    axes[1].scatter(positions + offset, p95s, marker="D", s=16,
                    facecolor="white", edgecolor=edge, linewidth=.7, zorder=3,
                    label="p95" if i == 0 else None)
axes[1].axhline(1, color=edge, linewidth=.8, linestyle="--", label="Oracle")
axes[1].set_xticks(positions, ["Linux", "TMAS"])
axes[1].set_ylabel("Execution time / oracle")
axes[1].set_title("(b) Fixed-work execution", fontweight="bold", fontsize=8)
axes[1].legend(handles=[
    Patch(facecolor="white", edgecolor=edge, hatch="///", label="Cache-sensitive"),
    Patch(facecolor="white", edgecolor=edge, label="Compute"),
    plt.Line2D([0], [0], color=edge, linestyle="--", linewidth=.8, label="Oracle"),
    plt.Line2D([0], [0], color=edge, marker="D", markerfacecolor="white",
               linestyle="none", markersize=4, label="p95")],
    frameon=False, fontsize=6.5, ncol=2)
for ax in axes:
    ax.grid(axis="y", color="#D9D9D9", linewidth=.5)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
for ext in ("pdf", "png"):
    fig.savefig(root / f"evaluation-constructed-tmas.{ext}", dpi=300,
                bbox_inches="tight")
plt.close(fig)
print("wrote introduction-constructed-pin-linux.pdf/png and "
      "evaluation-constructed-tmas.pdf/png")
