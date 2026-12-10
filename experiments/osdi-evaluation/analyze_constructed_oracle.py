#!/usr/bin/env python3
"""Score policies against workload-defined actions; validate, do not infer, labels."""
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
    return dict(line.split("=", 1) for line in path.read_text().splitlines() if "=" in line)

def write_csv(path, rows, fields):
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]) if rows else fields)
        writer.writeheader(); writer.writerows(rows)

def gmean(values):
    return math.exp(statistics.fmean(math.log(value) for value in values))

def percentile(values, quantile):
    ordered = sorted(values)
    position = (len(ordered) - 1) * quantile
    lower = math.floor(position); upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    fraction = position - lower
    return ordered[lower] * (1 - fraction) + ordered[upper] * fraction

design = read_kv(root / "design.txt")
repetitions = int(design["repetitions"])
horizon_ns = int(design["decision_horizon_ms"]) * 1_000_000
margin = float(design["validation_margin_pct"]) / 100.0
forced_move_penalty_ns = int(design.get("forced_move_penalty_ns", 0))

def forced_move_score(row):
    completion = int(row.get("completion_ns") or 0)
    if not completion:
        return row["throughput_ops_s"]
    return row["throughput_ops_s"] * completion / (completion + forced_move_penalty_ns)

rows = []
for source in sorted(root.glob("round-*/*/placement-trials.csv")):
    meta = read_kv(source.parent / "constructed-meta.txt")
    with source.open(newline="") as handle:
        data = list(csv.DictReader(handle))
    if len(data) != 1:
        raise SystemExit(f"expected one trial in {source}, found {len(data)}")
    row = data[0]; row.update(meta)
    row["throughput_ops_s"] = float(row["throughput_ops_s"])
    first_ns = int(row.get("first_migration_ns") or -1)
    if row["policy"] == "pin":
        action, outcome = "stay", "pinned"
    elif row["policy"] == "forced-move":
        action, outcome = "move", "forced"
    elif first_ns >= 0 and first_ns <= horizon_ns:
        action, outcome = "move", "immediate"
    elif first_ns >= 0:
        action, outcome = "stay", "late"
    else:
        action, outcome = "stay", "absent"
    row.update(first_migration_ns=first_ns, actual_action=action,
               migration_outcome=outcome,
               correct_action=int(action == row["expected_action"]))
    rows.append(row)
expected_rows = repetitions * 8
if len(rows) != expected_rows:
    raise SystemExit(f"incomplete campaign: {len(rows)} rows, expected {expected_rows}")
write_csv(root / "constructed-oracle-trials.csv", rows,
          ["sweep_rep", "scenario", "policy", "expected_action", "actual_action"])

by_scenario_policy = defaultdict(list)
for row in rows:
    by_scenario_policy[(row["scenario"], row["policy"])].append(row)
for key, group in by_scenario_policy.items():
    if len(group) != repetitions:
        raise SystemExit(f"incomplete cell {key}: {len(group)} != {repetitions}")

validation = []
forced_reference = {}
for scenario in ("stay", "move"):
    stay_group = by_scenario_policy[(scenario, "pin")]
    move_group = by_scenario_policy[(scenario, "forced-move")]
    incomplete = sum(not int(row.get("completed") or 0) for row in stay_group + move_group)
    stay_values = [row["throughput_ops_s"] for row in stay_group]
    move_values = [forced_move_score(row) for row in move_group]
    stay_completion = [int(row.get("completion_ns") or 0) for row in stay_group]
    move_completion = [int(row.get("completion_ns") or 0) + forced_move_penalty_ns
                       for row in move_group]
    stay_median, move_median = statistics.median(stay_values), statistics.median(move_values)
    expected = "stay" if scenario == "stay" else "move"
    valid = not incomplete and (stay_median > move_median * (1 + margin) if expected == "stay"
                                else move_median > stay_median * (1 + margin))
    stay_by_rep = {row["sweep_rep"]: row["throughput_ops_s"] for row in stay_group}
    move_by_rep = {row["sweep_rep"]: forced_move_score(row) for row in move_group}
    for rep in stay_by_rep:
        forced_reference[(scenario, rep)] = max(stay_by_rep[rep], move_by_rep[rep])
    validation.append(dict(
        scenario=scenario, expected_action=expected, stay_median_ops_s=stay_median,
        move_median_ops_s=move_median,
        move_vs_stay_pct=100 * (move_median / stay_median - 1),
        stay_median_completion_ns=statistics.median(stay_completion),
        move_median_completion_ns=statistics.median(move_completion),
        incomplete_forced_trials=incomplete,
        forced_move_penalty_ns=forced_move_penalty_ns,
        validation_margin_pct=100 * margin, construction_valid=int(valid)))
write_csv(root / "constructed-oracle-validation.csv", validation,
          ["scenario", "expected_action", "construction_valid"])
invalid = [row["scenario"] for row in validation if not row["construction_valid"]]
if invalid:
    for scenario in invalid:
        row = next(item for item in validation if item["scenario"] == scenario)
        print(f"ERROR: invalid {scenario} construction: move_vs_stay="
              f'{float(row["move_vs_stay_pct"]):.1f}%, incomplete_forced_trials='
              f'{row["incomplete_forced_trials"]}', file=sys.stderr)
    print("adjust bounded operations, nice levels, load pair, or working-set size; "
          "no policy accuracy was emitted", file=sys.stderr)
    raise SystemExit(3)

