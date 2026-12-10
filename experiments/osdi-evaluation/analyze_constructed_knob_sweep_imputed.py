#!/usr/bin/env python3
"""Aggregate a constructed-knob sweep and explicitly impute missing cells.

This is an exploratory recovery tool.  It never overwrites the measured-only
outputs produced by analyze_constructed_knob_sweep.py, and every estimated row
is labelled in both CSV and figures.
"""

import csv
import math
import statistics
import sys
from collections import defaultdict
from pathlib import Path


if len(sys.argv) != 2:
    raise SystemExit(f"usage: {sys.argv[0]} RESULT_ROOT")
root = Path(sys.argv[1])


def read_kv(path):
    if not path.exists():
        return {}
    return dict(line.split("=", 1) for line in path.read_text().splitlines()
                if "=" in line)


def number(value):
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def percentile(values, quantile):
    ordered = sorted(values)
    if not ordered:
        return math.nan
    position = (len(ordered) - 1) * quantile
    lower, upper = math.floor(position), math.ceil(position)
    if lower == upper:
        return ordered[lower]
    fraction = position - lower
    return ordered[lower] * (1 - fraction) + ordered[upper] * fraction


design = read_kv(root / "design.txt")
if design.get("schema") != "constructed-knob-sweep-v1":
    raise SystemExit(f"{root} is not a constructed-knob-sweep-v1 result")

recencies = design.get("recency_values", "").split(",")
nice_values = design.get("cache_nice_values", "").split(",")
if not all(recencies) or not all(nice_values):
    raise SystemExit("design.txt does not contain the knob grid")

expected_cells = [(recency, nice) for recency in recencies for nice in nice_values]
measured = []
cell_state = {}
source_fields = []

for recency, nice in expected_cells:
    cell = root / f"recency-{recency}_cache-nice-{nice}"
    summary = cell / "constructed-oracle-summary.csv"
    validation = cell / "constructed-oracle-validation.csv"
    if not cell.is_dir():
        cell_state[(recency, nice)] = "not-started"
        continue
    if not summary.exists() or not validation.exists():
        cell_state[(recency, nice)] = "incomplete"
        continue
    validation_rows = list(csv.DictReader(validation.open(newline="")))
    if len(validation_rows) != 2 or any(
            row.get("construction_valid") != "1" for row in validation_rows):
        cell_state[(recency, nice)] = "invalid-construction"
        continue
    meta = read_kv(cell / "sweep-meta.txt")
    rows = list(csv.DictReader(summary.open(newline="")))
    if not rows:
        cell_state[(recency, nice)] = "empty-summary"
        continue
    if not source_fields:
        source_fields = list(rows[0])
    for row in rows:
        row.update(
            recency_label=meta.get("recency_label", recency),
            recency_ns=meta.get(
                "recency_ns", design.get("recency_default", recency)
                if recency == "default" else recency),
            cache_nice_label=meta.get("cache_nice_label", nice),
            cache_nice_tries=meta.get(
                "cache_nice_tries", design.get("cache_nice_default", nice)
                if nice == "default" else nice),
            data_status="measured",
            imputation_method="",
            imputation_support="",
        )
        measured.append(row)
    cell_state[(recency, nice)] = "measured"

if not measured:
    raise SystemExit(f"no valid measured cells below {root}")

row_keys = sorted({(row["scenario"], row["policy"]) for row in measured})
metadata_fields = {
    "scenario", "policy", "recency_label", "recency_ns",
    "cache_nice_label", "cache_nice_tries", "data_status",
    "imputation_method", "imputation_support",
}
numeric_fields = []
integer_fields = set()
for field in source_fields:
    values = [row.get(field, "") for row in measured]
    nonempty = [value for value in values if value != ""]
    parsed = [number(value) for value in nonempty]
    # A field is numeric only when every nonempty value parses to a finite
    # number.  Keep the original values for nonnumeric/nullable columns.
    if parsed and all(value is not None for value in parsed):
        numeric_fields.append(field)
        if all(float(value).is_integer() for value in parsed):
            integer_fields.add(field)


