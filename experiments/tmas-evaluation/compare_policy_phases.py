#!/usr/bin/env python3
"""Combine independently booted Linux, legacy SCAM, and TMAS oracle trials."""
import csv
import math
import os
import random
import statistics
import sys


def safe_div(numerator, denominator):
    return numerator / denominator if denominator else float("nan")


def percentile(values, probability):
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    lower, upper = math.floor(position), math.ceil(position)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def bootstrap_mean_ci(values, seed, samples=5000):
    if not values:
        return float("nan"), float("nan")
    rng = random.Random(seed)
    count = len(values)
    estimates = [statistics.fmean(values[rng.randrange(count)] for _ in range(count))
                 for _ in range(samples)]
    return percentile(estimates, 0.025), percentile(estimates, 0.975)


def bootstrap_geomean_ci(ratios, seed, samples=5000):
    logs = [math.log(value) for value in ratios if value > 0]
    low, high = bootstrap_mean_ci(logs, seed, samples)
    return math.exp(low), math.exp(high)

root = sys.argv[1]
policies = ("linux", "old-scam", "tmas")
rows = []
for policy in policies:
    path = os.path.join(root, policy, "micro-trials.csv")
    if not os.path.exists(path):
        continue
    with open(path, newline="") as stream:
        for row in csv.DictReader(stream):
            row["policy"] = policy
            row["src_load"] = row.get("src_load") or row.get("load") or "0"
            row["dst_load"] = row.get("dst_load") or "0"
            rows.append(row)
if not rows:
    raise SystemExit("no completed policy phase found")

fields = ["policy"]
for row in rows:
    fields.extend(field for field in row if field != "policy" and field not in fields)
with open(os.path.join(root, "policy-trials.csv"), "w", newline="") as stream:
    writer = csv.DictWriter(stream, fieldnames=fields)
    writer.writeheader()
    writer.writerows(rows)

groups = {}
for row in rows:
    groups.setdefault((row["policy"], row["mode"], row["src_load"],
                       row["dst_load"]), []).append(row)
    groups.setdefault((row["policy"], row["mode"], "all", "all"), []).append(row)
    groups.setdefault((row["policy"], "all", "all", "all"), []).append(row)
summary = []
for (policy, mode, src_load, dst_load), samples in sorted(groups.items()):
    accuracy = statistics.fmean(float(row["correct_action"]) for row in samples)
    regret = [float(row["regret_pct"]) for row in samples]
    harmful = sum(int(row["harmful_move"]) for row in samples)
    missed = sum(int(row["missed_move"]) for row in samples)
    tp = sum(row["oracle_action"] == "move" and row["policy_action"] == "move" for row in samples)
    tn = sum(row["oracle_action"] == "stay" and row["policy_action"] == "stay" for row in samples)
    fp = harmful
    fn = missed
    sensitivity = tp / (tp + fn) if tp + fn else float("nan")
    specificity = tn / (tn + fp) if tn + fp else float("nan")
    precision = tp / (tp + fp) if tp + fp else float("nan")
    f1 = 2 * precision * sensitivity / (precision + sensitivity) if precision + sensitivity else float("nan")
    stay = [float(row["stay_ops_s"]) for row in samples]
    move = [float(row["move_ops_s"]) for row in samples]
    policy_rate = [float(row["policy_ops_s"]) for row in samples]
    oracle_rate = [max(stay_rate, move_rate)
                   for stay_rate, move_rate in zip(stay, move)]
    efficiency = [100 * safe_div(rate, oracle)
                  for rate, oracle in zip(policy_rate, oracle_rate)]
    versus_stay = [100 * (safe_div(rate, baseline) - 1)
                   for rate, baseline in zip(policy_rate, stay)]
    versus_move = [100 * (safe_div(rate, baseline) - 1)
                   for rate, baseline in zip(policy_rate, move)]
    summary.append({"policy": policy, "mode": mode,
                    "load_pair": ("all" if src_load == "all" else
                                  f"{src_load}:{dst_load}"),
                    "src_load": src_load, "dst_load": dst_load,
                    "trials": len(samples), "oracle_accuracy": accuracy,
                    "balanced_accuracy": (sensitivity + specificity) / 2,
                    "precision": precision, "recall": sensitivity, "f1": f1,
                    "true_move": tp, "true_stay": tn,
                    "harmful_moves": harmful, "missed_beneficial_moves": missed,
                    "median_regret_pct": statistics.median(regret),
                    "mean_regret_pct": statistics.fmean(regret),
                    "median_stay_ops_s": statistics.median(stay),
                    "median_move_ops_s": statistics.median(move),
                    "median_policy_ops_s": statistics.median(policy_rate),
                    "median_oracle_ops_s": statistics.median(oracle_rate),
                    "median_policy_efficiency_pct": statistics.median(efficiency),
                    "mean_policy_efficiency_pct": statistics.fmean(efficiency),
                    "p05_policy_efficiency_pct": percentile(efficiency, 0.05),
                    "median_policy_vs_stay_pct": statistics.median(versus_stay),
                    "median_policy_vs_move_pct": statistics.median(versus_move)})
with open(os.path.join(root, "policy-summary.csv"), "w", newline="") as stream:
    writer = csv.DictWriter(stream, fieldnames=list(summary[0]))
    writer.writeheader()
    writer.writerows(summary)


def trial_key(row):
    return (row.get("scheduler", ""), row.get("cas", ""), row["mode"],
            row["src_load"], row["dst_load"], row["rep"])


