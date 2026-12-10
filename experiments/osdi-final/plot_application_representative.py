#!/usr/bin/env python3
"""Plot one common Redis/Memcached configuration across x86 and Arm.

The representative point is deliberately the middle of the registered grid:
10 clients, pipeline depth 10, and 50% background CPU load.  Bars retain raw
p99 latency; TMAS annotations report distance from the best and worst fixed
pin/no-pin choices for the same configuration.
"""

import csv
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np


HERE = Path(__file__).resolve().parent
source = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "application_detail_existing.csv"
output = (Path(sys.argv[2]) if len(sys.argv) > 2 else
          HERE.parent.parent / "figures" / "application-representative.pdf")
rows = list(csv.DictReader(source.open(newline="")))

CLIENTS = "10"
PIPELINE = "10"
LOAD = "50"
groups = (("x86", "redis"), ("x86", "memcached"),
          ("arm", "redis"), ("arm", "memcached"))
configurations = ("nopin", "pin", "tmas")
labels = {"nopin": "No pin", "pin": "Pin", "tmas": "TMAS"}
styles = {
    "nopin": dict(facecolor="white", edgecolor="black", hatch=""),
    "pin": dict(facecolor="0.72", edgecolor="black", hatch="///"),
    "tmas": dict(facecolor="0.18", edgecolor="black", hatch=""),
}

values = {}
for architecture, workload in groups:
    selected = [
        row for row in rows
        if row["architecture"] == architecture
        and row["workload"] == workload
        and row["clients"] == CLIENTS
        and row["pipeline"] == PIPELINE
        and row["load_pct"] == LOAD
    ]
    cell = {row["configuration"]: float(row["value"]) for row in selected}
    missing = set(configurations) - set(cell)
    if missing:
        raise SystemExit(f"missing {architecture}/{workload}: {sorted(missing)}")
    values[(architecture, workload)] = cell

plt.rcParams.update({
    "font.family": "sans-serif",
    "font.sans-serif": ["Helvetica", "Arial", "DejaVu Sans"],
    "font.size": 7.4,
    "axes.labelsize": 7.6,
    "legend.fontsize": 7.0,
    "xtick.labelsize": 7.2,
    "ytick.labelsize": 6.8,
    "pdf.fonttype": 42,
    "ps.fonttype": 42,
})

fig, axis = plt.subplots(figsize=(7.05, 2.45))
x = np.arange(len(groups))
width = 0.23
offsets = {"nopin": -width, "pin": 0.0, "tmas": width}

for configuration in configurations:
    raw = [values[group][configuration] for group in groups]
    axis.bar(x + offsets[configuration], raw, width=width,
             linewidth=0.65, label=labels[configuration],
             **styles[configuration])

for index, group in enumerate(groups):
    cell = values[group]
    best = min(cell["nopin"], cell["pin"])
    worst = max(cell["nopin"], cell["pin"])
    versus_best = 100.0 * (cell["tmas"] / best - 1.0)
    versus_worst = 100.0 * (cell["tmas"] / worst - 1.0)
    axis.annotate(
        f"B {versus_best:+.1f}%\nW {versus_worst:+.1f}%",
        xy=(index + offsets["tmas"], cell["tmas"]),
        xytext=(0, 3), textcoords="offset points",
        ha="center", va="bottom", fontsize=6.2, linespacing=1.0,
    )

axis.set_yscale("log")
axis.set_ylim(min(v for cell in values.values() for v in cell.values()) / 1.22,
              max(v for cell in values.values() for v in cell.values()) * 1.75)
axis.set_ylabel("Raw p99 latency (ms; lower is better)")
axis.set_xticks(x, ("x86\nRedis", "x86\nMemcached",
                   "Arm\nRedis", "Arm\nMemcached"))
axis.grid(axis="y", color="0.88", linewidth=0.5)
axis.set_axisbelow(True)
axis.spines["top"].set_visible(False)
axis.spines["right"].set_visible(False)
axis.legend(loc="upper center", ncol=3, frameon=False,
            bbox_to_anchor=(0.5, 1.18), columnspacing=1.5)
axis.text(0.995, 1.07, "TMAS label: B = vs best fixed; W = vs worst fixed",
          transform=axis.transAxes, ha="right", va="bottom", fontsize=6.3)
fig.subplots_adjust(left=0.10, right=0.995, bottom=0.22, top=0.80)

output.parent.mkdir(parents=True, exist_ok=True)
fig.savefig(output, bbox_inches="tight")
fig.savefig(output.with_suffix(".png"), dpi=300, bbox_inches="tight")
plt.close(fig)
print(f"wrote {output} and {output.with_suffix('.png')}")
