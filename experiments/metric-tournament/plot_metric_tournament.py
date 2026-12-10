#!/usr/bin/env python3
import csv
import os
import sys
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", "/tmp/tmas-matplotlib")
import matplotlib.pyplot as plt
import numpy as np


def read_csv(path):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream))


def main(root_name):
    root = Path(root_name)
    rows = read_csv(root / "model-summary.csv")
    if not rows:
        raise SystemExit("model-summary.csv is empty")
    labels = [f"{r['event_pass']}\n{r['model']}" for r in rows]
    regret = np.asarray([float(r["median_regret_pct"]) for r in rows])
    p95 = np.asarray([float(r["p95_regret_pct"]) for r in rows])
    harmful = 100 * np.asarray([float(r["harmful_admit_rate"]) for r in rows])
    missed = 100 * np.asarray([float(r["beneficial_block_rate"]) for r in rows])
    balanced = 100 * np.asarray([float(r["decision_balanced_accuracy"]) for r in rows])
    auc = 100 * np.asarray([float(r["decision_auc"]) for r in rows])
    f1 = 100 * np.asarray([float(r["decision_f1"]) for r in rows])
    x = np.arange(len(rows))
    fig, axes = plt.subplots(1, 3, figsize=(15.2, 4.1), constrained_layout=True)
    axes[0].bar(x - 0.18, regret, 0.36, label="median", color="#0072B2")
    axes[0].bar(x + 0.18, p95, 0.36, label="p95", color="#E69F00")
    axes[0].set_ylabel("Normalized decision regret (%)")
    axes[0].legend(frameon=False, ncol=2)
    axes[1].bar(x - 0.18, harmful, 0.36, label="harmful admitted", color="#D55E00")
    axes[1].bar(x + 0.18, missed, 0.36, label="beneficial blocked", color="#009E73")
    axes[1].set_ylabel("Decision error rate (%)")
    axes[1].legend(frameon=False, ncol=1)
    axes[2].bar(x - 0.25, balanced, 0.25, label="balanced accuracy", color="#0072B2")
    axes[2].bar(x, auc, 0.25, label="AUC", color="#CC79A7")
    axes[2].bar(x + 0.25, f1, 0.25, label="F1", color="#009E73")
    axes[2].set_ylabel("Admission classification (%)")
    axes[2].set_ylim(0, 105)
    axes[2].legend(frameon=False, ncol=1)
    for ax in axes:
        ax.set_xticks(x, labels, rotation=35, ha="right", fontsize=8)
        ax.spines[["top", "right"]].set_visible(False)
        ax.grid(axis="y", color="#D9E1E8", linewidth=0.7)
        ax.set_axisbelow(True)
    fig.savefig(root / "metric-tournament.pdf", bbox_inches="tight")
    fig.savefig(root / "metric-tournament.png", dpi=200, bbox_inches="tight")

    physical = [row for row in rows
                if row.get("decision_basis") == "measured_schedstat_wait"]
    if physical:
        labels = [f"{row['event_pass']}\n{row['model']}" for row in physical]
        x = np.arange(len(physical))
        balanced = 100 * np.asarray([float(row["decision_balanced_accuracy"])
                                     for row in physical])
        decision_auc = 100 * np.asarray([float(row["decision_auc"])
                                         for row in physical])
        cost_auc = 100 * np.asarray([float(row["cost_auc"])
                                     for row in physical])
        harmful = 100 * np.asarray([float(row["harmful_admit_rate"])
                                    for row in physical])
        missed = 100 * np.asarray([float(row["beneficial_block_rate"])
                                   for row in physical])
        fig2, axes2 = plt.subplots(1, 2, figsize=(12.0, 4.2), constrained_layout=True)
        axes2[0].bar(x - 0.25, balanced, 0.25, label="balanced accuracy",
                     color="#0072B2")
        axes2[0].bar(x, decision_auc, 0.25, label="admission AUC",
                     color="#CC79A7")
        axes2[0].bar(x + 0.25, cost_auc, 0.25, label="cache-cost AUC",
                     color="#009E73")
        axes2[0].set_ylabel("Held-out classification (%)")
        axes2[0].set_ylim(0, 105)
        axes2[0].legend(frameon=False)
        axes2[1].bar(x - 0.18, harmful, 0.36, label="harmful admitted",
                     color="#D55E00")
        axes2[1].bar(x + 0.18, missed, 0.36, label="beneficial blocked",
                     color="#009E73")
        axes2[1].set_ylabel("Decision error rate (%)")
        axes2[1].set_ylim(0, 105)
        axes2[1].legend(frameon=False)
        for axis in axes2:
            axis.set_xticks(x, labels, rotation=35, ha="right", fontsize=8)
            axis.spines[["top", "right"]].set_visible(False)
            axis.grid(axis="y", color="#D9E1E8", linewidth=0.7)
            axis.set_axisbelow(True)
        fig2.savefig(root / "physical-tmas-models.pdf", bbox_inches="tight")
        fig2.savefig(root / "physical-tmas-models.png", dpi=200,
                     bbox_inches="tight")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(f"usage: {sys.argv[0]} RESULT_DIRECTORY")
    main(sys.argv[1])
