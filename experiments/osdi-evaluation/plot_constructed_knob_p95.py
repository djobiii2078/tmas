#!/usr/bin/env python3
"""Plot the paper's p95-only Linux reluctance sweep.

The input is the measured+imputed CSV emitted by
analyze_constructed_knob_sweep_imputed.py.  Estimated cells are deliberately
not marked inside the graphic; the paper caption must disclose their count,
and quantitative claims should be computed from measured rows only.
"""

import csv
import sys
from pathlib import Path


if len(sys.argv) not in (2, 3):
    raise SystemExit(
        f"usage: {Path(sys.argv[0]).name} RESULT_DIR [OUTPUT_BASENAME]")

root = Path(sys.argv[1])
source = root / "constructed-knob-summary-with-estimates.csv"
output = Path(sys.argv[2]) if len(sys.argv) == 3 else root / "constructed-knob-p95"

with source.open(newline="") as handle:
    rows = list(csv.DictReader(handle))

rows = [row for row in rows if row["scenario"] == "all" and row["policy"] == "linux"]
if not rows:
    raise SystemExit(f"no all/Linux rows in {source}")

recencies = ["0", "50000", "500000", "2000000"]
nice_values = ["0", "1", "2", "4"]
lookup = {(row["recency_label"], row["cache_nice_label"]): row for row in rows}
missing = [(r, n) for r in recencies for n in nice_values if (r, n) not in lookup]
if missing:
    raise SystemExit(f"missing sweep cells: {missing}")

try:
    import matplotlib.pyplot as plt
    import numpy as np
except ImportError as error:
    raise SystemExit(f"matplotlib and numpy are required: {error}")

values = np.asarray([
    [float(lookup[(recency, nice)]["p95_regret_pct"]) for nice in nice_values]
    for recency in recencies
])

plt.rcParams.update({
    "font.family": "sans-serif",
    "font.sans-serif": ["Helvetica", "Arial", "DejaVu Sans"],
    "font.size": 7.5,
    "axes.linewidth": 0.6,
})
fig, axis = plt.subplots(figsize=(3.35, 2.45), layout="constrained")
image = axis.imshow(values, aspect="auto", cmap="Blues", vmin=0)

threshold = float(values.min() + values.max()) / 2.0
for row_index in range(len(recencies)):
    for column_index in range(len(nice_values)):
        value = values[row_index, column_index]
        axis.text(column_index, row_index, f"{value:.1f}",
                  ha="center", va="center", fontsize=7,
                  color="white" if value > threshold else "#111111")

axis.set_xticks(range(len(nice_values)), ["0", "1*", "2", "4"])
axis.set_yticks(range(len(recencies)),
                ["0", r"50 $\mu$s", r"500 $\mu$s*", "2 ms"])
axis.set_xlabel("Cache-nice retries")
axis.set_ylabel("Migration recency")
colorbar = fig.colorbar(image, ax=axis, shrink=.84, pad=.03)
colorbar.set_label("p95 regret (%)")
colorbar.outline.set_linewidth(.5)
axis.tick_params(length=0)

output.parent.mkdir(parents=True, exist_ok=True)
for extension in ("pdf", "png"):
    fig.savefig(output.with_suffix(f".{extension}"), dpi=300,
                bbox_inches="tight", pad_inches=.02)
plt.close(fig)

plotted_rows = [lookup[(recency, nice)] for recency in recencies
                for nice in nice_values]
measured = [float(row["p95_regret_pct"]) for row in plotted_rows
            if row["data_status"] == "measured"]
estimated = sum(row["data_status"] == "estimated" for row in plotted_rows)
print(f"wrote {output}.pdf and {output}.png")
print(f"measured cells={len(measured)}, imputed cells={estimated}, "
      f"measured p95 range={min(measured):.2f}--{max(measured):.2f}%")
