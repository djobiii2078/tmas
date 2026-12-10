#!/usr/bin/env python3
"""Analyze randomized Linux/TMAS policy blocks against one frozen oracle."""
import csv
import math
import random
import statistics
import zlib
from collections import defaultdict
from pathlib import Path


def number(value, default=None):
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return default
    return parsed if math.isfinite(parsed) else default


def gmean(values):
    valid = [value for value in values if value is not None and value > 0 and math.isfinite(value)]
    return math.exp(statistics.fmean(math.log(value) for value in valid)) if valid else float("nan")


def percentile(values, quantile):
    ordered = sorted(value for value in values if value is not None and math.isfinite(value))
    if not ordered:
        return float("nan")
    position = (len(ordered) - 1) * quantile
    lower, upper = math.floor(position), math.ceil(position)
    if lower == upper:
        return ordered[lower]
    fraction = position - lower
    return ordered[lower] * (1 - fraction) + ordered[upper] * fraction


def read_kv(path):
    result = {}
    for line in path.read_text().splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            result[key] = value
    return result


def write_csv(path, rows, fallback_fields):
    fields = list(rows[0]) if rows else fallback_fields
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader(); writer.writerows(rows)


def bootstrap_loss_ci(ratios, seed, samples=2000):
    valid = [value for value in ratios if value > 0 and math.isfinite(value)]
    if len(valid) < 2:
        return float("nan"), float("nan")
    rng = random.Random(seed)
    estimates = []
    for _ in range(samples):
        draw = [valid[rng.randrange(len(valid))] for _ in valid]
        estimates.append(max(0.0, 100.0 * (1.0 - gmean(draw))))
    estimates.sort()
    return estimates[int(0.025 * samples)], estimates[int(0.975 * samples)]


def bootstrap_gmean_ci(ratios, seed, samples=2000):
    valid = [value for value in ratios if value > 0 and math.isfinite(value)]
    if len(valid) < 2:
        return float("nan"), float("nan")
    rng = random.Random(seed)
    estimates = []
    for _ in range(samples):
        draw = [valid[rng.randrange(len(valid))] for _ in valid]
        estimates.append(gmean(draw))
    estimates.sort()
    return estimates[int(0.025 * samples)], estimates[int(0.975 * samples)]