policy_rows = [row for row in rows if row["policy"] in ("pin", "linux", "tmas")]
incomplete_policy = [row for row in policy_rows if not int(row.get("completed") or 0)]
if incomplete_policy:
    examples = ", ".join(
        f'{row["scenario"]}/{row["policy"]}/rep-{row["sweep_rep"]}'
        for row in incomplete_policy[:5])
    raise SystemExit(f"bounded requests hit the measurement timeout: {examples}; "
                     "increase --measure-ms or reduce target operations")
# A placement outcome alone does not prove that TMAS evaluated the target.
# Refuse to publish admission accuracy if the diagnostic replay did not expose
# at least one decision for the benchmark PID in every TMAS trial.
missing_candidates = [row for row in policy_rows
                      if row["policy"] == "tmas" and
                      int(row.get("candidates") or 0) == 0]
if missing_candidates:
    examples = ", ".join(
        f'{row["scenario"]}/rep-{row["sweep_rep"]}'
        for row in missing_candidates[:5])
    raise SystemExit(f"TMAS did not observe a balancing candidate in: {examples}; "
                     "the run cannot measure migration admission")
for row in policy_rows:
    reference = forced_reference[(row["scenario"], row["sweep_rep"])]
    raw_ratio = row["throughput_ops_s"] / reference
    row["oracle_reference_ops_s"] = reference
    row["reference_throughput_ratio"] = raw_ratio
    completion = int(row.get("completion_ns") or 0)
    target_ops = int(row.get("target_ops") or 0)
    oracle_completion = target_ops * 1_000_000_000 / reference
    row["oracle_reference_completion_ns"] = oracle_completion
    row["completion_ratio_to_oracle"] = completion / oracle_completion
    # Forced affinity is an empirical reference, so a naturally placed trial
    # can occasionally exceed it. Keep the raw ratio, but cap the quantity
    # named efficiency and regret at the oracle boundary.
    row["oracle_efficiency_ratio"] = min(1.0, raw_ratio)
    row["regret_pct"] = max(0.0, 100 * (1 - raw_ratio))
write_csv(root / "constructed-oracle-policy-trials.csv", policy_rows,
          ["scenario", "policy", "correct_action", "regret_pct"])

summaries = []
for scenario in ("stay", "move", "all"):
    for policy in ("pin", "linux", "tmas"):
        group = [row for row in policy_rows if row["policy"] == policy
                 and (scenario == "all" or row["scenario"] == scenario)]
        incorrect = sum(not int(row["correct_action"]) for row in group)
        completion = [int(row["completion_ns"]) for row in group]
        throughput = [float(row["throughput_ops_s"]) for row in group]
        completion_ratios = [float(row["completion_ratio_to_oracle"]) for row in group]
        regrets = [float(row["regret_pct"]) for row in group]
        summaries.append(dict(
            scenario=scenario, policy=policy, trials=len(group),
            correct_decisions=len(group)-incorrect, incorrect_decisions=incorrect,
            accuracy_pct=100 * (len(group)-incorrect) / len(group),
            late_migrations=sum(row["migration_outcome"] == "late" for row in group),
            absent_migrations=sum(row["migration_outcome"] == "absent" for row in group),
            diagnostic_candidates=sum(int(row.get("candidates") or 0) for row in group),
            diagnostic_accepted=sum(int(row.get("accepted") or 0) for row in group),
            diagnostic_blocked=sum(int(row.get("blocked") or 0) for row in group),
            trials_with_candidate=sum(int(row.get("candidates") or 0) > 0 for row in group),
            diagnostic_trace_migrations=sum(
                int(row.get("actual_trace_migrations") or 0) for row in group),
            diagnostic_private_cost_ns=sum(int(row.get("private_cost_sum") or 0) for row in group),
            diagnostic_fixed_cost_ns=sum(int(row.get("fixed_cost_sum") or 0) for row in group),
            diagnostic_total_cost_ns=sum(int(row.get("total_cost_sum") or 0) for row in group),
            diagnostic_benefit_ns=sum(int(row.get("benefit_sum") or 0) for row in group),
            diagnostic_src_wait_ns=sum(int(row.get("src_wait_sum") or 0) for row in group),
            diagnostic_dst_wait_ns=sum(int(row.get("dst_wait_sum") or 0) for row in group),
            mean_throughput_ops_s=statistics.fmean(throughput),
            median_throughput_ops_s=statistics.median(throughput),
            mean_execution_ns=statistics.fmean(completion),
            median_execution_ns=statistics.median(completion),
            p95_execution_ns=percentile(completion, .95),
            p99_execution_ns=percentile(completion, .99),
            max_execution_ns=max(completion),
            mean_execution_ratio_to_oracle=statistics.fmean(completion_ratios),
            median_execution_ratio_to_oracle=statistics.median(completion_ratios),
            p95_execution_ratio_to_oracle=percentile(completion_ratios, .95),
            p99_execution_ratio_to_oracle=percentile(completion_ratios, .99),
            median_regret_pct=statistics.median(regrets),
            mean_regret_pct=statistics.fmean(regrets),
            p95_regret_pct=percentile(regrets, .95),
            p99_regret_pct=percentile(regrets, .99),
            oracle_efficiency_geomean_pct=100 * gmean(
                [float(row["oracle_efficiency_ratio"]) for row in group])))
write_csv(root / "constructed-oracle-summary.csv", summaries,
          ["scenario", "policy", "incorrect_decisions", "accuracy_pct"])
print(f"wrote {len(policy_rows)} policy trials; construction valid=True")
