#!/usr/bin/env python3
"""Plot service-latency ECDFs by background load over clients and pipelines.

Each panel contains nine aggregate observations: three client counts crossed
with three pipeline depths. Rows separate architecture and service; columns
separate background-load level. The input intentionally remains the legacy
aggregate CSV until paired run-level samples replace it.
"""

import csv
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np


HERE = Path(__file__).resolve().parent
source = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "application_detail_existing.csv"
output = (Path(sys.argv[2]) if len(sys.argv) > 2 else
          HERE.parent.parent / "figures" / "application-pipeline-cdfs.pdf")
rows = list(csv.DictReader(source.open(newline="")))

row_groups = (("x86", "redis"), ("x86", "memcached"),
              ("arm", "redis"), ("arm", "memcached"))
# Active paper matrix. Keep the high-load cells in the source CSV for later
# sensitivity analysis, but exclude them from paper aggregates and figures.
background_loads = (0, 28, 50)
# EXCLUDED_BACKGROUND_LOADS = (71, 100)
configurations = ("nopin", "pin", "tmas")
labels = {"nopin": "No pin", "pin": "Pin", "tmas": "TMAS"}
styles = {
    "nopin": dict(color="0.25", linestyle=":", linewidth=1.05,
                  marker="^", markersize=2.2, markevery=2),
    "pin": dict(color="0.52", linestyle="--", linewidth=1.05,
                marker="o", markersize=2.0, markevery=2),
    "tmas": dict(color="0.05", linestyle="-", linewidth=1.15,
                 marker="s", markersize=2.0, markevery=2),
}

plt.rcParams.update({
    "font.family": "sans-serif",
    "font.sans-serif": ["Helvetica", "Arial", "DejaVu Sans"],
    "font.size": 6.9,
    "axes.labelsize": 7.0,
    "axes.titlesize": 7.5,
    "legend.fontsize": 6.8,
    "xtick.labelsize": 5.9,
    "ytick.labelsize": 6.0,
    "pdf.fonttype": 42,
    "ps.fonttype": 42,
})

fig, axes = plt.subplots(4, len(background_loads), figsize=(7.05, 4.65), sharey=True,
                         gridspec_kw={"hspace": 0.34, "wspace": 0.24})

for row_index, (architecture, workload) in enumerate(row_groups):
    for column_index, background_load in enumerate(background_loads):
        axis = axes[row_index][column_index]
        for configuration in configurations:
            samples = sorted(
                float(row["value"]) for row in rows
                if row["architecture"] == architecture
                and row["workload"] == workload
                and int(row["load_pct"]) == background_load
                and row["configuration"] == configuration
            )
            if len(samples) != 9:
                raise SystemExit(
                    f"expected 9 values for {architecture}/{workload}/"
                    f"load{background_load}/{configuration}, found {len(samples)}"
                )
            cumulative = np.arange(1, len(samples) + 1) / len(samples)
            axis.step(samples, cumulative, where="post",
                      label=labels[configuration], **styles[configuration])

        axis.set_xscale("log")
        axis.set_ylim(0, 1.03)
        axis.set_yticks((0, 0.5, 1.0))
        axis.grid(color="0.89", linewidth=0.45)
        axis.set_axisbelow(True)
        axis.spines["top"].set_visible(False)
        axis.spines["right"].set_visible(False)
        if row_index == 0:
            axis.set_title(f"BG {background_load}\%", fontweight="bold")
        if column_index == 0:
            architecture_label = "x86" if architecture == "x86" else "Arm"
            axis.set_ylabel(f"{architecture_label} {workload.capitalize()}\nCDF")
        if row_index == len(row_groups) - 1:
            axis.set_xlabel("p99 latency (ms)")

handles, legend_labels = axes[0][0].get_legend_handles_labels()
fig.legend(handles, legend_labels, loc="upper center", ncol=3, frameon=False,
           bbox_to_anchor=(0.53, 1.005), columnspacing=1.7)
fig.suptitle("Latency distributions as clients and pipeline depth increase\N{DAGGER}",
             y=1.025, fontsize=8.5, fontweight="bold")
fig.subplots_adjust(left=0.105, right=0.995, bottom=0.09, top=0.94)

output.parent.mkdir(parents=True, exist_ok=True)
fig.savefig(output, bbox_inches="tight")
fig.savefig(output.with_suffix(".png"), dpi=300, bbox_inches="tight")
plt.close(fig)
print(f"wrote {output} and {output.with_suffix('.png')}")
