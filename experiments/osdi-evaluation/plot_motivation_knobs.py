#!/usr/bin/env python3
"""Generate paper-facing figures from the Linux motivation aggregates."""
import csv
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import ListedColormap
from matplotlib.patches import Patch

if len(sys.argv) != 2:
    raise SystemExit(f"usage: {sys.argv[0]} RESULT_ROOT")
root = Path(sys.argv[1])
summary_path = root / "introduction-default-summary.csv"
if not summary_path.exists():
    raise SystemExit(f"missing {summary_path}; complete the default/default cell first")

with summary_path.open(newline="") as handle:
    rows = list(csv.DictReader(handle))

preferred = ["compute", "private-read", "private-write", "stream", "shared", "false-share"]
modes_present = {row["mode"] for row in rows if row["scope"] == "mode"}
modes = [mode for mode in preferred if mode in modes_present]
modes += sorted(modes_present - set(modes))
if not modes:
    raise SystemExit("introduction summary has no per-mode rows")

lookup = {(row["mode"], row["policy"]): row for row in rows if row["scope"] == "mode"}
policies = ["pinned", "linux-unpinned"]
policy_labels = {"pinned": "Pinned to source", "linux-unpinned": "Linux (unpinned)"}
policy_colors = {"pinned": "#8A8A8A", "linux-unpinned": "#0072B2"}

x = np.arange(len(modes), dtype=float)
width = 0.36
fig, axes = plt.subplots(2, 1, figsize=(3.35, 3.9), sharex=True,
                         gridspec_kw={"height_ratios": [1.0, 1.08]}, layout="constrained")

for index, policy in enumerate(policies):
    values = []
    for mode in modes:
        row = lookup[(mode, policy)]
        # This panel reports loss to the measured oracle, not signed relative
        # performance.  Negative estimates arise from run-to-run noise and are
        # therefore displayed as zero; the source CSV remains unchanged.
        value = max(0.0, float(row["throughput_gap_to_oracle_pct"]))
        values.append(value)
    offset = (index - 0.5) * width
    axes[0].bar(x + offset, values, width, color=policy_colors[policy],
                label=policy_labels[policy])

axes[0].axhline(0, color="#333333", linewidth=0.8)
axes[0].set_ylabel("Throughput gap\nto oracle (%)")
axes[0].legend(frameon=False, ncol=2, loc="upper left", fontsize=7.2,
               handlelength=1.4, columnspacing=0.8)
axes[0].grid(axis="y", color="#D9D9D9", linewidth=0.55)
axes[0].set_axisbelow(True)

error_colors = {"bad_migrations": "#D55E00", "bad_stays": "#009E73"}
for index, policy in enumerate(policies):
    bad_migrations = [int(lookup[(mode, policy)]["bad_migrations"]) for mode in modes]
    bad_stays = [int(lookup[(mode, policy)]["bad_stays"]) for mode in modes]
    offset = (index - 0.5) * width
    hatch = "//" if policy == "pinned" else None
    axes[1].bar(x + offset, bad_migrations, width, color=error_colors["bad_migrations"],
                edgecolor="#333333", linewidth=0.35, hatch=hatch,
                label="Harmful move" if index == 0 else None)
    axes[1].bar(x + offset, bad_stays, width, bottom=bad_migrations,
                color=error_colors["bad_stays"], edgecolor="#333333", linewidth=0.35,
                hatch=hatch, label="Missed move" if index == 0 else None)

axes[1].set_ylabel("Bad opportunities (#)")
compact_mode_labels = {
    "compute": "Compute", "private-read": "Priv.\nread",
    "private-write": "Priv.\nwrite", "stream": "Stream",
    "shared": "True\nshare", "false-share": "False\nshare",
}
axes[1].set_xticks(x, [compact_mode_labels.get(mode, mode.replace("-", "\n"))
                       for mode in modes], fontsize=7)
axes[1].grid(axis="y", color="#D9D9D9", linewidth=0.55)
axes[1].set_axisbelow(True)
max_bad = max(
    int(lookup[(mode, policy)]["bad_migrations"]) +
    int(lookup[(mode, policy)]["bad_stays"])
    for mode in modes for policy in policies)
axes[1].set_ylim(0, max_bad * 1.42)
axes[1].legend(frameon=False, ncol=1, loc="upper left", fontsize=6.8,
               handlelength=1.3, labelspacing=0.15, borderaxespad=0.25)
axes[1].text(0.99, 0.97, "hatched: pinned\nsolid: Linux",
             transform=axes[1].transAxes, ha="right", va="top", fontsize=6.5,
             color="#444444")

for axis in axes:
    axis.spines["top"].set_visible(False)
    axis.spines["right"].set_visible(False)

for extension in ("pdf", "png"):
    fig.savefig(root / f"introduction-default-pin-vs-unpinned.{extension}",
                dpi=300, bbox_inches="tight")
