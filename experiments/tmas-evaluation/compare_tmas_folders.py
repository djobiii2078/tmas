#!/usr/bin/env python3
"""Compare TMAS runs from two matrix roots and select an alternate TMAS run.

The preferred input layout is:

    ROOT/admission-<bytes>/tmas/micro-trials.csv

``policy-trials.csv`` and a direct ``micro-trials.csv`` are also accepted.  If
raw trials are unavailable, the script falls back to the TMAS rows in
``matrix-summary.csv``.  Raw trials enable paired confidence intervals and an
exact McNemar test; summary-only input does not.
"""

import argparse
import csv
import math
import random
import statistics
from collections import defaultdict
from pathlib import Path


MATRIX_FIELDS = [
    "policy", "mode", "working_set_bytes", "trials", "accuracy",
    "balanced_accuracy", "precision", "recall", "f1", "true_move",
    "true_stay", "harmful_move", "missed_beneficial_move",
    "median_regret_pct", "mean_regret_pct",
]


def parse_args():
    parser = argparse.ArgumentParser(
        description="Compare TMAS in two result roots and optionally replace "
                    "the reference matrix's TMAS rows with the candidate run."
    )
    parser.add_argument("reference_root", help="original matrix/result root")
    parser.add_argument("candidate_root", help="rerun root containing TMAS results")
    parser.add_argument("--output", help="output directory (default: candidate root/comparison-vs-REFERENCE)")
    parser.add_argument("--reference-label", default="reference")
    parser.add_argument("--candidate-label", default="candidate")
    parser.add_argument("--bootstrap-samples", type=int, default=5000)
    parser.add_argument("--seed", type=int, default=2027)
    parser.add_argument("--expect-candidate-fixed-cost-ns", type=int,
                        help="fail unless candidate metadata records this C_fixed value")
    parser.add_argument("--regret-tie-epsilon", type=float, default=0.1,
                        help="absolute regret delta in percentage points counted as a tie")
    return parser.parse_args()


def read_csv(path):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream))


def infer_size(path, row):
    if row.get("working_set_bytes") not in (None, "", "all"):
        return row["working_set_bytes"]
    for part in reversed(path.parts):
        if part.startswith("admission-"):
            return part[len("admission-"):]
    raise SystemExit(f"cannot infer working-set size for {path}")


def candidate_trial_files(root):
    """Return one preferred trial file per admission directory."""
    selected = []
    admissions = sorted(path for path in root.glob("admission-*") if path.is_dir())
    if admissions:
        for admission in admissions:
            preferred = admission / "tmas" / "micro-trials.csv"
            combined = admission / "policy-trials.csv"
            direct = admission / "micro-trials.csv"
            if preferred.is_file():
                selected.append((preferred, False))
            elif combined.is_file():
                selected.append((combined, True))
            elif direct.is_file():
                selected.append((direct, False))
        return selected

    # Also accept a single admission directory or a direct TMAS phase.
    for path, filter_policy in (
        (root / "tmas" / "micro-trials.csv", False),
        (root / "micro-trials.csv", False),
        (root / "policy-trials.csv", True),
    ):
        if path.is_file():
            return [(path, filter_policy)]
    return []


def load_tmas_trials(root):
    files = candidate_trial_files(root)
    rows = []
    for path, filter_policy in files:
        for row in read_csv(path):
            if filter_policy and row.get("policy") != "tmas":
                continue
            row = dict(row)
            row["working_set_bytes"] = infer_size(path, row)
            row["source_file"] = str(path)
            rows.append(row)
    if not rows:
        return []
    required = {"mode", "rep", "oracle_action", "policy_action",
                "correct_action", "harmful_move", "missed_move", "regret_pct"}
    missing = required - set(rows[0])
    if missing:
        raise SystemExit(f"TMAS trial file is missing columns {sorted(missing)}: "
                         f"{rows[0]['source_file']}")
    for row in rows:
        row["src_load"] = row.get("src_load") or row.get("load") or "0"
        row["dst_load"] = row.get("dst_load") or "0"
    return rows


