#!/usr/bin/env python3
import csv
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np


root = Path(sys.argv[1])
rows = [r for r in csv.DictReader((root / "opportunity-summary.csv").open(newline=""))
        if r["mode"] != "all"]
labels = []
for row in rows:
    profile = "Linux" if row["tmas_profile"] == "off" else row["tmas_profile"]
    labels.append(f"{profile}\n{row['mode']}")

x = np.arange(len(rows))
fig, axes = plt.subplots(1, 2, figsize=(7.1, 2.6), constrained_layout=True)
axes[0].bar(x, [float(r["mean_regret_pct"]) for r in rows], color="#6B778D")
axes[0].set_ylabel("Mean regret (%)")
axes[0].set_xticks(x, labels, rotation=30, ha="right")

bad_move = np.array([int(r["harmful_moves"]) for r in rows])
missed = np.array([int(r["missed_beneficial_moves"]) for r in rows])
axes[1].bar(x, bad_move, color="#D55E00", label="harmful move")
axes[1].bar(x, missed, bottom=bad_move, color="#0072B2", hatch="///",
            label="missed move")
axes[1].set_ylabel("Incorrect opportunities")
axes[1].set_xticks(x, labels, rotation=30, ha="right")
axes[1].legend(frameon=False, fontsize=8)
for suffix in ("pdf", "png"):
    fig.savefig(root / f"opportunity-oracle.{suffix}", dpi=220)
