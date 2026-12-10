#!/usr/bin/env python3
"""Analyze Linux recency/cache-nice sweeps and the default introduction cell."""
import csv
import math
import random
import statistics
import sys
import zlib
from collections import defaultdict
from pathlib import Path

if len(sys.argv) not in (2, 3, 4):
    raise SystemExit(f"usage: {sys.argv[0]} RESULT_ROOT [ORACLE_MARGIN_PCT [DECISION_HORIZON_MS]]")
root = Path(sys.argv[1])
oracle_margin_pct = float(sys.argv[2]) if len(sys.argv) == 3 else 1.0
if len(sys.argv) == 4:
    oracle_margin_pct = float(sys.argv[2])
decision_horizon_ms = int(sys.argv[3]) if len(sys.argv) == 4 else 1000
if oracle_margin_pct < 0:
    raise SystemExit("ORACLE_MARGIN_PCT must be non-negative")
oracle_margin = oracle_margin_pct / 100.0

design = {}
design_path = root / "design.txt"
if design_path.exists():
    for line in design_path.read_text().splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            design[key] = value
if design.get("schema") == "2":
    from analyze_motivation_v2 import main as analyze_v2
    analyze_v2(root, oracle_margin_pct, decision_horizon_ms)
    raise SystemExit(0)


def number(value):
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def finite(values):
    return [parsed for value in values if (parsed := number(value)) is not None]


def gmean(values):
    valid = [value for value in values if value > 0 and math.isfinite(value)]
    return math.exp(statistics.fmean(math.log(value) for value in valid)) if valid else float("nan")


def percentile(values, quantile):
    """Linearly interpolated percentile for a finite, non-empty sample."""
    ordered = sorted(values)
    if not ordered:
        return float("nan")
    position = (len(ordered) - 1) * quantile
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    fraction = position - lower
    return ordered[lower] * (1.0 - fraction) + ordered[upper] * fraction


def oracle_with_margin(row):
    stay, move = number(row.get("stay_ops_s")), number(row.get("move_ops_s"))
    if stay is None or move is None or stay <= 0 or move <= 0:
        return "unavailable"
    if move > stay * (1.0 + oracle_margin):
        return "move"
    if stay > move * (1.0 + oracle_margin):
        return "stay"
    return "indeterminate"


def bootstrap_loss_ci(ratios, seed, samples=2000):
    valid = [value for value in ratios if value > 0 and math.isfinite(value)]
    if len(valid) < 2:
        return float("nan"), float("nan")
    rng = random.Random(seed)
    estimates = []
    for _ in range(samples):
        draw = [valid[rng.randrange(len(valid))] for _ in valid]
        estimates.append(100.0 * (1.0 - gmean(draw)))
    estimates.sort()
    return estimates[int(0.025 * samples)], estimates[int(0.975 * samples)]


rows = []
for trial_file in sorted(root.glob("recency-*_cache-nice-*/micro-trials.csv")):
    metadata_file = trial_file.parent / "linux-knobs.txt"
    if not metadata_file.exists():
        raise SystemExit(f"missing metadata: {metadata_file}")
    meta = {}
    for line in metadata_file.read_text().splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            meta[key] = value
    with trial_file.open(newline="") as handle:
        for row in csv.DictReader(handle):
            row.update(meta)
            row["load_pair"] = f'{row.get("src_load", row.get("load", "0"))}:{row.get("dst_load", "0")}'
            src_load = int(row.get("src_load", row.get("load", "0")))
            dst_load = int(row.get("dst_load", "0"))
            row["load_direction"] = ("source-heavier" if src_load > dst_load else
                                     "destination-heavier" if src_load < dst_load else
                                     "balanced")
            row["oracle_action_margin"] = oracle_with_margin(row)
            rows.append(row)
if not rows:
    raise SystemExit(f"no micro-trials.csv files below {root}")

with (root / "linux-knob-trials.csv").open("w", newline="") as handle:
    writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)

# Keep the original zero-margin metrics and add margin-aware metrics. The
# latter prevent small run-to-run noise from becoming a migration error.
groups = defaultdict(list)
for row in rows:
    prefix = (row["recency_label"], row["recency_ns"], row["cache_nice_label"], row["cache_nice_tries"])
    groups[prefix + ("all", "all")].append(row)
    groups[prefix + (row["mode"], "all")].append(row)
    groups[prefix + (row["mode"], row["load_pair"])].append(row)