def recorded_fixed_costs(root):
    paths = list(root.glob("admission-*/tmas/meta-*/tmas-sysctls.txt"))
    paths += list(root.glob("tmas/meta-*/tmas-sysctls.txt"))
    paths += list(root.glob("meta-*/tmas-sysctls.txt"))
    records = []
    for path in sorted(set(paths)):
        values = {}
        with path.open() as stream:
            for line in stream:
                key, separator, value = line.strip().partition("=")
                if separator:
                    values[key] = value
        if "sched_tmas_fixed_cost_ns" in values:
            records.append((path, int(values["sched_tmas_fixed_cost_ns"])))
    return records


def verify_candidate_fixed_cost(root, expected):
    if expected is None:
        return
    records = recorded_fixed_costs(root)
    if not records:
        raise SystemExit(
            "candidate C_fixed could not be verified: no tmas-sysctls.txt metadata found"
        )
    wrong = [(path, value) for path, value in records if value != expected]
    if wrong:
        examples = ", ".join(f"{path}={value}" for path, value in wrong[:3])
        raise SystemExit(
            f"candidate C_fixed mismatch; expected {expected} ns ({examples})"
        )
    print(f"verified candidate C_fixed={expected} ns in {len(records)} metadata files")


def trial_key(row):
    return (row["working_set_bytes"], row["mode"], row["src_load"],
            row["dst_load"], row["rep"])


def unique_index(rows, label):
    index = {}
    duplicates = []
    for row in rows:
        key = trial_key(row)
        if key in index:
            duplicates.append(key)
        index[key] = row
    if duplicates:
        examples = ", ".join(map(str, duplicates[:3]))
        raise SystemExit(f"duplicate {label} trial keys (examples: {examples})")
    return index


def safe_div(numerator, denominator):
    return numerator / denominator if denominator else float("nan")


def metrics(rows):
    n = len(rows)
    tp = sum(row["oracle_action"] == "move" and row["policy_action"] == "move"
             for row in rows)
    tn = sum(row["oracle_action"] == "stay" and row["policy_action"] == "stay"
             for row in rows)
    fp = sum(int(row["harmful_move"]) for row in rows)
    fn = sum(int(row["missed_move"]) for row in rows)
    recall = safe_div(tp, tp + fn)
    specificity = safe_div(tn, tn + fp)
    precision = safe_div(tp, tp + fp)
    f1 = safe_div(2 * precision * recall, precision + recall)
    regrets = [float(row["regret_pct"]) for row in rows]
    return {
        "trials": n,
        "accuracy": safe_div(tp + tn, n),
        "balanced_accuracy": (recall + specificity) / 2,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "true_move": tp,
        "true_stay": tn,
        "harmful_move": fp,
        "missed_beneficial_move": fn,
        "move_rate": safe_div(tp + fp, n),
        "median_regret_pct": statistics.median(regrets),
        "mean_regret_pct": statistics.fmean(regrets),
    }


def quantile(values, probability):
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    lo, hi = math.floor(position), math.ceil(position)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (position - lo)


def bootstrap_mean_ci(deltas, samples, seed):
    if not deltas or samples <= 0:
        return float("nan"), float("nan")
    rng = random.Random(seed)
    n = len(deltas)
    estimates = []
    for _ in range(samples):
        estimates.append(sum(deltas[rng.randrange(n)] for _ in range(n)) / n)
    return quantile(estimates, 0.025), quantile(estimates, 0.975)


def mcnemar_exact_p(candidate_only_correct, reference_only_correct):
    discordant = candidate_only_correct + reference_only_correct
    if discordant == 0:
        return 1.0
    tail = min(candidate_only_correct, reference_only_correct)
    probability = sum(math.comb(discordant, k) for k in range(tail + 1)) / (2 ** discordant)
    return min(1.0, 2 * probability)