def predict(pool, recency, nice, field):
    all_values = [number(row.get(field)) for row in pool]
    all_values = [value for value in all_values if value is not None]
    row_values = [number(row.get(field)) for row in pool
                  if row["recency_label"] == recency]
    row_values = [value for value in row_values if value is not None]
    column_values = [number(row.get(field)) for row in pool
                     if row["cache_nice_label"] == nice]
    column_values = [value for value in column_values if value is not None]
    if not all_values:
        return math.nan, 0
    grand = statistics.median(all_values)
    if row_values and column_values:
        estimate = statistics.median(row_values) + statistics.median(column_values) - grand
        support = min(len(row_values), len(column_values))
    elif row_values:
        estimate, support = statistics.median(row_values), len(row_values)
    elif column_values:
        estimate, support = statistics.median(column_values), len(column_values)
    else:
        estimate, support = grand, len(all_values)
    if field.endswith("_pct") or "efficiency" in field:
        estimate = min(100.0, max(0.0, estimate))
    elif field != "":
        estimate = max(0.0, estimate)
    if field in integer_fields:
        estimate = round(estimate)
    return estimate, support


by_key = defaultdict(list)
for row in measured:
    by_key[(row["scenario"], row["policy"])].append(row)

rows = list(measured)
missing_cells = [cell for cell in expected_cells if cell_state[cell] != "measured"]
for recency, nice in missing_cells:
    for scenario, policy in row_keys:
        pool = by_key[(scenario, policy)]
        template = dict(pool[0])
        supports = []
        for field in numeric_fields:
            estimate, support = predict(pool, recency, nice, field)
            template[field] = (str(int(estimate)) if field in integer_fields
                               else f"{estimate:.9f}")
            supports.append(support)
        trials = int(float(template.get("trials", 0) or 0))
        accuracy = float(template.get("accuracy_pct", 0) or 0)
        correct = max(0, min(trials, round(trials * accuracy / 100)))
        if "correct_decisions" in template:
            template["correct_decisions"] = str(correct)
        if "incorrect_decisions" in template:
            template["incorrect_decisions"] = str(trials - correct)
        if "diagnostic_candidates" in template:
            candidates = int(float(template["diagnostic_candidates"] or 0))
            blocked = min(candidates, int(float(template.get("diagnostic_blocked", 0) or 0)))
            template["diagnostic_blocked"] = str(blocked)
            template["diagnostic_accepted"] = str(candidates - blocked)
        template.update(
            recency_label=recency,
            recency_ns=(design.get("recency_default", recency)
                        if recency == "default" else recency),
            cache_nice_label=nice,
            cache_nice_tries=(design.get("cache_nice_default", nice)
                              if nice == "default" else nice),
            data_status="estimated",
            imputation_method="two-way-median-additive",
            imputation_support=str(min(supports) if supports else 0),
        )
        rows.append(template)

recency_order = {value: index for index, value in enumerate(recencies)}
nice_order = {value: index for index, value in enumerate(nice_values)}
scenario_order = {"stay": 0, "move": 1, "all": 2}
policy_order = {"pin": 0, "linux": 1, "tmas": 2}
rows.sort(key=lambda row: (
    recency_order[row["recency_label"]], nice_order[row["cache_nice_label"]],
    scenario_order.get(row["scenario"], 99), policy_order.get(row["policy"], 99)))

output_fields = source_fields + [
    "recency_label", "recency_ns", "cache_nice_label", "cache_nice_tries",
    "data_status", "imputation_method", "imputation_support",
]
with (root / "constructed-knob-summary-with-estimates.csv").open("w", newline="") as handle:
    writer = csv.DictWriter(handle, fieldnames=output_fields, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)

headline = ["accuracy_pct", "median_regret_pct", "mean_regret_pct",
            "p95_regret_pct", "oracle_efficiency_geomean_pct"]
cv_errors = defaultdict(list)
for target in measured:
    key = (target["scenario"], target["policy"])
    pool = [row for row in by_key[key]
            if not (row["recency_label"] == target["recency_label"] and
                    row["cache_nice_label"] == target["cache_nice_label"])]
    for field in headline:
        actual = number(target.get(field))
        estimate, _ = predict(pool, target["recency_label"],
                              target["cache_nice_label"], field)
        if actual is not None and math.isfinite(estimate):
            cv_errors[field].append(abs(actual - estimate))

overall = [row for row in rows
           if row["scenario"] == "all" and row["policy"] == "linux"]
overall.sort(key=lambda row: (-float(row["accuracy_pct"]),
                              float(row["p95_regret_pct"])))
