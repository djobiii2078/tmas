#!/usr/bin/env python3
"""Plot every existing service and GAPBS configuration as grouped bars.

The legacy paper tables contain one aggregate value per configuration and no
run-level samples, so these figures intentionally omit confidence intervals.
The final application harness can replace this CSV without changing the plot
layout as long as it emits the same columns.
"""

import csv
import math
import sys
from collections import defaultdict
from pathlib import Path

import matplotlib.pyplot as plt


HERE = Path(__file__).resolve().parent
source = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "application_detail_existing.csv"
outdir = Path(sys.argv[2]) if len(sys.argv) > 2 else HERE.parent.parent / "figures"
rows = list(csv.DictReader(source.open(newline="")))
ACTIVE_BACKGROUND_LOADS = (0, 28, 50)
# EXCLUDED_BACKGROUND_LOADS = (71, 100)

plt.rcParams.update({
    "font.family": "sans-serif",
    "font.sans-serif": ["Helvetica", "Arial", "DejaVu Sans"],
    "font.size": 7.0,
    "axes.labelsize": 7.2,
    "axes.titlesize": 7.4,
    "legend.fontsize": 7.0,
    "xtick.labelsize": 6.7,
    "ytick.labelsize": 6.5,
    "pdf.fonttype": 42,
    "ps.fonttype": 42,
})

STYLES = {
    "nopin": dict(facecolor="white", edgecolor="black", linewidth=0.55),
    "pin": dict(facecolor="0.72", edgecolor="black", linewidth=0.55, hatch="///"),
    "tmas": dict(facecolor="0.18", edgecolor="black", linewidth=0.55),
}
LABELS = {"nopin": "No pin", "pin": "Pin", "tmas": "TMAS"}


def signed_pct(value):
    """Compact signed percentage for dense per-configuration annotations."""
    if abs(value) < 0.05:
        value = 0.0
    return f"{value:+.1f}"


def annotate_tmas(axis, x, policies, fontsize=4.2):
    """Label TMAS relative to the better and worse fixed pinning policies."""
    fixed = (policies["nopin"], policies["pin"])
    best, worst = min(fixed), max(fixed)
    tmas = policies["tmas"]
    versus_best = 100.0 * (tmas / best - 1.0)
    versus_worst = 100.0 * (tmas / worst - 1.0)
    axis.annotate(
        f"B{signed_pct(versus_best)}/W{signed_pct(versus_worst)}",
        xy=(x, tmas), xytext=(0, 2), textcoords="offset points",
        ha="center", va="bottom", rotation=90, fontsize=fontsize,
        color="0.05", clip_on=False,
    )


def finish(fig, output):
    output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output, bbox_inches="tight")
    fig.savefig(output.with_suffix(".png"), dpi=300, bbox_inches="tight")
    plt.close(fig)
    print(f"wrote {output}")


def plot_service(architecture, workload):
    selected = [r for r in rows if r["architecture"] == architecture
                and r["workload"] == workload
                and int(r["load_pct"]) in ACTIVE_BACKGROUND_LOADS]
    if not selected:
        return
    values = defaultdict(dict)
    for row in selected:
        key = (int(row["clients"]), int(row["pipeline"]), int(row["load_pct"]))
        values[key][row["configuration"]] = float(row["value"])

    clients = sorted({key[0] for key in values})
    pipelines = sorted({key[1] for key in values})
    loads = sorted({key[2] for key in values})
    fig, axes = plt.subplots(len(clients), len(pipelines), figsize=(7.05, 5.25),
                             sharex=True, sharey=False,
                             gridspec_kw={"hspace": 0.24, "wspace": 0.09})
    positions = list(range(len(loads)))
    width = 0.25
    offsets = {"nopin": -width, "pin": 0.0, "tmas": width}
    for ri, clients_count in enumerate(clients):
        for ci, pipeline in enumerate(pipelines):
            axis = axes[ri][ci]
            for configuration in ("nopin", "pin", "tmas"):
                raw_values = [values[(clients_count, pipeline, load)][configuration]
                              for load in loads]
                axis.bar([x + offsets[configuration] for x in positions], raw_values,
                         width=width, label=LABELS[configuration],
                         **STYLES[configuration])
            for x, load in zip(positions, loads):
                policies = values[(clients_count, pipeline, load)]
                annotate_tmas(axis, x + offsets["tmas"], policies)
            axis.set_yscale("log")
            panel_values = [value for load in loads
                            for value in values[(clients_count, pipeline, load)].values()]
            panel_min, panel_max = min(panel_values), max(panel_values)
            axis.set_ylim(panel_min / 1.18, panel_max * 1.90)
            axis.grid(axis="y", color="0.88", linewidth=0.45)
            axis.set_axisbelow(True)
            axis.spines["top"].set_visible(False)
            axis.spines["right"].set_visible(False)
            if ri == 0:
                axis.set_title(f"Pipeline {pipeline}", fontweight="bold")
            if ci == 0:
                axis.text(0.025, 0.93, f"C={clients_count}", transform=axis.transAxes,
                          ha="left", va="top", fontsize=6.7, fontweight="bold",
                          bbox=dict(facecolor="white", edgecolor="none", pad=0.8, alpha=0.8))
            if ri == len(clients) - 1:
                axis.set_xticks(positions, loads)
                axis.set_xlabel("Background load (%)")

    handles, labels = axes[0][0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="upper center", ncol=3, frameon=False,
               bbox_to_anchor=(0.54, 1.005))
    fig.text(0.995, 0.972, "TMAS label: B = vs best fixed; W = vs worst fixed (%)",
             ha="right", va="top", fontsize=6.2)
    fig.supylabel("Raw p99 latency (ms; lower is better)", x=0.012)
    architecture_label = "x86" if architecture == "x86" else "Arm"
    fig.suptitle(f"{architecture_label} {workload.capitalize()}: all 27 configurations",
                 y=1.035, fontsize=8.5, fontweight="bold")
    fig.subplots_adjust(left=0.095, right=0.995, bottom=0.09, top=0.90)
    plot_name = f"application-{architecture}-{workload}-detail.pdf"
    finish(fig, outdir / plot_name)


