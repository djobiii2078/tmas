#!/usr/bin/env python3
"""Build the paper's Figure 1 from the final opportunity matrix.

Pin is reconstructed as the forced-stay action.  Linux uses the TMAS-off
policy run, and TMAS uses the full-profile policy run.  Every performance bar
is normalized to the paired forced-placement oracle, never to TMAS.
"""

import csv
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Patch


source = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("results/final-opportunity/opportunity-trials.csv")
output = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("figures/motivation-admission-by-workload.pdf")
rows = list(csv.DictReader(source.open(newline="")))
modes = ("private-read", "false-share")
mode_labels = {"private-read": "Private read", "false-share": "False sharing"}
pairs = sorted({(int(r["src_load"]), int(r["dst_load"])) for r in rows},
               key=lambda pair: (pair[0], pair[1]))
policies = ("pin", "linux", "tmas")
policy_labels = {"pin": "Pin", "linux": "Linux", "tmas": "TMAS"}
policy_colors = {"pin": "white", "linux": "0.68", "tmas": "0.18"}
outcomes = ("beneficial_move", "correct_stay", "harmful_move", "missed_beneficial_move")
outcome_labels = {
    "beneficial_move": "beneficial move",
    "correct_stay": "correct stay",
    "harmful_move": "harmful move",
    "missed_beneficial_move": "missed move",
}
outcome_hatches = {
    "beneficial_move": "...",
    "correct_stay": "",
    "harmful_move": "xx",
    "missed_beneficial_move": "///",
}


def selected(mode, pair, policy):
    profile = "full" if policy == "tmas" else "off"
    return [r for r in rows if r["mode"] == mode and r["tmas_profile"] == profile
            and int(r["src_load"]) == pair[0] and int(r["dst_load"]) == pair[1]]


def summarize(mode, pair, policy):
    chosen = selected(mode, pair, policy)
    ratios = []
    counts = Counter()
    for row in chosen:
        stay = float(row["stay_ops_s"])
        move = float(row["move_ops_s"])
        oracle = max(stay, move)
        action = row["window_oracle_action"]
        if policy == "pin":
            value = stay
            outcome = ("correct_stay" if action == "stay" else
                       "missed_beneficial_move" if action == "move" else
                       "indeterminate")
        else:
            value = float(row["policy_ops_s"])
            outcome = row["opportunity_outcome"]
        ratios.append(max(value / oracle, 1e-12))
        counts[outcome] += 1
    efficiency = math.exp(sum(math.log(x) for x in ratios) / len(ratios))
    return max(0.0, 100.0 * (1.0 - efficiency)), counts


plt.rcParams.update({
    "font.family": "sans-serif",
    "font.sans-serif": ["Helvetica", "Arial", "DejaVu Sans"],
    "font.size": 7.0,
    "axes.titlesize": 8.5,
    "axes.labelsize": 7.4,
    "xtick.labelsize": 6.4,
    "ytick.labelsize": 6.7,
    "legend.fontsize": 6.4,
    "pdf.fonttype": 42,
    "ps.fonttype": 42,
})

fig, axes = plt.subplots(2, 2, figsize=(7.1, 4.25),
                         gridspec_kw={"width_ratios": (1.07, 0.93),
                                      "hspace": 0.22, "wspace": 0.18})
x = np.arange(len(pairs))
width = 0.25
for ri, mode in enumerate(modes):
    perf_axis, outcome_axis = axes[ri]
    max_loss = 0.0
    for pi, policy in enumerate(policies):
        xpos = x + (pi - 1) * width
        summaries = [summarize(mode, pair, policy) for pair in pairs]
        losses = [item[0] for item in summaries]
        max_loss = max(max_loss, max(losses))
        bars = perf_axis.bar(xpos, losses, width=width,
                             facecolor=policy_colors[policy], edgecolor="black",
                             linewidth=0.55, label=policy_labels[policy])
        for bar, value in zip(bars, losses):
            perf_axis.text(bar.get_x() + bar.get_width()/2, value + 0.45,
                           f"{value:.0f}", ha="center", va="bottom",
                           fontsize=5.1, rotation=90)

        bottoms = np.zeros(len(pairs))
        for outcome in outcomes:
            values = np.asarray([item[1][outcome] for item in summaries], dtype=float)
            outcome_axis.bar(xpos, values, width=width, bottom=bottoms,
                             facecolor=policy_colors[policy], edgecolor="black",
                             linewidth=0.45, hatch=outcome_hatches[outcome])
            bottoms += values

    perf_axis.set_ylim(0, max(5.0, max_loss * 1.22))
    outcome_axis.set_ylim(0, 5.5)
    outcome_axis.set_yticks(range(0, 6))
    perf_axis.set_ylabel("Loss to paired oracle (%)")
    outcome_axis.set_ylabel("Decisive trials (#)")
    perf_axis.text(0.015, 0.96, mode_labels[mode], transform=perf_axis.transAxes,
                   ha="left", va="top", fontweight="bold",
                   bbox=dict(facecolor="white", edgecolor="none", pad=1.0, alpha=0.85))
    for axis in (perf_axis, outcome_axis):
        axis.grid(axis="y", color="0.88", linewidth=0.45, zorder=0)
        axis.spines["top"].set_visible(False)
        axis.spines["right"].set_visible(False)
        axis.set_axisbelow(True)
        if ri == 1:
            axis.set_xticks(x, [f"{a}:{b}" for a, b in pairs], rotation=35, ha="right")
            axis.set_xlabel("Source:destination background workers")
        else:
            axis.set_xticks(x, [])

axes[0, 0].set_title("(a) Performance")
axes[0, 1].set_title("(b) Placement outcomes")
legend = [Patch(facecolor=policy_colors[p], edgecolor="black", label=policy_labels[p]) for p in policies]
legend += [Patch(facecolor="white", edgecolor="black", hatch=outcome_hatches[o],
                 label=outcome_labels[o]) for o in outcomes]
fig.legend(handles=legend, frameon=False, ncol=7, loc="lower center",
           bbox_to_anchor=(0.5, -0.035), columnspacing=0.65, handlelength=1.25)
fig.subplots_adjust(left=0.085, right=0.995, top=0.93, bottom=0.19)
output.parent.mkdir(parents=True, exist_ok=True)
fig.savefig(output, bbox_inches="tight")
fig.savefig(output.with_suffix(".png"), dpi=300, bbox_inches="tight")
print(f"wrote {output}")
