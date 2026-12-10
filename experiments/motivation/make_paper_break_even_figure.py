#!/usr/bin/env python3
import csv, glob, os, re, statistics, sys
import matplotlib.pyplot as plt

root, output = sys.argv[1:3]
paired = list(csv.DictReader(open(os.path.join(root, "paired-comparisons.csv"))))
loads = [0, 1, 2, 4]

def quartiles(values):
    values = sorted(values)
    med = statistics.median(values)
    q1 = values[int(.25 * (len(values) - 1))]
    q3 = values[int(.75 * (len(values) - 1))]
    return med, med - q1, q3 - med

immediate, steady = [], []
for load in loads:
    for horizon, target in (("immediate", immediate), ("steady", steady)):
        values = [float(r["move_vs_stay_pct"]) for r in paired
                  if r["mode"] == "hot" and int(r["load"]) == load and
                  r["horizon"] == horizon]
        target.append(quartiles(values))

pattern = re.compile(r"r\d+-hot-l(\d+)-linux\.csv$")
delays = {load: [] for load in loads}
overall_regret = {load: [] for load in loads}

def total_rate(path):
    rows = list(csv.DictReader(open(path)))
    return sum(int(r["delta_ops"]) for r in rows) * 1e9 / sum(int(r["window_ns"]) for r in rows)

for path in glob.glob(os.path.join(root, "r*-hot-l*-linux.csv")):
    match = pattern.search(os.path.basename(path))
    if not match: continue
    load = int(match.group(1)); rows = list(csv.DictReader(open(path)))
    first = next((int(r["elapsed_ns"]) / 1e6 for r in rows if int(r["migrations"]) > 0), None)
    if first is not None: delays[load].append(first)
    stay = path.replace("-linux.csv", "-stay.csv")
    move = path.replace("-linux.csv", "-move.csv")
    linux_rate, stay_rate, move_rate = total_rate(path), total_rate(stay), total_rate(move)
    best = max(stay_rate, move_rate)
    overall_regret[load].append((best - linux_rate) / best * 100)

plt.rcParams.update({"font.size": 8, "pdf.fonttype": 42, "ps.fonttype": 42})
fig, axes = plt.subplots(1, 3, figsize=(7.0, 2.15))

ax = axes[0]
for values, label, marker, color in ((immediate, "Immediate", "o", "#b44b4b"),
                                     (steady, "Steady state", "s", "#3973a8")):
    med = [v[0] for v in values]
    err = [[v[1] for v in values], [v[2] for v in values]]
    ax.errorbar(loads, med, yerr=err, marker=marker, capsize=3, label=label,
                color=color, linewidth=1.4)
ax.axhline(0, color="black", linewidth=.7)
ax.set_title("(a) Paired oracle")
ax.set_xlabel("Source workers")
ax.set_ylabel("Move vs. stay (\%)")
ax.legend(frameon=False, fontsize=7); ax.grid(axis="y", alpha=.2)

ax = axes[1]
positions = [1, 2, 4]
ax.boxplot([delays[x] for x in positions], positions=positions, widths=.45,
           showfliers=False, medianprops={"color": "#b44b4b"})
ax.set_title("(b) Linux reacts late")
ax.set_xlabel("Source workers"); ax.set_ylabel("Migration delay (ms)")
ax.set_xticks(positions); ax.grid(axis="y", alpha=.2)

ax = axes[2]
regret_data = [overall_regret[x] for x in positions]
ax.boxplot(regret_data, positions=positions, widths=.45, showfliers=False,
           medianprops={"color": "#b44b4b"})
ax.axhline(0, color="black", linewidth=.7)
ax.set_title("(c) Cost of delayed move")
ax.set_xlabel("Source workers"); ax.set_ylabel("Linux regret (\%)")
ax.set_xticks(positions); ax.grid(axis="y", alpha=.2)

fig.tight_layout(w_pad=1.0)
os.makedirs(os.path.dirname(output) or ".", exist_ok=True)
fig.savefig(output, bbox_inches="tight")
fig.savefig(os.path.splitext(output)[0] + ".png", dpi=220, bbox_inches="tight")
