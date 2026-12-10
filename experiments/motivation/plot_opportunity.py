#!/usr/bin/env python3
import csv, os, sys
import matplotlib.pyplot as plt

root = sys.argv[1]
rows = list(csv.DictReader(open(os.path.join(root, "aggregate.csv"))))
modes = [m for m in ("hot", "compute", "shared") if any(r["mode"] == m for r in rows)]
fig, axes = plt.subplots(len(modes), 2, figsize=(7.2, 2.5 * len(modes)), squeeze=False)
for i, mode in enumerate(modes):
    for j, horizon in enumerate(("immediate", "steady")):
        selected = sorted((r for r in rows if r["mode"] == mode and r["horizon"] == horizon),
                          key=lambda r: int(r["load"]))
        loads = [int(r["load"]) for r in selected]
        effects = [float(r["mean_move_vs_stay_pct"]) for r in selected]
        errors = [float(r["sd_move_vs_stay_pct"]) for r in selected]
        ax = axes[i][j]
        ax.axhline(0, color="black", linewidth=.8)
        ax.errorbar(loads, effects, yerr=errors, marker="o", capsize=3)
        ax.set_title(f"{mode}: {horizon}")
        ax.set_xlabel("source load threads"); ax.set_ylabel("move vs stay (%)")
        ax.grid(alpha=.25)
fig.tight_layout()
fig.savefig(os.path.join(root, "opportunity-crossover.pdf"), bbox_inches="tight")
fig.savefig(os.path.join(root, "opportunity-crossover.png"), dpi=180, bbox_inches="tight")