def group_specs(pairs):
    specs = [("overall", "all", "all", "all", pairs)]
    modes = sorted({pair[0]["mode"] for pair in pairs})
    sizes = sorted({pair[0]["working_set_bytes"] for pair in pairs}, key=lambda x: int(x))
    loads = sorted({(pair[0]["src_load"], pair[0]["dst_load"])
                    for pair in pairs}, key=lambda x: (int(x[0]), int(x[1])))
    for mode in modes:
        mode_pairs = [p for p in pairs if p[0]["mode"] == mode]
        specs.append(("mode", mode, "all", "all", mode_pairs))
        for size in sizes:
            selected = [p for p in mode_pairs if p[0]["working_set_bytes"] == size]
            if selected:
                specs.append(("mode-size", mode, size, "all", selected))
        for src_load, dst_load in loads:
            selected = [p for p in mode_pairs
                        if (p[0]["src_load"], p[0]["dst_load"]) ==
                        (src_load, dst_load)]
            if selected:
                specs.append(("mode-load", mode, "all",
                              f"{src_load}:{dst_load}", selected))
        for size in sizes:
            for src_load, dst_load in loads:
                selected = [p for p in mode_pairs
                            if p[0]["working_set_bytes"] == size and
                            (p[0]["src_load"], p[0]["dst_load"]) ==
                            (src_load, dst_load)]
                if selected:
                    specs.append(("cell", mode, size,
                                  f"{src_load}:{dst_load}", selected))
    return specs


def comparison_summary(pairs, args):
    output = []
    for group_index, (scope, mode, size, load, selected) in enumerate(group_specs(pairs)):
        reference_rows = [pair[0] for pair in selected]
        candidate_rows = [pair[1] for pair in selected]
        ref = metrics(reference_rows)
        cand = metrics(candidate_rows)
        deltas = [float(c["regret_pct"]) - float(r["regret_pct"])
                  for r, c in selected]
        ci_low, ci_high = bootstrap_mean_ci(
            deltas, args.bootstrap_samples, args.seed + group_index
        )
        epsilon = args.regret_tie_epsilon
        wins = sum(delta < -epsilon for delta in deltas)
        losses = sum(delta > epsilon for delta in deltas)
        ties = len(deltas) - wins - losses
        candidate_only_correct = sum(
            int(c["correct_action"]) and not int(r["correct_action"])
            for r, c in selected
        )
        reference_only_correct = sum(
            int(r["correct_action"]) and not int(c["correct_action"])
            for r, c in selected
        )
        src_load, dst_load = (load.split(":", 1) if ":" in load else
                              ("all", "all"))
        row = {
            "scope": scope, "mode": mode, "working_set_bytes": size,
            "load_pair": load, "src_load": src_load, "dst_load": dst_load,
            "paired_trials": len(selected),
            "oracle_action_agreement": statistics.fmean(
                r["oracle_action"] == c["oracle_action"] for r, c in selected
            ),
            "policy_action_agreement": statistics.fmean(
                r["policy_action"] == c["policy_action"] for r, c in selected
            ),
        }
        for prefix, values in ((args.reference_label, ref), (args.candidate_label, cand)):
            for key, value in values.items():
                row[f"{prefix}_{key}"] = value
        row.update({
            "delta_accuracy_pp": 100 * (cand["accuracy"] - ref["accuracy"]),
            "delta_balanced_accuracy_pp": 100 * (
                cand["balanced_accuracy"] - ref["balanced_accuracy"]
            ),
            "delta_f1_pp": 100 * (cand["f1"] - ref["f1"]),
            "delta_move_rate_pp": 100 * (cand["move_rate"] - ref["move_rate"]),
            "paired_mean_regret_delta_pp": statistics.fmean(deltas),
            "paired_mean_regret_delta_ci_low_pp": ci_low,
            "paired_mean_regret_delta_ci_high_pp": ci_high,
            "paired_median_regret_delta_pp": statistics.median(deltas),
            "candidate_regret_wins": wins,
            "regret_ties": ties,
            "candidate_regret_losses": losses,
            "candidate_correct_reference_wrong": candidate_only_correct,
            "reference_correct_candidate_wrong": reference_only_correct,
            "mcnemar_exact_p": mcnemar_exact_p(
                candidate_only_correct, reference_only_correct
            ),
        })
        output.append(row)
    return output


