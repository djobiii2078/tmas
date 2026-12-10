#!/usr/bin/env python3
import csv, glob, math, os, re, statistics, sys

root = sys.argv[1]
pattern = re.compile(r"r(\d+)-(hot|compute|shared)-l(\d+)-(stay|move|linux)\.csv$")
trials = []
for path in sorted(glob.glob(os.path.join(root, "r*.csv"))):
    match = pattern.search(os.path.basename(path))
    if not match:
        continue
    rep, mode, load, placement = match.groups()
    rows = list(csv.DictReader(open(path, newline="")))
    if not rows:
        continue
    samples = []
    for row in rows:
        window = int(row["window_ns"])
        if window:
            delta_ops = int(row["delta_ops"])
            samples.append((int(row["elapsed_ns"]), delta_ops * 1e9 / window,
                            int(row["cpu"]), int(row["migrations"]), window))
    if not samples:
        continue
    duration = max(x[0] for x in samples)
    # The cache-rewarming and affinity-switch penalty is transient. Preserve
    # the first complete window instead of diluting it into a 50 ms average.
    immediate = samples[0][1]
    steady = [x[1] for x in samples if x[0] >= duration // 2]
    nominal_window = statistics.median(x[4] for x in samples)
    # Very short catch-up windows can be emitted after a delayed sample. They
    # are bookkeeping artifacts, not independent latency observations. Keep
    # long windows because they capture preemption and scheduling stalls.
    steady_window_times = sorted(1e9 / x[1] for x in samples
                                 if x[0] >= duration // 2 and
                                 x[4] >= nominal_window / 2 and x[1] > 0)
    p99_index = max(0, math.ceil(.99 * len(steady_window_times)) - 1)
    trials.append({
        "rep": int(rep), "mode": mode, "load": int(load), "placement": placement,
        "immediate_ops_s": immediate,
        "steady_ops_s": statistics.mean(steady) if steady else float("nan"),
        "steady_p99_window_ns_op": steady_window_times[p99_index] if steady_window_times else float("nan"),
        "migrations": max(x[3] for x in samples), "first_cpu": samples[0][2],
        "last_cpu": samples[-1][2], "samples": len(samples),
    })

fields = ["rep", "mode", "load", "placement", "immediate_ops_s", "steady_ops_s",
          "steady_p99_window_ns_op",
          "migrations", "first_cpu", "last_cpu", "samples"]
with open(os.path.join(root, "trial-summary.csv"), "w", newline="") as out:
    writer = csv.DictWriter(out, fieldnames=fields); writer.writeheader(); writer.writerows(trials)

groups = {}
for trial in trials:
    groups.setdefault((trial["rep"], trial["mode"], trial["load"]), {})[trial["placement"]] = trial

comparisons = []
for (rep, mode, load), placements in sorted(groups.items()):
    if not {"stay", "move", "linux"}.issubset(placements):
        continue
    stay, move, linux = placements["stay"], placements["move"], placements["linux"]
    for horizon in ("immediate", "steady"):
        key = horizon + "_ops_s"
        oracle = "move" if move[key] > stay[key] else "stay"
        best = max(move[key], stay[key])
        comparisons.append({
            "rep": rep, "mode": mode, "load": load, "horizon": horizon,
            "stay_ops_s": stay[key], "move_ops_s": move[key], "linux_ops_s": linux[key],
            "move_vs_stay_pct": (move[key] / stay[key] - 1) * 100 if stay[key] else math.nan,
            "oracle": oracle,
            "linux_regret_pct": (best - linux[key]) / best * 100 if best else math.nan,
            "linux_migrations": linux["migrations"],
        })

fields = ["rep", "mode", "load", "horizon", "stay_ops_s", "move_ops_s",
          "linux_ops_s", "move_vs_stay_pct", "oracle", "linux_regret_pct",
          "linux_migrations"]
with open(os.path.join(root, "paired-comparisons.csv"), "w", newline="") as out:
    writer = csv.DictWriter(out, fieldnames=fields); writer.writeheader(); writer.writerows(comparisons)

aggregate = []
keys = sorted({(r["mode"], r["load"], r["horizon"]) for r in comparisons})
for mode, load, horizon in keys:
    rows = [r for r in comparisons if (r["mode"], r["load"], r["horizon"]) == (mode, load, horizon)]
    effects = [r["move_vs_stay_pct"] for r in rows]
    regrets = [r["linux_regret_pct"] for r in rows]
    aggregate.append({
        "mode": mode, "load": load, "horizon": horizon, "n": len(rows),
        "mean_move_vs_stay_pct": statistics.mean(effects),
        "sd_move_vs_stay_pct": statistics.stdev(effects) if len(effects) > 1 else 0,
        "move_wins": sum(r["oracle"] == "move" for r in rows),
        "stay_wins": sum(r["oracle"] == "stay" for r in rows),
        "mean_linux_regret_pct": statistics.mean(regrets),
        "mean_linux_migrations": statistics.mean(r["linux_migrations"] for r in rows),
    })
fields = ["mode", "load", "horizon", "n", "mean_move_vs_stay_pct",
          "sd_move_vs_stay_pct", "move_wins", "stay_wins",
          "mean_linux_regret_pct", "mean_linux_migrations"]
with open(os.path.join(root, "aggregate.csv"), "w", newline="") as out:
    writer = csv.DictWriter(out, fieldnames=fields); writer.writeheader(); writer.writerows(aggregate)

print(f"analyzed {len(trials)} trials; wrote trial-summary.csv, paired-comparisons.csv, aggregate.csv")
