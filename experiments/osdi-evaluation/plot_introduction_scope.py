#!/usr/bin/env python3
"""Plot the admission claims supported by the existing motivation logs.

The current logs expose forced stay/move throughput, natural-Linux
throughput, and whether Linux migrated at least once.  They do not expose
candidate evaluations rejected inside can_migrate_task().  Consequently this
script reports run-level outcomes and keeps residual performance regret
separate from binary action errors.
"""

import argparse
import csv
import math
import statistics
from collections import Counter, defaultdict
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np


def positive_geomean(values):
    values = [value for value in values if value > 0 and math.isfinite(value)]
    if not values:
        return float("nan")
    return math.exp(statistics.fmean(math.log(value) for value in values))


parser = argparse.ArgumentParser(
    description="Generate an introduction figure from existing motivation CSVs")
parser.add_argument("result_root", type=Path)
parser.add_argument(
    "--residual-threshold-pct", type=float, default=1.0,
    help="loss above which a correct run-level action has residual regret (default: 1)")
args = parser.parse_args()
if args.residual_threshold_pct < 0:
    parser.error("--residual-threshold-pct must be non-negative")

trial_path = args.result_root / "introduction-default-trials.csv"
if not trial_path.exists():
    raise SystemExit(f"missing {trial_path}; run analyze_motivation_knobs.py first")
with trial_path.open(newline="") as handle:
    trials = list(csv.DictReader(handle))
if not trials:
    raise SystemExit(f"{trial_path} contains no trials")

preferred_modes = [
    "compute", "private-read", "private-write", "stream", "shared", "false-share"]
modes_present = {row["mode"] for row in trials}
modes = [mode for mode in preferred_modes if mode in modes_present]
modes += sorted(modes_present - set(modes))
by_mode = defaultdict(list)
for row in trials:
    by_mode[row["mode"]].append(row)

categories = (
    "matched_near", "matched_residual", "run_error", "indeterminate")
summary_rows = []
for mode in modes:
    rows = by_mode[mode]
    pinned_ratios = [float(row["pinned_oracle_ratio"]) for row in rows]
    linux_ratios = [float(row["linux_unpinned_oracle_ratio"]) for row in rows]
    counts = Counter()
    harmful = missed = 0
    for row in rows:
        oracle_action = row["oracle_action"]
        linux_action = row["linux_action"]
        if oracle_action not in ("stay", "move"):
            counts["indeterminate"] += 1
            continue
        if oracle_action != linux_action:
            counts["run_error"] += 1
            harmful += int(oracle_action == "stay" and linux_action == "move")
            missed += int(oracle_action == "move" and linux_action == "stay")
            continue
        loss = max(0.0, 100.0 * (1.0 - float(row["linux_unpinned_oracle_ratio"])))
        category = ("matched_residual" if loss > args.residual_threshold_pct
                    else "matched_near")
        counts[category] += 1

    total = len(rows)
    summary_rows.append({
        "mode": mode,
        "trials": total,
        "residual_threshold_pct": args.residual_threshold_pct,
        "pinned_loss_to_best_static_pct": max(
            0.0, 100.0 * (1.0 - positive_geomean(pinned_ratios))),
        "linux_loss_to_best_static_pct": max(
            0.0, 100.0 * (1.0 - positive_geomean(linux_ratios))),
        "matched_within_threshold": counts["matched_near"],
        "matched_with_residual_loss": counts["matched_residual"],
        "run_level_action_errors": counts["run_error"],
        "harmful_migration_runs": harmful,
        "beneficial_migration_absent_runs": missed,
        "indeterminate_runs": counts["indeterminate"],
        **{f"{category}_pct": 100.0 * counts[category] / total
           for category in categories},
    })

summary_path = args.result_root / "introduction-admission-scope-summary.csv"
with summary_path.open("w", newline="") as handle:
    writer = csv.DictWriter(handle, fieldnames=list(summary_rows[0]))
    writer.writeheader()
    writer.writerows(summary_rows)

labels = [mode.replace("-", "\n") for mode in modes]
x = np.arange(len(modes), dtype=float)
width = 0.36
fig, axes = plt.subplots(1, 2, figsize=(7.1, 3.35))