summary = []
for key, rr in sorted(groups.items()):
    tp = sum(r["oracle_action"] == "move" and r["policy_action"] == "move" for r in rr)
    tn = sum(r["oracle_action"] == "stay" and r["policy_action"] == "stay" for r in rr)
    fp = sum(r["oracle_action"] == "stay" and r["policy_action"] == "move" for r in rr)
    fn = sum(r["oracle_action"] == "move" and r["policy_action"] == "stay" for r in rr)
    precision = tp / (tp + fp) if tp + fp else float("nan")
    recall = tp / (tp + fn) if tp + fn else float("nan")
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else float("nan")

    decisive = [r for r in rr if r["oracle_action_margin"] in ("move", "stay")]
    mtp = sum(r["oracle_action_margin"] == "move" and r["policy_action"] == "move" for r in decisive)
    mtn = sum(r["oracle_action_margin"] == "stay" and r["policy_action"] == "stay" for r in decisive)
    mfp = sum(r["oracle_action_margin"] == "stay" and r["policy_action"] == "move" for r in decisive)
    mfn = sum(r["oracle_action_margin"] == "move" and r["policy_action"] == "stay" for r in decisive)
    sensitivity = mtp / (mtp + mfn) if mtp + mfn else float("nan")
    specificity = mtn / (mtn + mfp) if mtn + mfp else float("nan")
    defined_rates = [value for value in (sensitivity, specificity) if math.isfinite(value)]
    balanced = statistics.fmean(defined_rates) if defined_rates else float("nan")

    ratios = []
    for row in rr:
        policy, stay, move = number(row.get("policy_ops_s")), number(row.get("stay_ops_s")), number(row.get("move_ops_s"))
        if policy is not None and stay and move and policy > 0:
            ratios.append(policy / max(stay, move))
    # Regret is a loss and is therefore non-negative.  Independent repeated
    # measurements can make policy throughput slightly exceed both forced
    # placements; treat that sampling noise as zero regret without modifying
    # the raw per-trial CSV.
    regrets = [max(0.0, value) for value in finite(r.get("regret_pct") for r in rr)]
    summary.append(dict(
        recency_label=key[0], recency_ns=key[1], cache_nice_label=key[2], cache_nice_tries=key[3],
        mode=key[4], load_pair=key[5], trials=len(rr), tp=tp, tn=tn,
        fp_harmful_admitted=fp, fn_beneficial_blocked=fn,
        accuracy_pct=100 * (tp + tn) / len(rr), precision=precision, recall=recall, f1=f1,
        oracle_margin_pct=oracle_margin_pct, decisive_trials=len(decisive),
        indeterminate_trials=len(rr) - len(decisive), margin_tp=mtp, margin_tn=mtn,
        margin_fp_harmful_admitted=mfp, margin_fn_beneficial_blocked=mfn,
        margin_accuracy_pct=100 * (mtp + mtn) / len(decisive) if decisive else float("nan"),
        balanced_accuracy_pct=100 * balanced,
        median_regret_pct=statistics.median(regrets) if regrets else float("nan"),
        mean_regret_pct=statistics.fmean(regrets) if regrets else float("nan"),
        p95_regret_pct=percentile(regrets, 0.95),
        oracle_efficiency_geomean_pct=100 * gmean(ratios)))

with (root / "linux-knob-summary.csv").open("w", newline="") as handle:
    writer = csv.DictWriter(handle, fieldnames=list(summary[0]))
    writer.writeheader()
    writer.writerows(summary)

overall = [row for row in summary if row["mode"] == "all" and row["load_pair"] == "all"]
overall.sort(key=lambda row: (-row["balanced_accuracy_pct"], row["median_regret_pct"]))
with (root / "linux-knob-ranking.txt").open("w") as handle:
    handle.write("Ranked on the complete matrix; use a disjoint tuning set for claims.\n")
    handle.write(f"Margin-aware oracle deadband: {oracle_margin_pct:g}%.\n")
    for index, row in enumerate(overall, 1):
        handle.write(
            f'{index:2d}. recency={row["recency_label"]} ({row["recency_ns"]} ns), '
            f'cache_nice={row["cache_nice_label"]} ({row["cache_nice_tries"]}), '
            f'balanced-accuracy={row["balanced_accuracy_pct"]:.1f}%, '
            f'regret={row["median_regret_pct"]:.2f}%, '
            f'oracle-efficiency={row["oracle_efficiency_geomean_pct"]:.1f}%\n')

# The introduction uses only native Linux defaults. Forced stay represents
# source pinning; natural Linux represents no pinning. Forced stay/move maximum
# is a per-trial hindsight oracle, not a deployable policy.
intro_rows = [row for row in rows if row.get("introduction_cell") == "1"]
if not intro_rows:
    intro_rows = [row for row in rows if row.get("recency_label") == "default" and
                  row.get("cache_nice_label") in ("default", "topology-default")]