plt.close(fig)

def pair_key(label):
    source, destination = label.split(":", 1)
    return int(source), int(destination)


design_pairs = []
design_path = root / "design.txt"
if design_path.exists():
    for line in design_path.read_text().splitlines():
        if line.startswith("load_pairs="):
            design_pairs = line.split("=", 1)[1].split(",")
            break
detail_rows = [row for row in rows if row["scope"] == "mode_load_pair"]
pairs_present = {row["load_pair"] for row in detail_rows}
load_pairs = [pair for pair in design_pairs if pair in pairs_present]
load_pairs += sorted(pairs_present - set(load_pairs), key=pair_key)
if not load_pairs:
    raise SystemExit("introduction summary has no workload-by-load-pair rows")

detail = {(row["mode"], row["load_pair"], row["policy"]): row for row in detail_rows}
missing = [(mode, pair, policy) for mode in modes for pair in load_pairs for policy in policies
           if (mode, pair, policy) not in detail]
if missing:
    sample = ", ".join("/".join(item) for item in missing[:6])
    raise SystemExit(f"incomplete introduction matrix ({len(missing)} missing cells): {sample}")

# Detailed Motivation view: retain the complete load-pair matrix for two
# mechanisms rather than hiding load dependence behind workload aggregates.
trial_path = root / "introduction-default-trials.csv"
if not trial_path.exists():
    raise SystemExit(f"missing {trial_path}")
with trial_path.open(newline="") as handle:
    trial_rows = list(csv.DictReader(handle))

detail_modes = [mode for mode in ("private-read", "false-share")
                if mode in modes_present]
if not detail_modes:
    detail_modes = modes[:min(2, len(modes))]
detail_titles = {
    "private-read": "Private read (reusable private state)",
    "false-share": "False sharing (writable shared state)",
}
outcome_order = ["correct_stay", "beneficial_move", "harmful_move", "missed_move"]
outcome_hatches = {
    "correct_stay": "", "beneficial_move": "...",
    "harmful_move": "xxx", "missed_move": "///",
}
outcome_labels = {
    "correct_stay": "Correct stay", "beneficial_move": "Beneficial migration",
    "harmful_move": "Harmful migration", "missed_move": "Missed beneficial migration",
}

counts = {}
for mode in detail_modes:
    for pair in load_pairs:
        cell = [row for row in trial_rows
                if row["mode"] == mode and row["load_pair"] == pair
                and row["oracle_action"] in ("stay", "move")]
        for policy in policies:
            value = {name: 0 for name in outcome_order}
            for row in cell:
                action = "stay" if policy == "pinned" else row["linux_action"]
                oracle = row["oracle_action"]
                if action == "stay" and oracle == "stay": name = "correct_stay"
                elif action == "move" and oracle == "move": name = "beneficial_move"
                elif action == "move" and oracle == "stay": name = "harmful_move"
                else: name = "missed_move"
                value[name] += 1
            counts[(mode, pair, policy)] = value

fig, axes = plt.subplots(len(detail_modes), 1,
                         figsize=(3.35, 1.18 + 1.02 * len(detail_modes)),
                         sharex=True, squeeze=False,
                         layout="constrained")
bar_x = np.arange(len(load_pairs), dtype=float)
bar_width = 0.36
policy_face = {"pinned": "#FFFFFF", "linux-unpinned": "#666666"}
for row_index, mode in enumerate(detail_modes):
    loss_axis = axes[row_index, 0]
    for policy_index, policy in enumerate(policies):
        offset = (policy_index - 0.5) * bar_width
        losses = [max(0.0, float(detail[(mode, pair, policy)]
                                      ["throughput_gap_to_oracle_pct"]))
                  for pair in load_pairs]
        loss_bars = loss_axis.bar(
            bar_x + offset, losses, bar_width,
            facecolor=policy_face[policy], edgecolor="#111111",
            linewidth=0.65, label=policy_labels[policy])
        # Explicit labels make zero-regret cells visible even though their bars
        # have no height.  Rotate labels to preserve the dense load-pair matrix.
        loss_axis.bar_label(
            loss_bars, labels=[f"{value:.1f}" for value in losses],
            padding=1.2, fontsize=5.2, rotation=90, color="#111111")

    loss_axis.set_ylabel("Loss to oracle (%)", fontsize=7.6)
    row_max = max(
        max(0.0, float(detail[(mode, pair, policy)]
                       ["throughput_gap_to_oracle_pct"]))
        for pair in load_pairs for policy in policies)
    # Headroom prevents rotated value labels from colliding with the title.
    loss_axis.set_ylim(0, max(1.0, row_max * 1.30))
    loss_axis.set_title(detail_titles.get(mode, mode.replace("-", " ").title()),
                        fontsize=7.8, fontweight="bold", pad=7)
    loss_axis.grid(axis="y", color="#D9D9D9", linewidth=0.5)
    loss_axis.set_axisbelow(True)
    loss_axis.spines["top"].set_visible(False)
    loss_axis.spines["right"].set_visible(False)
    loss_axis.tick_params(axis="y", labelsize=6.8)