def main(root, oracle_margin_pct=1.0, decision_horizon_ms=1000):
    root = Path(root)
    design = read_kv(root / "design.txt")
    expected_repetitions = int(design["repetitions"])
    margin = oracle_margin_pct / 100.0
    horizon_ns = int(decision_horizon_ms) * 1_000_000
    placement_rows = []
    for source in sorted(root.glob("round-*/*/placement-trials.csv")) + \
                  sorted(root.glob("round-*/linux/*/placement-trials.csv")):
        meta_path = source.parent / "policy-meta.txt"
        if not meta_path.exists():
            raise SystemExit(f"missing metadata: {meta_path}")
        meta = read_kv(meta_path)
        with source.open(newline="") as handle:
            for row in csv.DictReader(handle):
                row.update(meta)
                row["rep"] = meta["sweep_rep"]
                row["load_pair"] = f'{row["src_load"]}:{row["dst_load"]}'
                placement_rows.append(row)
    if not placement_rows:
        raise SystemExit(f"no schema-v2 placement-trials.csv files below {root}")

    # A single frozen reference is estimated across randomized rounds.  Knob
    # settings therefore cannot receive different labels from reference noise.
    oracle_samples = defaultdict(lambda: {"stay": [], "move": []})
    for row in placement_rows:
        if row["policy_label"] == "oracle" and row["placement"] in ("stay", "move"):
            key = (row["mode"], row["src_load"], row["dst_load"])
            oracle_samples[key][row["placement"]].append(float(row["throughput_ops_s"]))
    oracle = {}
    reference_rows = []
    for key, samples in sorted(oracle_samples.items()):
        if not samples["stay"] or not samples["move"]:
            raise SystemExit(f"incomplete oracle samples for {key}")
        if len(samples["stay"]) != expected_repetitions or len(samples["move"]) != expected_repetitions:
            raise SystemExit(
                f"incomplete oracle cell {key}: stay={len(samples['stay'])}, "
                f"move={len(samples['move'])}, expected={expected_repetitions}")
        stay = statistics.median(samples["stay"])
        move = statistics.median(samples["move"])
        if move > stay * (1.0 + margin):
            action = "move"
        elif stay > move * (1.0 + margin):
            action = "stay"
        else:
            action = "indeterminate"
        oracle[key] = (stay, move, action)
        reference_rows.append(dict(
            mode=key[0], src_load=key[1], dst_load=key[2], load_pair=f"{key[1]}:{key[2]}",
            stay_samples=len(samples["stay"]), move_samples=len(samples["move"]),
            stay_median_ops_s=stay, move_median_ops_s=move,
            move_vs_stay_pct=100.0 * (move / stay - 1.0), oracle_margin_pct=oracle_margin_pct,
            oracle_action=action))
    write_csv(root / "oracle-reference.csv", reference_rows,
              ["mode", "src_load", "dst_load", "oracle_action"])

    policy_rows = []
    for row in placement_rows:
        if row["policy_label"] not in ("linux", "tmas") or row["placement"] != "linux":
            continue
        key = (row["mode"], row["src_load"], row["dst_load"])
        if key not in oracle:
            raise SystemExit(f"missing frozen oracle for {key}")
        stay, move, oracle_action = oracle[key]
        reference = max(stay, move)
        throughput = float(row["throughput_ops_s"])
        first_ns = int(row.get("first_migration_ns") or -1)
        if first_ns < 0:
            migration_outcome = "absent"
        elif first_ns <= horizon_ns:
            migration_outcome = "immediate"
        else:
            migration_outcome = "late"
        policy_action = "move" if migration_outcome == "immediate" else "stay"
        decisive = oracle_action in ("move", "stay")
        harmful = int(decisive and oracle_action == "stay" and policy_action == "move")
        missed = int(decisive and oracle_action == "move" and policy_action == "stay")
        signed_regret = 100.0 * (reference - throughput) / reference
        policy_rows.append(dict(
            policy=row["policy_label"], scheduler=row["scheduler"], cas=row["cas"],
            tmas_profile=row["tmas_profile"], rep=row["sweep_rep"],
            collection_index=row["collection_index"], mode=row["mode"],
            src_load=row["src_load"], dst_load=row["dst_load"], load_pair=row["load_pair"],
            recency_label=row["recency_label"], recency_ns=row["recency_ns"],
            cache_nice_label=row["cache_nice_label"], cache_nice_tries=row["cache_nice_tries"],
            oracle_margin_pct=oracle_margin_pct, decision_horizon_ms=decision_horizon_ms,
            stay_reference_ops_s=stay, move_reference_ops_s=move,
            oracle_ops_s=reference, oracle_action=oracle_action,
            policy_ops_s=throughput, policy_action=policy_action,
            migration_outcome=migration_outcome, first_migration_ns=first_ns,
            initial_cpu=row.get("initial_cpu", ""), final_cpu=row.get("final_cpu", ""),
            observed_migrations=row.get("observed_migrations", ""),
            src_residency_ns=row.get("src_residency_ns", ""),
            dst_residency_ns=row.get("dst_residency_ns", ""),
            correct_action=int(decisive and policy_action == oracle_action),
            harmful_move=harmful, missed_move=missed,
            late_beneficial_move=int(missed and migration_outcome == "late"),
            absent_beneficial_move=int(missed and migration_outcome == "absent"),
            signed_regret_pct=signed_regret, regret_pct=max(0.0, signed_regret),
            policy_above_reference=int(signed_regret < 0),
            oracle_efficiency_ratio=throughput / reference))
    write_csv(root / "policy-trials.csv", policy_rows,
              ["policy", "rep", "mode", "load_pair"])
    linux_rows = [row for row in policy_rows if row["policy"] == "linux"]
    write_csv(root / "linux-knob-trials.csv", linux_rows,
              ["policy", "rep", "mode", "load_pair"])

    # Refuse to summarize partial campaigns. Otherwise a failed late round can
    # change the apparent winner while still leaving syntactically valid CSVs.
    policy_cells = defaultdict(list)
    for row in policy_rows:
        key = (row["policy"], row["recency_label"], row["cache_nice_label"],
               row["mode"], row["load_pair"])
        policy_cells[key].append(row)
    incomplete = [(key, len(rows)) for key, rows in policy_cells.items()
                  if len(rows) != expected_repetitions]
    if incomplete:
        preview = "; ".join(f"{key}={count}" for key, count in incomplete[:8])
        raise SystemExit(f"incomplete policy cells (expected {expected_repetitions}): {preview}")
    modes = design["modes"].split(",")
    load_pairs = design["load_pairs"].split(",")
    recencies = design["recency_values"].split(",")
    nice_values = design["cache_nice_values"].split(",")
    expected_linux = {("linux", recency, nice, mode, pair)
                      for recency in recencies for nice in nice_values
                      for mode in modes for pair in load_pairs}
    missing = expected_linux - set(policy_cells)
    if missing:
        preview = "; ".join(map(str, sorted(missing)[:8]))
        raise SystemExit(f"missing Linux policy cells: {preview}")
    if design.get("compare_tmas") == "1":
        expected_tmas = {("tmas", "default", "default", mode, pair)
                         for mode in modes for pair in load_pairs}
        missing = expected_tmas - set(policy_cells)
        if missing:
            preview = "; ".join(map(str, sorted(missing)[:8]))
            raise SystemExit(f"missing TMAS policy cells: {preview}")

    groups = defaultdict(list)
    for row in policy_rows:
        prefix = (row["policy"], row["recency_label"], row["recency_ns"],
                  row["cache_nice_label"], row["cache_nice_tries"], row["tmas_profile"])
        groups[prefix + ("all", "all")].append(row)
        groups[prefix + (row["mode"], "all")].append(row)
        groups[prefix + (row["mode"], row["load_pair"])].append(row)
    summaries = []
    for key, rows in sorted(groups.items()):
        decisive = [row for row in rows if row["oracle_action"] in ("move", "stay")]
        tp = sum(row["oracle_action"] == "move" and row["policy_action"] == "move" for row in decisive)
        tn = sum(row["oracle_action"] == "stay" and row["policy_action"] == "stay" for row in decisive)
        fp = sum(row["harmful_move"] for row in decisive)
        fn = sum(row["missed_move"] for row in decisive)
        sensitivity = tp / (tp + fn) if tp + fn else float("nan")
        specificity = tn / (tn + fp) if tn + fp else float("nan")
        precision = tp / (tp + fp) if tp + fp else float("nan")
        f1 = (2 * precision * sensitivity / (precision + sensitivity)
              if math.isfinite(precision) and math.isfinite(sensitivity)
              and precision + sensitivity else float("nan"))
        rates = [value for value in (sensitivity, specificity) if math.isfinite(value)]
        regrets = [float(row["regret_pct"]) for row in rows]
        signed = [float(row["signed_regret_pct"]) for row in rows]
        migrated_ns = [int(row["first_migration_ns"]) for row in rows
                       if int(row["first_migration_ns"]) >= 0]
        summaries.append(dict(
            policy=key[0], recency_label=key[1], recency_ns=key[2],
            cache_nice_label=key[3], cache_nice_tries=key[4], tmas_profile=key[5],
            mode=key[6], load_pair=key[7], trials=len(rows), decisive_trials=len(decisive),
            indeterminate_trials=len(rows) - len(decisive), margin_tp=tp, margin_tn=tn,
            margin_fp_harmful_admitted=fp, margin_fn_beneficial_blocked=fn,
            margin_accuracy_pct=100.0 * (tp + tn) / len(decisive) if decisive else float("nan"),
            balanced_accuracy_pct=100.0 * statistics.fmean(rates) if rates else float("nan"),
            move_precision_pct=100.0 * precision,
            move_recall_pct=100.0 * sensitivity,
            stay_specificity_pct=100.0 * specificity,
            move_f1_pct=100.0 * f1,
            immediate_migrations=sum(row["migration_outcome"] == "immediate" for row in rows),
            late_migrations=sum(row["migration_outcome"] == "late" for row in rows),
            absent_migrations=sum(row["migration_outcome"] == "absent" for row in rows),
            late_beneficial_moves=sum(row["late_beneficial_move"] for row in rows),
            absent_beneficial_moves=sum(row["absent_beneficial_move"] for row in rows),
            median_first_migration_ms=(statistics.median(migrated_ns) / 1e6 if migrated_ns else float("nan")),
            median_regret_pct=statistics.median(regrets), mean_regret_pct=statistics.fmean(regrets),
            p95_regret_pct=percentile(regrets, 0.95), mean_signed_regret_pct=statistics.fmean(signed),
            policy_above_reference_runs=sum(row["policy_above_reference"] for row in rows),
            oracle_efficiency_geomean_pct=100.0 * gmean(
                [float(row["oracle_efficiency_ratio"]) for row in rows])))
    write_csv(root / "policy-summary.csv", summaries,
              ["policy", "mode", "load_pair", "trials"])
    linux_summaries = [row for row in summaries if row["policy"] == "linux"]
    write_csv(root / "linux-knob-summary.csv", linux_summaries,
              ["policy", "mode", "load_pair", "trials"])

    overall_linux = [row for row in linux_summaries
                     if row["mode"] == "all" and row["load_pair"] == "all"]
    overall_linux.sort(key=lambda row: (-float(row["balanced_accuracy_pct"]),
                                       float(row["median_regret_pct"])))
    with (root / "linux-knob-ranking.txt").open("w") as handle:
        handle.write("Frozen median stay/move reference; randomized collection blocks.\n")
        handle.write(f"Oracle deadband={oracle_margin_pct:g}%; timely-migration horizon={decision_horizon_ms} ms.\n")
        for index, row in enumerate(overall_linux, 1):
            handle.write(
                f'{index:2d}. recency={row["recency_label"]} ({row["recency_ns"]} ns), '
                f'cache_nice={row["cache_nice_label"]} ({row["cache_nice_tries"]}), '
                f'balanced-accuracy={float(row["balanced_accuracy_pct"]):.1f}%, '
                f'p95-regret={float(row["p95_regret_pct"]):.1f}%, '
                f'oracle-efficiency={float(row["oracle_efficiency_geomean_pct"]):.1f}%\n')

    # A compact direct comparison at native Linux knobs.
    comparison = [row for row in summaries if row["mode"] == "all" and row["load_pair"] == "all"
                  and ((row["policy"] == "linux" and row["recency_label"] == "default"
                        and row["cache_nice_label"] in ("default", "topology-default"))
                       or row["policy"] == "tmas")]
    write_csv(root / "default-linux-vs-tmas.csv", comparison,
              ["policy", "trials", "balanced_accuracy_pct", "oracle_efficiency_geomean_pct"])
    default_by_scope = {(row["mode"], row["load_pair"]): row for row in summaries
                        if row["policy"] == "linux" and row["recency_label"] == "default"
                        and row["cache_nice_label"] in ("default", "topology-default")}
    tmas_by_scope = {(row["mode"], row["load_pair"]): row for row in summaries
                     if row["policy"] == "tmas"}
    deltas = []
    for scope in sorted(default_by_scope.keys() & tmas_by_scope.keys()):
        linux, tmas = default_by_scope[scope], tmas_by_scope[scope]
        deltas.append(dict(
            mode=scope[0], load_pair=scope[1], linux_trials=linux["trials"],
            tmas_trials=tmas["trials"],
            linux_balanced_accuracy_pct=linux["balanced_accuracy_pct"],
            tmas_balanced_accuracy_pct=tmas["balanced_accuracy_pct"],
            balanced_accuracy_delta_pp=(float(tmas["balanced_accuracy_pct"]) -
                                        float(linux["balanced_accuracy_pct"])),
            linux_p95_regret_pct=linux["p95_regret_pct"],
            tmas_p95_regret_pct=tmas["p95_regret_pct"],
            p95_regret_delta_pp=(float(tmas["p95_regret_pct"]) -
                                 float(linux["p95_regret_pct"])),
            linux_oracle_efficiency_pct=linux["oracle_efficiency_geomean_pct"],
            tmas_oracle_efficiency_pct=tmas["oracle_efficiency_geomean_pct"],
            oracle_efficiency_delta_pp=(float(tmas["oracle_efficiency_geomean_pct"]) -
                                        float(linux["oracle_efficiency_geomean_pct"])),
            linux_late_migrations=linux["late_migrations"],
            tmas_late_migrations=tmas["late_migrations"],
            linux_missed_moves=linux["margin_fn_beneficial_blocked"],
            tmas_missed_moves=tmas["margin_fn_beneficial_blocked"]))
    write_csv(root / "linux-vs-tmas-deltas.csv", deltas,
              ["mode", "load_pair", "balanced_accuracy_delta_pp",
               "p95_regret_delta_pp", "oracle_efficiency_delta_pp"])

    # Match TMAS to native Linux by randomized round and workload cell. This
    # is the performance comparison; oracle-normalized accuracy is diagnostic.
    def trial_key(row):
        return row["rep"], row["mode"], row["load_pair"]
    native_linux = {trial_key(row): row for row in policy_rows
                    if row["policy"] == "linux" and row["recency_label"] == "default"
                    and row["cache_nice_label"] in ("default", "topology-default")}
    tmas_trials = {trial_key(row): row for row in policy_rows if row["policy"] == "tmas"}
    paired = []
    for key in sorted(native_linux.keys() & tmas_trials.keys()):
        linux, tmas = native_linux[key], tmas_trials[key]
        linux_tp = float(linux["policy_ops_s"]); tmas_tp = float(tmas["policy_ops_s"])
        paired.append(dict(
            rep=key[0], mode=key[1], load_pair=key[2],
            linux_ops_s=linux_tp, tmas_ops_s=tmas_tp,
            tmas_over_linux_ratio=tmas_tp / linux_tp,
            tmas_over_linux_delta_pct=100.0 * (tmas_tp / linux_tp - 1.0),
            oracle_action=linux["oracle_action"], linux_action=linux["policy_action"],
            tmas_action=tmas["policy_action"],
            linux_regret_pct=linux["regret_pct"], tmas_regret_pct=tmas["regret_pct"]))
    if design.get("compare_tmas") == "1":
        expected_pairs = expected_repetitions * len(modes) * len(load_pairs)
        if len(paired) != expected_pairs:
            raise SystemExit(f"incomplete native-Linux/TMAS pairing: {len(paired)} != {expected_pairs}")
    write_csv(root / "linux-vs-tmas-paired.csv", paired,
              ["rep", "mode", "load_pair", "tmas_over_linux_ratio"])
    paired_groups = defaultdict(list)
    for row in paired:
        paired_groups[("all", "all")].append(row)
        paired_groups[(row["mode"], "all")].append(row)
        paired_groups[(row["mode"], row["load_pair"])].append(row)
    paired_summary = []
    for (mode, load_pair), rows in sorted(paired_groups.items()):
        ratios = [float(row["tmas_over_linux_ratio"]) for row in rows]
        estimate = gmean(ratios)
        seed_value = zlib.crc32(f"tmas-linux:{mode}:{load_pair}".encode())
        ci_low, ci_high = bootstrap_gmean_ci(ratios, seed_value)
        paired_summary.append(dict(
            mode=mode, load_pair=load_pair, matched_trials=len(rows),
            tmas_over_linux_geomean_ratio=estimate,
            tmas_over_linux_delta_pct=100.0 * (estimate - 1.0),
            ratio_ci_low=ci_low, ratio_ci_high=ci_high,
            delta_ci_low_pct=100.0 * (ci_low - 1.0),
            delta_ci_high_pct=100.0 * (ci_high - 1.0),
            tmas_faster_trials=sum(float(row["tmas_over_linux_ratio"]) > 1 for row in rows),
            linux_faster_trials=sum(float(row["tmas_over_linux_ratio"]) < 1 for row in rows)))
    write_csv(root / "linux-vs-tmas-paired-summary.csv", paired_summary,
              ["mode", "load_pair", "matched_trials", "tmas_over_linux_delta_pct",
               "delta_ci_low_pct", "delta_ci_high_pct"])

    # Preserve the introduction plot interface using frozen references.
    intro = [row for row in linux_rows if row["recency_label"] == "default"
             and row["cache_nice_label"] in ("default", "topology-default")]
    intro_trials = []
    for row in intro:
        stay = float(row["stay_reference_ops_s"]); reference = float(row["oracle_ops_s"])
        intro_trials.append(dict(
            rep=row["rep"], mode=row["mode"], load_pair=row["load_pair"],
            load_direction=("source-heavier" if int(row["src_load"]) > int(row["dst_load"])
                            else "destination-heavier" if int(row["src_load"]) < int(row["dst_load"])
                            else "balanced"),
            src_load=row["src_load"], dst_load=row["dst_load"],
            oracle_margin_pct=oracle_margin_pct, oracle_action=row["oracle_action"],
            stay_ops_s=stay, move_ops_s=row["move_reference_ops_s"], oracle_ops_s=reference,
            pinned_ops_s=stay, linux_unpinned_ops_s=row["policy_ops_s"],
            pinned_oracle_ratio=stay/reference, linux_unpinned_oracle_ratio=float(row["oracle_efficiency_ratio"]),
            pinned_bad_migration=0, pinned_bad_stay=int(row["oracle_action"] == "move"),
            linux_bad_migration=row["harmful_move"], linux_bad_stay=row["missed_move"],
            linux_action=row["policy_action"], migration_outcome=row["migration_outcome"],
            first_migration_ns=row["first_migration_ns"], observed_migrations=row["observed_migrations"]))
    write_csv(root / "introduction-default-trials.csv", intro_trials,
              ["rep", "mode", "load_pair", "oracle_action"])

    intro_groups = defaultdict(list)
    for row in intro_trials:
        direction = row["load_direction"]
        intro_groups[("overall", "all", "all", "all")].append(row)
        intro_groups[("mode", row["mode"], "all", "all")].append(row)
        intro_groups[("direction", "all", "all", direction)].append(row)
        intro_groups[("mode_direction", row["mode"], "all", direction)].append(row)
        intro_groups[("mode_load_pair", row["mode"], row["load_pair"], direction)].append(row)
    intro_summary = []
    policies = (("pinned", "pinned_oracle_ratio", "pinned_bad_migration", "pinned_bad_stay"),
                ("linux-unpinned", "linux_unpinned_oracle_ratio", "linux_bad_migration", "linux_bad_stay"))
    for (scope, mode, load_pair, direction), rows in sorted(intro_groups.items()):
        for policy, ratio_field, bad_move_field, bad_stay_field in policies:
            ratios = [float(row[ratio_field]) for row in rows]
            seed_value = zlib.crc32(f"{scope}:{mode}:{load_pair}:{policy}".encode())
            ci_low, ci_high = bootstrap_loss_ci(ratios, seed_value) if scope != "mode_load_pair" else (float("nan"), float("nan"))
            bad_moves = sum(int(row[bad_move_field]) for row in rows)
            bad_stays = sum(int(row[bad_stay_field]) for row in rows)
            decisive = sum(row["oracle_action"] in ("move", "stay") for row in rows)
            intro_summary.append(dict(
                scope=scope, mode=mode, load_pair=load_pair, load_direction=direction,
                policy=policy, trials=len(rows), oracle_margin_pct=oracle_margin_pct,
                decisive_opportunities=decisive, indeterminate_trials=len(rows)-decisive,
                throughput_oracle_geomean_ratio=gmean(ratios),
                throughput_gap_to_oracle_pct=max(0.0, 100.0*(1.0-gmean(ratios))),
                throughput_gap_ci_low_pct=ci_low, throughput_gap_ci_high_pct=ci_high,
                bad_migrations=bad_moves, bad_stays=bad_stays,
                bad_opportunities=bad_moves+bad_stays,
                bad_opportunity_rate_pct=(100.0*(bad_moves+bad_stays)/decisive if decisive else float("nan"))))
    write_csv(root / "introduction-default-summary.csv", intro_summary,
              ["scope", "mode", "load_pair", "policy"])
    print(f"wrote {len(reference_rows)} frozen oracle cells, {len(policy_rows)} policy trials, and {len(summaries)} summaries")
