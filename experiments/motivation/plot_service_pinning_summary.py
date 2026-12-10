#!/usr/bin/env python3
"""Build the motivation ECDF directly from Table 2 in 4-results.tex."""

import csv
import re
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np


def parse_results_table(path):
    text = Path(path).read_text()
    try:
        block = text.split(r"\label{tab:results_perf}", 1)[1].split(
            r"\bottomrule", 1
        )[0]
    except IndexError as error:
        raise SystemExit("cannot locate tab:results_perf") from error

    load = None
    records = []
    for line in block.splitlines():
        match = re.search(r"\\multirow\{9\}\{\*\}\{(\d+)\}", line)
        if match:
            load = int(match.group(1))
            continue
        if not line.lstrip().startswith("&"):
            continue
        fields = [field.strip() for field in line.split(r"\\", 1)[0].split("&")[1:]]
        if len(fields) != 8 or load is None:
            continue
        try:
            clients, pipeline = map(int, fields[:2])
            values = list(map(float, fields[2:]))
        except ValueError:
            continue
        mem_nopin, mem_pin, _, redis_nopin, redis_pin, _ = values
        records.extend(
            [
                {
                    "service": "Memcached",
                    "load": load,
                    "clients": clients,
                    "pipeline": pipeline,
                    "nopin_ms": mem_nopin,
                    "pin_ms": mem_pin,
                    "pin_over_nopin": mem_pin / mem_nopin,
                },
                {
                    "service": "Redis",
                    "load": load,
                    "clients": clients,
                    "pipeline": pipeline,
                    "nopin_ms": redis_nopin,
                    "pin_ms": redis_pin,
                    "pin_over_nopin": redis_pin / redis_nopin,
                },
            ]
        )
    expected = 2 * 5 * 3 * 3
    if len(records) != expected:
        raise SystemExit(f"expected {expected} service records, found {len(records)}")
    return records


table_path, figure_path = sys.argv[1:3]
csv_path = sys.argv[3] if len(sys.argv) > 3 else None
records = parse_results_table(table_path)

if csv_path:
    with open(csv_path, "w", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=records[0].keys())
        writer.writeheader()
        writer.writerows(records)

fig, ax = plt.subplots(figsize=(3.45, 2.15))
styles = {
    "Memcached": ("#0072B2", "o"),
    "Redis": ("#D55E00", "s"),
}
for service, (color, marker) in styles.items():
    values = np.sort(
        [record["pin_over_nopin"] for record in records if record["service"] == service]
    )
    ecdf = np.arange(1, len(values) + 1) / len(values)
    ax.step(values, ecdf, where="post", color=color, linewidth=1.45, label=service)
    ax.scatter(values[::4], ecdf[::4], color=color, marker=marker, s=10, zorder=3)

ax.axvline(1, color="#333333", linestyle="--", linewidth=0.9)
ax.set_xscale("log")
ax.set_xlim(0.09, 8.2)
ax.set_ylim(0, 1.02)
ax.set_xlabel("Normalized p99: pin / nopin")
ax.set_ylabel("Fraction of configurations")
ax.text(0.12, 0.04, "pin better", fontsize=7, color="#555555")
ax.text(2.7, 0.04, "nopin better", fontsize=7, color="#555555")
ax.grid(axis="y", color="#dddddd", linewidth=0.55)
ax.legend(frameon=False, fontsize=7.5, loc="upper left")
ax.tick_params(labelsize=7.5)
fig.tight_layout(pad=0.45)
fig.savefig(figure_path, bbox_inches="tight")
