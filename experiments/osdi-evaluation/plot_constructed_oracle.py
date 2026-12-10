#!/usr/bin/env python3
import csv
import sys
from pathlib import Path
import matplotlib.pyplot as plt
import numpy as np

if len(sys.argv) != 2:
    raise SystemExit(f"usage: {sys.argv[0]} RESULT_ROOT")
root = Path(sys.argv[1])
with (root / "constructed-oracle-summary.csv").open(newline="") as handle:
    rows = list(csv.DictReader(handle))
lookup = {(row["scenario"], row["policy"]): row for row in rows}
scenarios = ["stay", "move"]; policies = ["pin", "linux", "tmas"]
labels = ["Pin", "Linux", "TMAS"]
colors = ["#999999", "#56B4E9", "#009E73"]
x = np.arange(len(policies)); width = 0.36
fig, axes = plt.subplots(1, 2, figsize=(7.1, 2.45), layout="constrained")
for index, scenario in enumerate(scenarios):
    offset = (index - 0.5) * width
    errors = [int(lookup[(scenario, policy)]["incorrect_decisions"]) for policy in policies]
    axes[0].bar(x + offset, errors, width, color=colors,
                edgecolor="#333333", linewidth=0.4,
                hatch="//" if scenario == "stay" else None,
                label="should stay" if scenario == "stay" else "should move")
    regrets = [float(lookup[(scenario, policy)]["median_regret_pct"]) for policy in policies]
    axes[1].bar(x + offset, regrets, width, color=colors,
                edgecolor="#333333", linewidth=0.4,
                hatch="//" if scenario == "stay" else None)
axes[0].set_title("(a) Incorrect decisions", fontsize=9, fontweight="bold")
axes[0].set_ylabel("Opportunities (#)", fontsize=8); axes[0].legend(fontsize=7)
axes[1].set_title("(b) Performance consequence", fontsize=9, fontweight="bold")
axes[1].set_ylabel("Median regret (%)", fontsize=8)
for axis in axes:
    axis.set_xticks(x, labels, fontsize=8); axis.grid(axis="y", color="#D9D9D9", linewidth=0.5)
    axis.set_axisbelow(True); axis.spines["top"].set_visible(False); axis.spines["right"].set_visible(False)
for extension in ("pdf", "png"):
    fig.savefig(root / f"constructed-oracle.{extension}", dpi=300, bbox_inches="tight")
plt.close(fig)
print(f"wrote {root / 'constructed-oracle.pdf'} and .png")