def aggregate_matrix_rows(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[("all", "all")].append(row)
        groups[(row["mode"], "all")].append(row)
        groups[(row["mode"], row["working_set_bytes"])].append(row)
    output = []
    for (mode, size), selected in sorted(groups.items()):
        row = {"policy": "tmas", "mode": mode, "working_set_bytes": size}
        values = metrics(selected)
        row.update({field: values[field] for field in MATRIX_FIELDS if field in values})
        output.append(row)
    return output


def load_summary_tmas(root):
    path = root / "matrix-summary.csv"
    if not path.is_file():
        return [], path
    return [row for row in read_csv(path) if row.get("policy") == "tmas"], path


def compare_summary_only(reference, candidate, args):
    ref_index = {(row["mode"], row["working_set_bytes"]): row for row in reference}
    cand_index = {(row["mode"], row["working_set_bytes"]): row for row in candidate}
    keys = sorted(set(ref_index) & set(cand_index))
    fields = ["accuracy", "balanced_accuracy", "precision", "recall", "f1",
              "median_regret_pct", "mean_regret_pct"]
    output = []
    for mode, size in keys:
        ref, cand = ref_index[(mode, size)], cand_index[(mode, size)]
        row = {"scope": "summary-only", "mode": mode,
               "working_set_bytes": size,
               "reference_trials": ref["trials"], "candidate_trials": cand["trials"]}
        for field in fields:
            row[f"{args.reference_label}_{field}"] = ref[field]
            row[f"{args.candidate_label}_{field}"] = cand[field]
            scale = 100 if field in {"accuracy", "balanced_accuracy", "precision", "recall", "f1"} else 1
            row[f"delta_{field}{'_pp' if scale == 100 else ''}"] = scale * (
                float(cand[field]) - float(ref[field])
            )
        for field in ("harmful_move", "missed_beneficial_move"):
            row[f"{args.reference_label}_{field}"] = ref[field]
            row[f"{args.candidate_label}_{field}"] = cand[field]
            row[f"delta_{field}"] = int(cand[field]) - int(ref[field])
        output.append(row)
    return output


def write_rows(path, rows):
    if not rows:
        return
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def write_selected_matrix(reference_root, candidate_rows, output_dir):
    reference_summary = reference_root / "matrix-summary.csv"
    if not reference_summary.is_file() or not candidate_rows:
        return None
    baseline = [row for row in read_csv(reference_summary) if row.get("policy") != "tmas"]
    selected = baseline + [{field: row.get(field, "") for field in MATRIX_FIELDS}
                           for row in candidate_rows]
    selected.sort(key=lambda row: (row["policy"], row["mode"], row["working_set_bytes"]))
    destination = output_dir / "matrix-summary-with-candidate-tmas.csv"
    with destination.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=MATRIX_FIELDS)
        writer.writeheader()
        writer.writerows(selected)
    return destination


