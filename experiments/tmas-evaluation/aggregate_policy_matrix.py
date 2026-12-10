#!/usr/bin/env python3
"""Aggregate admission-<bytes> policy trials into one matrix report."""
import csv, glob, os, statistics, sys
from collections import defaultdict

parent = sys.argv[1]
rows = []
for path in sorted(glob.glob(os.path.join(parent, "admission-*", "policy-trials.csv"))):
    size = os.path.basename(os.path.dirname(path)).removeprefix("admission-")
    with open(path, newline="") as stream:
        for row in csv.DictReader(stream):
            rows.append({"working_set_bytes": size, **row})
if not rows:
    raise SystemExit(f"no admission-*/policy-trials.csv below {parent}")

with open(os.path.join(parent, "matrix-trials.csv"), "w", newline="") as stream:
    writer = csv.DictWriter(stream, fieldnames=list(rows[0])); writer.writeheader(); writer.writerows(rows)

groups = defaultdict(list)
for row in rows:
    groups[(row["policy"], "all", "all")].append(row)
    groups[(row["policy"], row["mode"], "all")].append(row)
    groups[(row["policy"], row["mode"], row["working_set_bytes"])].append(row)
summary = []
for (policy, mode, size), samples in sorted(groups.items()):
    tp = sum(row["oracle_action"] == "move" and row["policy_action"] == "move" for row in samples)
    tn = sum(row["oracle_action"] == "stay" and row["policy_action"] == "stay" for row in samples)
    fp = sum(int(row["harmful_move"]) for row in samples)
    fn = sum(int(row["missed_move"]) for row in samples)
    recall = tp / (tp + fn) if tp + fn else float("nan")
    specificity = tn / (tn + fp) if tn + fp else float("nan")
    precision = tp / (tp + fp) if tp + fp else float("nan")
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else float("nan")
    regrets = [float(row["regret_pct"]) for row in samples]
    stay = [float(row["stay_ops_s"]) for row in samples]
    move = [float(row["move_ops_s"]) for row in samples]
    policy_rate = [float(row["policy_ops_s"]) for row in samples]
    oracle_rate = [max(stay_rate, move_rate)
                   for stay_rate, move_rate in zip(stay, move)]
    efficiency = [100 * rate / oracle
                  for rate, oracle in zip(policy_rate, oracle_rate)]
    summary.append({"policy": policy, "mode": mode, "working_set_bytes": size,
                    "trials": len(samples),
                    "accuracy": (tp + tn) / len(samples),
                    "balanced_accuracy": (recall + specificity) / 2,
                    "precision": precision, "recall": recall, "f1": f1,
                    "true_move": tp, "true_stay": tn,
                    "harmful_move": fp, "missed_beneficial_move": fn,
                    "median_regret_pct": statistics.median(regrets),
                    "mean_regret_pct": statistics.fmean(regrets),
                    "median_policy_ops_s": statistics.median(policy_rate),
                    "median_oracle_ops_s": statistics.median(oracle_rate),
                    "median_policy_efficiency_pct": statistics.median(efficiency),
                    "mean_policy_efficiency_pct": statistics.fmean(efficiency)})
with open(os.path.join(parent, "matrix-summary.csv"), "w", newline="") as stream:
    writer = csv.DictWriter(stream, fieldnames=list(summary[0])); writer.writeheader(); writer.writerows(summary)

performance = []
for path in sorted(glob.glob(os.path.join(
        parent, "admission-*", "policy-performance-comparison.csv"))):
    size = os.path.basename(os.path.dirname(path)).removeprefix("admission-")
    with open(path, newline="") as stream:
        for row in csv.DictReader(stream):
            performance.append({"working_set_bytes": size, **row})
if performance:
    with open(os.path.join(parent, "matrix-performance-comparison.csv"),
              "w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(performance[0]))
        writer.writeheader()
        writer.writerows(performance)

print(f"aggregated {len(rows)} trials from {len(set(row['working_set_bytes'] for row in rows))} working-set sizes")
if performance:
    print(f"collected {len(performance)} matched performance rows")