def plot_gapbs():
    selected = [r for r in rows if r["architecture"] == "arm" and r["workload"].startswith("gapbs-")]
    values = defaultdict(dict)
    for row in selected:
        key = (row["workload"], row["graph"], int(row["threads"]), int(row["stressors"]))
        values[key][row["configuration"]] = float(row["value"])
    workloads = ("gapbs-bfs", "gapbs-pr")
    graphs = ("kron14", "kron16", "kron18")
    fig, axes = plt.subplots(2, 3, figsize=(7.05, 4.15), sharex=True, sharey=False,
                             gridspec_kw={"hspace": 0.25, "wspace": 0.09})
    groups = [(stressors, threads) for stressors in range(4) for threads in (4, 8)]
    positions = list(range(len(groups)))
    width = 0.25
    offsets = {"nopin": -width, "pin": 0.0, "tmas": width}
    for ri, workload in enumerate(workloads):
        for ci, graph in enumerate(graphs):
            axis = axes[ri][ci]
            for configuration in ("nopin", "pin", "tmas"):
                raw_values = [values[(workload, graph, threads, stressors)][configuration]
                              for stressors, threads in groups]
                axis.bar([x + offsets[configuration] for x in positions], raw_values,
                         width=width, label=LABELS[configuration],
                         **STYLES[configuration])
            for x, (stressors, threads) in zip(positions, groups):
                policies = values[(workload, graph, threads, stressors)]
                annotate_tmas(axis, x + offsets["tmas"], policies, fontsize=3.9)
            axis.set_yscale("log")
            panel_values = [value for stressors, threads in groups
                            for value in values[(workload, graph, threads, stressors)].values()]
            panel_min, panel_max = min(panel_values), max(panel_values)
            axis.set_ylim(panel_min / 1.18, panel_max * 2.0)
            axis.set_xticks(positions,
                            [f"{s}\n{t}T" for s, t in groups], fontsize=5.2)
            axis.grid(axis="y", color="0.88", linewidth=0.45)
            axis.set_axisbelow(True)
            axis.spines["top"].set_visible(False)
            axis.spines["right"].set_visible(False)
            if ri == 0:
                axis.set_title(graph, fontweight="bold")
            if ci == 0:
                axis.set_ylabel("BFS" if workload.endswith("bfs") else "PageRank",
                                fontweight="bold")
            if ri == 1:
                axis.set_xlabel("CPU stressors / threads")
    handles, labels = axes[0][0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="upper center", ncol=3, frameon=False,
               bbox_to_anchor=(0.52, 1.005))
    fig.text(0.995, 0.969, "TMAS label: B = vs best fixed; W = vs worst fixed (%)",
             ha="right", va="top", fontsize=6.2)
    fig.supylabel("Raw execution time (ms; lower is better)", x=0.005)
    fig.suptitle("Arm GAPBS: all 48 graph/kernel/thread/load configurations",
                 y=1.035, fontsize=8.5, fontweight="bold")
    fig.subplots_adjust(left=0.095, right=0.995, bottom=0.12, top=0.88)
    finish(fig, outdir / "application-arm-gapbs-detail.pdf")


for arch in ("x86", "arm"):
    for service in ("redis", "memcached"):
        plot_service(arch, service)
plot_gapbs()