if intro_rows:
    intro_trials = []
    for row in intro_rows:
        stay, move, linux = number(row.get("stay_ops_s")), number(row.get("move_ops_s")), number(row.get("policy_ops_s"))
        if stay is None or move is None or linux is None or min(stay, move, linux) <= 0:
            continue
        oracle = max(stay, move)
        oracle_action, linux_action = row["oracle_action_margin"], row["policy_action"]
        intro_trials.append(dict(
            rep=row["rep"], mode=row["mode"], load_pair=row["load_pair"],
            load_direction=row["load_direction"],
            src_load=row.get("src_load", row.get("load", "0")), dst_load=row.get("dst_load", "0"),
            oracle_margin_pct=oracle_margin_pct, oracle_action=oracle_action,
            stay_ops_s=stay, move_ops_s=move, oracle_ops_s=oracle,
            pinned_ops_s=stay, linux_unpinned_ops_s=linux,
            pinned_oracle_ratio=stay / oracle, linux_unpinned_oracle_ratio=linux / oracle,
            pinned_bad_migration=0, pinned_bad_stay=int(oracle_action == "move"),
            linux_bad_migration=int(oracle_action == "stay" and linux_action == "move"),
            linux_bad_stay=int(oracle_action == "move" and linux_action == "stay"),
            linux_action=linux_action, observed_migrations=row.get("observed_migrations", "")))

    if intro_trials:
        with (root / "introduction-default-trials.csv").open("w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(intro_trials[0]))
            writer.writeheader()
            writer.writerows(intro_trials)

        intro_groups = defaultdict(list)
        for row in intro_trials:
            direction = row["load_direction"]
            intro_groups[("overall", "all", "all", "all")].append(row)
            intro_groups[("mode", row["mode"], "all", "all")].append(row)
            intro_groups[("direction", "all", "all", direction)].append(row)
            intro_groups[("mode_direction", row["mode"], "all", direction)].append(row)
            intro_groups[("mode_load_pair", row["mode"], row["load_pair"], direction)].append(row)

        intro_summary = []
        policies = (
            ("pinned", "pinned_oracle_ratio", "pinned_bad_migration", "pinned_bad_stay"),
            ("linux-unpinned", "linux_unpinned_oracle_ratio", "linux_bad_migration", "linux_bad_stay"))
        for (scope, mode, load_pair, load_direction), rr in sorted(intro_groups.items()):
            for policy, ratio_field, bad_migration_field, bad_stay_field in policies:
                ratios = [float(row[ratio_field]) for row in rr]
                loss = 100.0 * (1.0 - gmean(ratios))
                seed = zlib.crc32(f"{scope}:{mode}:{load_pair}:{policy}".encode())
                ci_low, ci_high = bootstrap_loss_ci(ratios, seed) if scope != "mode_load_pair" else (float("nan"), float("nan"))
                bad_migrations = sum(int(row[bad_migration_field]) for row in rr)
                bad_stays = sum(int(row[bad_stay_field]) for row in rr)
                decisive = sum(row["oracle_action"] in ("move", "stay") for row in rr)
                intro_summary.append(dict(
                    scope=scope, mode=mode, load_pair=load_pair,
                    load_direction=load_direction, policy=policy, trials=len(rr),
                    oracle_margin_pct=oracle_margin_pct, decisive_opportunities=decisive,
                    indeterminate_trials=len(rr) - decisive,
                    throughput_oracle_geomean_ratio=gmean(ratios),
                    throughput_gap_to_oracle_pct=loss,
                    throughput_gap_ci_low_pct=ci_low, throughput_gap_ci_high_pct=ci_high,
                    bad_migrations=bad_migrations, bad_stays=bad_stays,
                    bad_opportunities=bad_migrations + bad_stays,
                    bad_opportunity_rate_pct=(100.0 * (bad_migrations + bad_stays) / decisive
                                              if decisive else float("nan"))))

        with (root / "introduction-default-summary.csv").open("w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(intro_summary[0]))
            writer.writeheader()
            writer.writerows(intro_summary)
    else:
        print("warning: default/default cell had no valid introduction trials", file=sys.stderr)
else:
    print("warning: no completed default/default cell; introduction outputs omitted", file=sys.stderr)

print(f"wrote {len(rows)} sweep trials and {len(summary)} sweep summaries")
if intro_rows:
    print(f"introduction cell: {len(intro_rows)} paired default/default trials")