def main():
    args = parse_args()
    if args.bootstrap_samples < 0:
        raise SystemExit("--bootstrap-samples must be non-negative")
    reference_root = Path(args.reference_root).resolve()
    candidate_root = Path(args.candidate_root).resolve()
    if not reference_root.is_dir() or not candidate_root.is_dir():
        raise SystemExit("both result roots must be existing directories")
    verify_candidate_fixed_cost(candidate_root, args.expect_candidate_fixed_cost_ns)
    output_dir = Path(args.output).resolve() if args.output else (
        candidate_root / f"comparison-vs-{reference_root.name}"
    )
    output_dir.mkdir(parents=True, exist_ok=True)

    reference_trials = load_tmas_trials(reference_root)
    candidate_trials = load_tmas_trials(candidate_root)
    reference_matrix_rows = aggregate_matrix_rows(reference_trials) if reference_trials else []
    candidate_matrix_rows = aggregate_matrix_rows(candidate_trials) if candidate_trials else []

    if reference_trials and candidate_trials:
        ref_index = unique_index(reference_trials, args.reference_label)
        cand_index = unique_index(candidate_trials, args.candidate_label)
        common = sorted(set(ref_index) & set(cand_index))
        if not common:
            raise SystemExit("the two roots have no common TMAS trial keys")
        pairs = [(ref_index[key], cand_index[key]) for key in common]
        unmatched = []
        for key in sorted(set(ref_index) - set(cand_index)):
            unmatched.append({"side": args.reference_label, "working_set_bytes": key[0],
                              "mode": key[1], "src_load": key[2],
                              "dst_load": key[3], "rep": key[4]})
        for key in sorted(set(cand_index) - set(ref_index)):
            unmatched.append({"side": args.candidate_label, "working_set_bytes": key[0],
                              "mode": key[1], "src_load": key[2],
                              "dst_load": key[3], "rep": key[4]})

        trial_rows = []
        for ref, cand in pairs:
            row = {"working_set_bytes": ref["working_set_bytes"], "mode": ref["mode"],
                   "load_pair": f"{ref['src_load']}:{ref['dst_load']}",
                   "src_load": ref["src_load"], "dst_load": ref["dst_load"],
                   "rep": ref["rep"]}
            for prefix, source in ((args.reference_label, ref), (args.candidate_label, cand)):
                for field in ("oracle_action", "policy_action", "correct_action",
                              "harmful_move", "missed_move", "regret_pct",
                              "stay_ops_s", "move_ops_s", "policy_ops_s",
                              "candidates", "blocked", "accepted", "memoized",
                              "actual_trace_migrations"):
                    row[f"{prefix}_{field}"] = source.get(field, "")
            row["oracle_action_agreement"] = int(ref["oracle_action"] == cand["oracle_action"])
            row["policy_action_agreement"] = int(ref["policy_action"] == cand["policy_action"])
            row["regret_delta_pp"] = float(cand["regret_pct"]) - float(ref["regret_pct"])
            trial_rows.append(row)

        summary_rows = comparison_summary(pairs, args)
        write_rows(output_dir / "tmas-trial-comparison.csv", trial_rows)
        write_rows(output_dir / "tmas-comparison-summary.csv", summary_rows)
        write_rows(output_dir / "unmatched-trials.csv", unmatched)
        overall = summary_rows[0]
        print(f"paired_trials={overall['paired_trials']} "
              f"accuracy_delta_pp={overall['delta_accuracy_pp']:.3f} "
              f"mean_regret_delta_pp={overall['paired_mean_regret_delta_pp']:.3f} "
              f"regret_delta_95ci=[{overall['paired_mean_regret_delta_ci_low_pp']:.3f},"
              f"{overall['paired_mean_regret_delta_ci_high_pp']:.3f}] "
              f"mcnemar_p={overall['mcnemar_exact_p']:.6g}")
    else:
        reference_summary, reference_path = load_summary_tmas(reference_root)
        candidate_summary, candidate_path = load_summary_tmas(candidate_root)
        if not reference_summary and reference_matrix_rows:
            reference_summary = reference_matrix_rows
        if not candidate_summary and candidate_matrix_rows:
            candidate_summary = candidate_matrix_rows
        if not reference_summary or not candidate_summary:
            raise SystemExit(
                "could not find comparable TMAS trials or matrix summaries; expected "
                "admission-*/tmas/micro-trials.csv or matrix-summary.csv under each root"
            )
        summary_rows = compare_summary_only(reference_summary, candidate_summary, args)
        write_rows(output_dir / "tmas-summary-comparison.csv", summary_rows)
        print(f"summary-only comparison: {len(summary_rows)} matched aggregate rows; "
              "paired confidence intervals are unavailable")

    selected = write_selected_matrix(reference_root, candidate_matrix_rows or candidate_summary,
                                     output_dir)
    if selected:
        print(f"selected matrix: {selected}")
    print(f"comparison results: {output_dir}")


if __name__ == "__main__":
    main()
