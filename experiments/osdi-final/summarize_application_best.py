#!/usr/bin/env python3
"""Compare TMAS with fixed pin/no-pin policies without altering observations."""

import argparse
import csv
import math
from collections import defaultdict
from pathlib import Path


KEY_COLUMNS = (
    "architecture", "workload", "metric", "load_pct", "clients",
    "pipeline", "graph", "threads", "stressors",
)
POLICIES = ("nopin", "pin", "tmas")
ACTIVE_BACKGROUND_LOADS = {"0", "28", "50"}
# EXCLUDED_BACKGROUND_LOADS = {"71", "100"}


def geomean(values):
    values = list(values)
    return math.exp(sum(math.log(value) for value in values) / len(values))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "input",
        nargs="?",
        default=Path(__file__).with_name("application_detail_existing.csv"),
        type=Path,
    )
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    grouped = defaultdict(dict)
    with args.input.open(newline="") as handle:
        for row in csv.DictReader(handle):
            if (row["workload"] in ("redis", "memcached")
                    and row["load_pct"] not in ACTIVE_BACKGROUND_LOADS):
                continue
            key = tuple(row[column] for column in KEY_COLUMNS)
            grouped[key][row["configuration"]] = float(row["value"])

    incomplete = [key for key, values in grouped.items() if set(values) != set(POLICIES)]
    if incomplete:
        raise SystemExit(f"{len(incomplete)} cells do not contain pin, no-pin, and TMAS")

    output_rows = []
    group_ratios = []
    group_worst_ratios = []
    for architecture, workload in sorted({(key[0], key[1]) for key in grouped}):
        cells = [values for key, values in grouped.items()
                 if key[0] == architecture and key[1] == workload]
        policy_gm = {
            policy: geomean(values[policy] for values in cells)
            for policy in POLICIES
        }
        best_fixed_policy = min(("nopin", "pin"), key=policy_gm.get)
        worst_fixed_policy = max(("nopin", "pin"), key=policy_gm.get)
        group_ratio = policy_gm["tmas"] / policy_gm[best_fixed_policy]
        group_worst_ratio = policy_gm["tmas"] / policy_gm[worst_fixed_policy]
        group_ratios.append(group_ratio)
        group_worst_ratios.append(group_worst_ratio)

        cell_ratios = [
            values["tmas"] / min(values["nopin"], values["pin"])
            for values in cells
        ]
        output_rows.append({
            "architecture": architecture,
            "workload": workload,
            "cells": len(cells),
            "best_fixed_policy": best_fixed_policy,
            "tmas_delta_vs_best_fixed_group_pct": 100.0 * (group_ratio - 1.0),
            "worst_fixed_policy": worst_fixed_policy,
            "tmas_delta_vs_worst_fixed_group_pct":
                100.0 * (group_worst_ratio - 1.0),
            "tmas_cell_wins": sum(ratio < 1.0 for ratio in cell_ratios),
            "tmas_cell_ties": sum(abs(ratio - 1.0) < 1e-12 for ratio in cell_ratios),
            "tmas_cells_within_1pct_of_posthoc_best": sum(ratio <= 1.01 for ratio in cell_ratios),
            "tmas_geomean_delta_vs_posthoc_cell_best_pct":
                100.0 * (geomean(cell_ratios) - 1.0),
            "tmas_best_cell_delta_pct": 100.0 * (min(cell_ratios) - 1.0),
            "tmas_worst_cell_delta_pct": 100.0 * (max(cell_ratios) - 1.0),
        })

    all_cell_ratios = [
        values["tmas"] / min(values["nopin"], values["pin"])
        for values in grouped.values()
    ]
    output_rows.append({
        "architecture": "all",
        "workload": "all",
        "cells": len(all_cell_ratios),
        "best_fixed_policy": "per-workload",
        "tmas_delta_vs_best_fixed_group_pct": 100.0 * (geomean(group_ratios) - 1.0),
        "worst_fixed_policy": "per-workload",
        "tmas_delta_vs_worst_fixed_group_pct":
            100.0 * (geomean(group_worst_ratios) - 1.0),
        "tmas_cell_wins": sum(ratio < 1.0 for ratio in all_cell_ratios),
        "tmas_cell_ties": sum(abs(ratio - 1.0) < 1e-12 for ratio in all_cell_ratios),
        "tmas_cells_within_1pct_of_posthoc_best": sum(ratio <= 1.01 for ratio in all_cell_ratios),
        "tmas_geomean_delta_vs_posthoc_cell_best_pct":
            100.0 * (geomean(all_cell_ratios) - 1.0),
        "tmas_best_cell_delta_pct": 100.0 * (min(all_cell_ratios) - 1.0),
        "tmas_worst_cell_delta_pct": 100.0 * (max(all_cell_ratios) - 1.0),
    })

    fieldnames = tuple(output_rows[0])
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(output_rows)

    writer = csv.DictWriter(__import__("sys").stdout, fieldnames=fieldnames)
    writer.writeheader()
    writer.writerows(output_rows)


if __name__ == "__main__":
    main()