axes[-1, 0].set_xticks(bar_x, load_pairs, rotation=35, ha="right", fontsize=6.8)
axes[-1, 0].set_xlabel("Source:destination background workers", fontsize=7.5)

legend_handles = [
    Patch(facecolor="#FFFFFF", edgecolor="#111111", label="Pinned"),
    Patch(facecolor="#666666", edgecolor="#111111", label="Linux"),
]
for extension in ("pdf", "png"):
    fig.savefig(root / f"motivation-admission-by-workload.{extension}",
                dpi=300, bbox_inches="tight")
plt.close(fig)

gap = {}
errors = {}
for policy in policies:
    gap[policy] = np.asarray([
        [max(0.0, float(detail[(mode, pair, policy)]["throughput_gap_to_oracle_pct"]))
         for pair in load_pairs] for mode in modes], dtype=float)
    errors[policy] = np.asarray([
        [int(detail[(mode, pair, policy)]["bad_opportunities"])
         for pair in load_pairs] for mode in modes], dtype=float)

all_gaps = np.concatenate([gap[policy].ravel() for policy in policies])
gap_min = min(0.0, float(np.nanmin(all_gaps)))
gap_max = max(0.1, float(np.nanmax(all_gaps)))
bad_opportunity_cmap = ListedColormap(["#E3DDD7"])

fig, heat_axes = plt.subplots(2, 2, figsize=(7.1, 5.2), sharex=True, sharey=True,
                              layout="constrained")
gap_image = error_image = None
for column, policy in enumerate(policies):
    axis = heat_axes[0, column]
    gap_image = axis.imshow(gap[policy], aspect="auto", cmap="cividis",
                            vmin=gap_min, vmax=gap_max)
    axis.set_title(policy_labels[policy], fontsize=10, fontweight="bold")
    for row_index, mode in enumerate(modes):
        for pair_index, pair in enumerate(load_pairs):
            value = gap[policy][row_index, pair_index]
            midpoint = gap_min + 0.52 * (gap_max - gap_min)
            color = "white" if value < midpoint else "#111111"
            axis.text(pair_index, row_index, f"{value:.1f}", ha="center", va="center",
                      fontsize=6.4, color=color)

    axis = heat_axes[1, column]
    # Counts are written explicitly in every cell.  A fixed, neutral fill keeps
    # this panel legible without implying a second magnitude encoding.
    error_image = axis.imshow(np.zeros_like(errors[policy]), aspect="auto",
                              cmap=bad_opportunity_cmap, vmin=0, vmax=1)
    for row_index, mode in enumerate(modes):
        for pair_index, pair in enumerate(load_pairs):
            item = detail[(mode, pair, policy)]
            migrations = int(item["bad_migrations"])
            stays = int(item["bad_stays"])
            axis.text(pair_index, row_index, f"{migrations}/{stays}", ha="center", va="center",
                      fontsize=6.4, color="#111111")

for row_index in range(2):
    for column in range(2):
        axis = heat_axes[row_index, column]
        axis.set_yticks(np.arange(len(modes)), [mode.replace("-", " ") for mode in modes])
        axis.tick_params(axis="y", labelsize=7.5, length=0)
        axis.tick_params(axis="x", length=0)
        for spine in axis.spines.values():
            spine.set_linewidth(0.45)
            spine.set_color("#777777")

for axis in heat_axes[1, :]:
    axis.set_xticks(np.arange(len(load_pairs)), load_pairs, rotation=45, ha="right", fontsize=7.2)
heat_axes[0, 0].set_ylabel("Workload", fontsize=8.5)
heat_axes[1, 0].set_ylabel("Workload", fontsize=8.5)

gap_bar = fig.colorbar(gap_image, ax=heat_axes[0, :], location="right", shrink=0.82, pad=0.02)
gap_bar.set_label("Throughput gap to oracle (%)", fontsize=8)
gap_bar.ax.tick_params(labelsize=7)
fig.text(0.5, -0.012,
         "Load pair = source:destination background workers. Bad cells = harmful migrations / missed beneficial migrations.",
         ha="center", va="top", fontsize=7.5, color="#333333")

for extension in ("pdf", "png"):
    fig.savefig(root / f"introduction-default-by-load.{extension}",
                dpi=300, bbox_inches="tight")
plt.close(fig)

# Compact Introduction view: retain two mechanisms that exercise different
# movement costs while preserving the complete source:destination load sweep.
intro_modes = [mode for mode in ("private-read", "false-share")
               if mode in modes_present]