def group_pairs(pairs):
    yield "overall", "all", "all", pairs
    modes = sorted({baseline["mode"] for baseline, _ in pairs})
    for mode in modes:
        mode_pairs = [pair for pair in pairs if pair[0]["mode"] == mode]
        yield "mode", mode, "all", mode_pairs
        loads = sorted({(pair[0]["src_load"], pair[0]["dst_load"])
                        for pair in mode_pairs},
                       key=lambda value: (int(value[0]), int(value[1])))
        for src_load, dst_load in loads:
            selected = [pair for pair in mode_pairs
                        if (pair[0]["src_load"], pair[0]["dst_load"]) ==
                        (src_load, dst_load)]
            yield "mode-load", mode, f"{src_load}:{dst_load}", selected


def performance_row(target_policy, scope, mode, load_pair, pairs, seed):
    baseline = [pair[0] for pair in pairs]
    candidate = [pair[1] for pair in pairs]
    base_oracle = [max(float(row["stay_ops_s"]), float(row["move_ops_s"]))
                   for row in baseline]
    candidate_oracle = [max(float(row["stay_ops_s"]), float(row["move_ops_s"]))
                        for row in candidate]
    base_policy = [float(row["policy_ops_s"]) for row in baseline]
    candidate_policy = [float(row["policy_ops_s"]) for row in candidate]
    policy_ratios = [safe_div(cand, base)
                     for cand, base in zip(candidate_policy, base_policy)]
    oracle_ratios = [safe_div(cand, base)
                     for cand, base in zip(candidate_oracle, base_oracle)]
    stay_ratios = [safe_div(float(cand["stay_ops_s"]), float(base["stay_ops_s"]))
                   for base, cand in pairs]
    move_ratios = [safe_div(float(cand["move_ops_s"]), float(base["move_ops_s"]))
                   for base, cand in pairs]
    base_efficiency = [100 * safe_div(rate, oracle)
                       for rate, oracle in zip(base_policy, base_oracle)]
    candidate_efficiency = [100 * safe_div(rate, oracle)
                            for rate, oracle in zip(candidate_policy, candidate_oracle)]
    efficiency_delta = [cand - base for base, cand in
                        zip(base_efficiency, candidate_efficiency)]
    speedup_low, speedup_high = bootstrap_geomean_ci(policy_ratios, seed)
    efficiency_low, efficiency_high = bootstrap_mean_ci(efficiency_delta, seed + 1)
    src_load, dst_load = (load_pair.split(":", 1) if ":" in load_pair else
                          ("all", "all"))
    return {
        "baseline_policy": "linux", "candidate_policy": target_policy,
        "scope": scope, "mode": mode, "load_pair": load_pair,
        "src_load": src_load, "dst_load": dst_load,
        "matched_trials": len(pairs),
        "oracle_action_agreement_pct": 100 * statistics.fmean(
            base["oracle_action"] == cand["oracle_action"] for base, cand in pairs),
        "policy_action_agreement_pct": 100 * statistics.fmean(
            base["policy_action"] == cand["policy_action"] for base, cand in pairs),
        "policy_throughput_geomean_ratio": statistics.geometric_mean(policy_ratios),
        "policy_throughput_delta_pct": 100 * (statistics.geometric_mean(policy_ratios) - 1),
        "policy_throughput_ratio_ci_low": speedup_low,
        "policy_throughput_ratio_ci_high": speedup_high,
        "oracle_throughput_geomean_ratio": statistics.geometric_mean(oracle_ratios),
        "oracle_throughput_delta_pct": 100 * (statistics.geometric_mean(oracle_ratios) - 1),
        "stay_throughput_geomean_ratio": statistics.geometric_mean(stay_ratios),
        "move_throughput_geomean_ratio": statistics.geometric_mean(move_ratios),
        "linux_mean_oracle_efficiency_pct": statistics.fmean(base_efficiency),
        "candidate_mean_oracle_efficiency_pct": statistics.fmean(candidate_efficiency),
        "oracle_efficiency_delta_pp": statistics.fmean(efficiency_delta),
        "oracle_efficiency_delta_ci_low_pp": efficiency_low,
        "oracle_efficiency_delta_ci_high_pp": efficiency_high,
        "linux_median_regret_pct": statistics.median(
            float(row["regret_pct"]) for row in baseline),
        "candidate_median_regret_pct": statistics.median(
            float(row["regret_pct"]) for row in candidate),
    }


by_policy = {}
for policy in policies:
    selected = [row for row in rows if row["policy"] == policy]
    if not selected:
        continue
    index = {}
    for row in selected:
        key = trial_key(row)
        if key in index:
            raise SystemExit(f"duplicate {policy} trial key: {key}")
        index[key] = row
    by_policy[policy] = index

performance = []
linux = by_policy.get("linux", {})
for policy_index, policy in enumerate(("old-scam", "tmas")):
    candidate = by_policy.get(policy, {})
    common = sorted(set(linux) & set(candidate))
    if not common:
        continue
    pairs = [(linux[key], candidate[key]) for key in common]
    for group_index, (scope, mode, load_pair, selected) in enumerate(group_pairs(pairs)):
        performance.append(performance_row(
            policy, scope, mode, load_pair, selected,
            2027 + policy_index * 1000 + group_index * 2
        ))
if performance:
    with open(os.path.join(root, "policy-performance-comparison.csv"),
              "w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(performance[0]))
        writer.writeheader()
        writer.writerows(performance)
print(f"combined {len(rows)} trials from {len(set(row['policy'] for row in rows))} policy phases")
if performance:
    print(f"wrote {len(performance)} matched performance comparison rows")