# Panel A: end-to-end performance.  Negative empirical gaps are displayed as
# zero because this axis is explicitly a loss metric; raw ratios remain in the
# source trial CSV.
pinned_loss = [row["pinned_loss_to_best_static_pct"] for row in summary_rows]
linux_loss = [row["linux_loss_to_best_static_pct"] for row in summary_rows]
axes[0].bar(x - width / 2, pinned_loss, width, color="#8A8A8A", label="Pinned")
axes[0].bar(x + width / 2, linux_loss, width, color="#0072B2", label="Linux")
axes[0].set_title("(a) Loss to best static placement", loc="left", fontsize=9.5,
                  fontweight="bold", y=1.22)
axes[0].set_ylabel("Throughput loss (%)")
axes[0].set_xticks(x, labels)
axes[0].legend(frameon=False, ncol=2, fontsize=7.5, loc="upper left",
               bbox_to_anchor=(0, 1.13), borderaxespad=0)
axes[0].grid(axis="y", color="#D9D9D9", linewidth=0.55)
axes[0].set_axisbelow(True)

# Panel B: what the existing logs can establish.  Run-level action errors
# combine harmful migrations and runs in which a beneficial migration never
# occurred.  They are not candidate-level admission errors.
stack = [
    ("matched_near_pct", f"Matched, loss <= {args.residual_threshold_pct:g}%",
     "#BDBDBD", None),
    ("matched_residual_pct", f"Matched, loss > {args.residual_threshold_pct:g}%",
     "#56B4E9", None),
    ("run_error_pct", "Run-level error", "#D55E00", None),
    ("indeterminate_pct", "Within oracle deadband", "#FFFFFF", "////"),
]
bottom = np.zeros(len(modes), dtype=float)
for field, label, color, hatch in stack:
    values = np.asarray([row[field] for row in summary_rows], dtype=float)
    axes[1].bar(x, values, 0.68, bottom=bottom, color=color, hatch=hatch,
                edgecolor="#555555", linewidth=0.35, label=label)
    bottom += values
for index, row in enumerate(summary_rows):
    axes[1].text(index, 101.5,
                 f'{row["harmful_migration_runs"]}/{row["beneficial_migration_absent_runs"]}',
                 ha="center", va="bottom", fontsize=6.7, color="#8B2F00")
axes[1].set_title("(b) Natural Linux run outcomes", loc="left", fontsize=9.5,
                  fontweight="bold", y=1.22)
axes[1].set_ylabel("Trials (%)")
axes[1].set_ylim(0, 110)
axes[1].set_yticks([0, 25, 50, 75, 100])
axes[1].set_xticks(x, labels)
axes[1].legend(frameon=False, fontsize=6.2, ncol=2, loc="upper left",
               bbox_to_anchor=(0, 1.14), borderaxespad=0,
               columnspacing=0.8, handletextpad=0.45)
axes[1].grid(axis="y", color="#D9D9D9", linewidth=0.55)
axes[1].set_axisbelow(True)

for axis in axes:
    axis.tick_params(axis="x", labelsize=7.2, length=0)
    axis.tick_params(axis="y", labelsize=7.5)
    axis.spines["top"].set_visible(False)
    axis.spines["right"].set_visible(False)

fig.subplots_adjust(left=0.075, right=0.995, bottom=0.23, top=0.70, wspace=0.28)
fig.text(
    0.5, 0.035,
    "Best static = max(forced stay, forced move) per repetition. H/M = harmful migration runs / "
    "beneficial-migration-absent runs.\nAny observed migration counts as move; candidate rejections "
    "are unavailable in these logs.",
    ha="center", va="bottom", fontsize=6.5, color="#333333", wrap=True)

stem = args.result_root / "introduction-admission-scope"
for extension in ("pdf", "png"):
    fig.savefig(stem.with_suffix(f".{extension}"), dpi=300, bbox_inches="tight")
plt.close(fig)
print(f"wrote {stem}.pdf/png")
print(f"wrote {summary_path}")