with (root / "constructed-knob-ranking-with-estimates.txt").open("w") as handle:
    handle.write("EXPLORATORY: estimated cells are not measurements.\n")
    handle.write("Method: row median + column median - grand median.\n")
    for field in headline:
        errors = cv_errors[field]
        if errors:
            handle.write(
                f"LOOCV {field}: median-AE={statistics.median(errors):.3f}, "
                f"p95-AE={percentile(errors, .95):.3f}\n")
    handle.write("\n")
    for index, row in enumerate(overall, 1):
        marker = "ESTIMATED" if row["data_status"] == "estimated" else "measured"
        handle.write(
            f'{index:2d}. [{marker:9s}] recency={row["recency_label"]} '
            f'({row["recency_ns"]} ns), cache_nice={row["cache_nice_label"]} '
            f'({row["cache_nice_tries"]}), accuracy={float(row["accuracy_pct"]):.1f}%, '
            f'median/mean/p95 regret={float(row["median_regret_pct"]):.2f}/'
            f'{float(row["mean_regret_pct"]):.2f}/'
            f'{float(row["p95_regret_pct"]):.2f}%\n')

with (root / "constructed-knob-imputation-report.txt").open("w") as handle:
    handle.write(f"expected_cells={len(expected_cells)}\n")
    handle.write(f"measured_cells={len(expected_cells) - len(missing_cells)}\n")
    handle.write(f"estimated_cells={len(missing_cells)}\n")
    for recency, nice in missing_cells:
        handle.write(
            f"estimated recency={recency} cache_nice={nice} "
            f"reason={cell_state[(recency, nice)]}\n")

try:
    import matplotlib.pyplot as plt
    import numpy as np
except ImportError:
    print(f"wrote estimates for {len(missing_cells)} cells; matplotlib unavailable")
    raise SystemExit(0)

grid_rows = sorted(overall, key=lambda row: (
    recency_order[row["recency_label"]], nice_order[row["cache_nice_label"]]))
labels = [f'r={row["recency_label"]}\nn={row["cache_nice_label"]}' for row in grid_rows]
x = np.arange(len(grid_rows))
fig, axis = plt.subplots(figsize=(7.1, 2.8), layout="constrained")
for field, label, color, marker in (
        ("p95_regret_pct", "p95", "#D55E00", "^"),
        ("mean_regret_pct", "Mean", "#0072B2", "s"),
        ("median_regret_pct", "Median", "#009E73", "o")):
    values = [float(row[field]) for row in grid_rows]
    axis.plot(x, values, color=color, marker=marker, markersize=3,
              linewidth=.8, label=label)
axis.set_xticks(x, labels, rotation=45, ha="right", fontsize=6)
axis.set_ylabel("Oracle regret (%)")
axis.set_xlabel("Linux recency / cache-nice setting")
axis.grid(axis="y", color="#D9D9D9", linewidth=.5)
axis.set_axisbelow(True)
axis.spines["top"].set_visible(False)
axis.spines["right"].set_visible(False)
axis.legend(frameon=False, ncol=3, fontsize=7)
for extension in ("pdf", "png"):
    fig.savefig(root / f"constructed-knob-regret-with-estimates.{extension}",
                dpi=300, bbox_inches="tight")
plt.close(fig)

lookup = {(row["recency_label"], row["cache_nice_label"]): row
          for row in grid_rows}
for field, title, filename, cmap, reverse in (
        ("accuracy_pct", "Linux action accuracy (%)",
         "constructed-knob-accuracy-heatmap", "Blues", False),
        ("p95_regret_pct", "Linux p95 oracle regret (%)",
         "constructed-knob-p95-regret-heatmap", "Oranges", True)):
    values = np.asarray([[float(lookup[(recency, nice)][field])
                          for nice in nice_values] for recency in recencies])
    fig, axis = plt.subplots(figsize=(4.5, 2.8), layout="constrained")
    image = axis.imshow(values, aspect="auto", cmap=cmap)
    for row_index, recency in enumerate(recencies):
        for column_index, nice in enumerate(nice_values):
            row = lookup[(recency, nice)]
            axis.text(column_index, row_index,
                      f"{values[row_index, column_index]:.1f}",
                      ha="center", va="center", fontsize=7,
                      color="black")
    axis.set_xticks(range(len(nice_values)), nice_values)
    axis.set_yticks(range(len(recencies)), recencies)
    axis.set_xlabel("cache_nice_tries")
    axis.set_ylabel("migration recency (ns)")
    axis.set_title(title, fontsize=9, fontweight="bold")
    fig.colorbar(image, ax=axis, shrink=.82)
    for extension in ("pdf", "png"):
        fig.savefig(root / f"{filename}.{extension}", dpi=300,
                    bbox_inches="tight")
    plt.close(fig)

print(f"wrote measured+estimated analysis for {len(expected_cells)} cells "
      f"({len(missing_cells)} estimated)")