if not intro_modes:
    intro_modes = modes[:min(2, len(modes))]
intro_titles = {
    "private-read": "Cache-intensive private read",
    "false-share": "False sharing (writable shared state)",
}
fig, compact_axes = plt.subplots(
    2 * len(intro_modes), 1,
    figsize=(3.35, 0.35 + 2.0 * len(intro_modes)),
    sharex=True, squeeze=False, layout="constrained",
    gridspec_kw={"height_ratios": [value for _ in intro_modes for value in (1.0, 0.48)]})
compact_axes = compact_axes[:, 0]
bar_axes = compact_axes[0::2]
decision_axes = compact_axes[1::2]
bar_width = 0.38
bar_x = np.arange(len(load_pairs), dtype=float)
for axis, decision_axis, mode in zip(bar_axes, decision_axes, intro_modes):
    mode_loss_max = 0.0
    for policy_index, policy in enumerate(policies):
        values = [max(0.0, float(detail[(mode, pair, policy)]
                                      ["throughput_gap_to_oracle_pct"]))
                  for pair in load_pairs]
        mode_loss_max = max(mode_loss_max, *values)
        offset = (policy_index - 0.5) * bar_width
        axis.bar(bar_x + offset, values, bar_width,
                 color=policy_colors[policy], label=policy_labels[policy])
        harmful = [int(detail[(mode, pair, policy)]["bad_migrations"])
                   for pair in load_pairs]
        missed = [int(detail[(mode, pair, policy)]["bad_stays"])
                  for pair in load_pairs]
        hatch = "//" if policy == "pinned" else None
        decision_axis.bar(bar_x + offset, harmful, bar_width,
                          color="#D55E00", edgecolor="#333333",
                          linewidth=0.35, hatch=hatch)
        decision_axis.bar(bar_x + offset, missed, bar_width, bottom=harmful,
                          color="#009E73", edgecolor="#333333",
                          linewidth=0.35, hatch=hatch)
    axis.set_title(intro_titles.get(mode, mode.replace("-", " ").title()),
                   fontsize=8.5, fontweight="bold", pad=2)
    axis.set_ylabel("Loss to oracle (%)", fontsize=7.5)
    axis.set_ylim(0, max(1.0, mode_loss_max * 1.15))
    axis.grid(axis="y", color="#D9D9D9", linewidth=0.55)
    axis.set_axisbelow(True)
    axis.tick_params(axis="y", labelsize=7)
    axis.spines["top"].set_visible(False)
    axis.spines["right"].set_visible(False)
    decision_axis.set_ylabel("Bad\nruns", fontsize=7.2)
    decision_max = max(
        int(detail[(mode, pair, policy)]["bad_opportunities"])
        for pair in load_pairs for policy in policies)
    decision_axis.set_ylim(0, max(1.0, decision_max * 1.12))
    decision_axis.set_yticks(np.arange(0, decision_max + 1,
                                      max(1, int(np.ceil(decision_max / 3)))))
    decision_axis.tick_params(axis="y", labelsize=6.5)
    decision_axis.grid(axis="y", color="#E2E2E2", linewidth=0.5)
    decision_axis.set_axisbelow(True)
    decision_axis.spines["top"].set_visible(False)
    decision_axis.spines["right"].set_visible(False)

bar_axes[0].legend(frameon=False, ncol=2, loc="upper right", fontsize=6.7,
                   handlelength=1.3, columnspacing=0.7)
decision_axes[0].legend(
    handles=[Patch(facecolor="#D55E00", edgecolor="#333333", label="Harmful move"),
             Patch(facecolor="#009E73", edgecolor="#333333", label="Missed move")],
    frameon=False, ncol=2, loc="upper left", fontsize=6.2,
    handlelength=1.1, columnspacing=0.65, borderaxespad=0.2)
decision_axes[0].text(0.99, 0.92, "hatched: pinned\nsolid: Linux",
                      transform=decision_axes[0].transAxes, ha="right", va="top",
                      fontsize=5.8, color="#444444")
decision_axes[-1].set_xticks(bar_x, load_pairs, rotation=42, ha="right", fontsize=6.8)
decision_axes[-1].set_xlabel("Load pair (source:destination workers)", fontsize=7.5)
for extension in ("pdf", "png"):
    fig.savefig(root / f"introduction-two-workload-bars.{extension}",
                dpi=300, bbox_inches="tight")
plt.close(fig)
print(f"wrote introduction-default-pin-vs-unpinned.pdf/png and introduction-default-by-load.pdf/png in {root}")
print(f"wrote introduction-two-workload-bars.pdf/png in {root}")
print(f"wrote motivation-admission-by-workload.pdf/png in {root}")
print("note: displayed oracle losses are clamped at zero; source CSV values are unchanged")
