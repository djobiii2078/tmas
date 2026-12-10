#!/usr/bin/env python3
"""Classify one controlled migration opportunity per paired one-second trial."""

import argparse
import csv
import math
import random
import statistics
import zlib
from collections import defaultdict
from pathlib import Path


def percentile(values, q):
    values = sorted(values)
    if not values:
        return math.nan
    index = (len(values) - 1) * q
    lo, hi = math.floor(index), math.ceil(index)
    if lo == hi:
        return values[lo]
    return values[lo] * (hi - index) + values[hi] * (index - lo)


def geomean(values):
    values = [v for v in values if v > 0 and math.isfinite(v)]
    return math.exp(statistics.fmean(math.log(v) for v in values)) if values else math.nan


def bootstrap(group, seed, samples=2000):
    if len(group) < 2:
        return (math.nan,) * 6
    rng = random.Random(seed); accuracy = []; regret = []; efficiency = []
    for _ in range(samples):
        draw = [group[rng.randrange(len(group))] for _ in group]
        decisive = [r for r in draw if r["window_oracle_action"] != "indeterminate"]
        accuracy.append(100 * statistics.fmean(int(r["window_correct"]) for r in decisive) if decisive else math.nan)
        regret.append(statistics.fmean(float(r["clipped_regret_pct"]) for r in draw))
        efficiency.append(100 * geomean(float(r["oracle_efficiency_ratio"]) for r in draw))
    def ci(values):
        values = sorted(v for v in values if math.isfinite(v))
        return values[int(.025*len(values))], values[int(.975*len(values))]
    return (*ci(accuracy), *ci(regret), *ci(efficiency))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--margin-pct", type=float, default=1.0,
                        help="move/stay differences within this equivalence margin are indeterminate")
    args = parser.parse_args()
    source = args.root / "micro-trials.csv"
    if not source.exists():
        raise SystemExit(f"missing {source}; run analyze_micro.py or the oracle runner first")

    rows = list(csv.DictReader(source.open(newline="")))
    out = []
    for row in rows:
        stay = float(row["stay_ops_s"])
        move = float(row["move_ops_s"])
        policy = float(row["policy_ops_s"])
        oracle = max(stay, move)
        separation = 100.0 * abs(move - stay) / oracle if oracle else 0.0
        if separation <= args.margin_pct:
            oracle_action = "indeterminate"
            outcome = "indeterminate"
            correct = ""
        else:
            oracle_action = "move" if move > stay else "stay"
            policy_action = row["policy_action"]
            correct = int(policy_action == oracle_action)
            if policy_action == "move" and oracle_action == "move":
                outcome = "beneficial_move"
            elif policy_action == "stay" and oracle_action == "stay":
                outcome = "correct_stay"
            elif policy_action == "move":
                outcome = "harmful_move"
            else:
                outcome = "missed_beneficial_move"
        raw_regret = 100.0 * (oracle - policy) / oracle if oracle else math.nan
        out.append({
            **row,
            "oracle_margin_pct": args.margin_pct,
            "oracle_separation_pct": separation,
            "window_oracle_action": oracle_action,
            "opportunity_outcome": outcome,
            "window_correct": correct,
            "raw_regret_pct": raw_regret,
            "clipped_regret_pct": max(0.0, raw_regret) if math.isfinite(raw_regret) else raw_regret,
            "oracle_efficiency_ratio": policy / oracle if oracle else math.nan,
        })

    trial_path = args.root / "opportunity-trials.csv"
    fields = list(out[0]) if out else []
    with trial_path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(out)

    group_fields = ["scheduler", "cas", "tmas_profile", "mode"]
    groups = defaultdict(list)
    for row in out:
        groups[tuple(row[field] for field in group_fields)].append(row)
    # Add an overall row for every scheduler/profile in addition to per-workload rows.
    for row in out:
        groups[(row["scheduler"], row["cas"], row["tmas_profile"], "all")].append(row)

    summary = []
    for key, group in sorted(groups.items()):
        decisive = [r for r in group if r["window_oracle_action"] != "indeterminate"]
        regrets = [float(r["clipped_regret_pct"]) for r in group]
        efficiencies = [float(r["oracle_efficiency_ratio"]) for r in group]
        acc_lo, acc_hi, regret_lo, regret_hi, eff_lo, eff_hi = bootstrap(
            group, zlib.crc32(repr(key).encode()))
        count = lambda label: sum(r["opportunity_outcome"] == label for r in decisive)
        summary.append({
            **dict(zip(group_fields, key)),
            "trials": len(group),
            "decisive_opportunities": len(decisive),
            "indeterminate_opportunities": len(group) - len(decisive),
            "beneficial_moves": count("beneficial_move"),
            "correct_stays": count("correct_stay"),
            "harmful_moves": count("harmful_move"),
            "missed_beneficial_moves": count("missed_beneficial_move"),
            "accuracy_pct": (100.0 * sum(int(r["window_correct"]) for r in decisive) / len(decisive)
                             if decisive else math.nan),
            "accuracy_ci_low_pct": acc_lo, "accuracy_ci_high_pct": acc_hi,
            "mean_regret_pct": statistics.fmean(regrets) if regrets else math.nan,
            "mean_regret_ci_low_pct": regret_lo, "mean_regret_ci_high_pct": regret_hi,
            "median_regret_pct": statistics.median(regrets) if regrets else math.nan,
            "p95_regret_pct": percentile(regrets, 0.95),
            "throughput_geomean_oracle_efficiency_pct": 100.0 * geomean(efficiencies),
            "throughput_efficiency_ci_low_pct": eff_lo,
            "throughput_efficiency_ci_high_pct": eff_hi,
        })

    summary_path = args.root / "opportunity-summary.csv"
    summary_fields = list(summary[0]) if summary else group_fields
    with summary_path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=summary_fields)
        writer.writeheader()
        writer.writerows(summary)
    print(f"wrote {len(out)} controlled opportunities to {trial_path}")
    print(f"wrote {len(summary)} summaries to {summary_path}")


if __name__ == "__main__":
    main()
