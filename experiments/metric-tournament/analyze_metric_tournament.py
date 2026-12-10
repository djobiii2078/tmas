#!/usr/bin/env python3
"""Pair move/stay trials and compare single-event and co-measured PMU models."""
from __future__ import annotations

import csv
import json
import math
import statistics
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
from scipy.optimize import nnls
from sklearn.linear_model import LinearRegression
from sklearn.metrics import roc_auc_score


def family(mode: str) -> str:
    if mode.startswith("private"):
        return "private"
    if mode in {"read-read", "read-write", "write-write", "false-share"}:
        return "sharing"
    return mode


def event_map(row: dict) -> dict[str, dict]:
    return {item["name"]: item for item in row.get("events", [])}


def median(values):
    values = [v for v in values if math.isfinite(v)]
    return statistics.median(values) if values else float("nan")


def balanced_accuracy(y_true, y_pred):
    """Return NaN rather than a misleading score for a one-class fold."""
    classes = set(bool(v) for v in y_true)
    if len(classes) < 2:
        return float("nan")
    positives = [i for i, value in enumerate(y_true) if value]
    negatives = [i for i, value in enumerate(y_true) if not value]
    tpr = sum(bool(y_pred[i]) for i in positives) / len(positives)
    tnr = sum(not bool(y_pred[i]) for i in negatives) / len(negatives)
    return (tpr + tnr) / 2.0


def safe_auc(y_true, scores):
    y_true = np.asarray(y_true, dtype=bool)
    if len(set(bool(value) for value in y_true)) < 2:
        return float("nan")
    return float(roc_auc_score(y_true.astype(int), np.asarray(scores, dtype=float)))


def classification_metrics(y_true, y_pred, prefix=""):
    """Binary metrics; positive means admit/move unless documented otherwise."""
    y_true = np.asarray(y_true, dtype=bool)
    y_pred = np.asarray(y_pred, dtype=bool)
    tp = int(np.sum(y_true & y_pred))
    tn = int(np.sum(~y_true & ~y_pred))
    fp = int(np.sum(~y_true & y_pred))
    fn = int(np.sum(y_true & ~y_pred))
    total = len(y_true)

    def ratio(numerator, denominator):
        return numerator / denominator if denominator else float("nan")

    recall = ratio(tp, tp + fn)
    specificity = ratio(tn, tn + fp)
    precision = ratio(tp, tp + fp)
    f1 = ratio(2 * tp, 2 * tp + fp + fn)
    return {
        f"{prefix}tp": tp, f"{prefix}tn": tn, f"{prefix}fp": fp, f"{prefix}fn": fn,
        f"{prefix}accuracy": ratio(tp + tn, total),
        f"{prefix}balanced_accuracy": (recall + specificity) / 2.0,
        f"{prefix}precision": precision, f"{prefix}recall": recall,
        f"{prefix}specificity": specificity, f"{prefix}f1": f1,
        f"{prefix}false_positive_rate": ratio(fp, fp + tn),
        f"{prefix}false_negative_rate": ratio(fn, fn + tp),
    }


def model_specs(event_names):
    """Return legacy signals plus physically constrained TMAS cost models."""
    event_names = sorted(event_names)
    specs = [{"name": "benefit-only", "events": [], "combine": "baseline"}]
    specs.extend({"name": name, "events": [name], "combine": "single"}
                 for name in event_names)
    private = ["l1_replacement", "l2_demand_hit"]
    has_private = all(name in event_names for name in private)
    has_xsnp = "xsnp_hitm" in event_names
    if has_private:
        for combine in ("arithmetic", "geometric", "harmonic"):
            specs.append({"name": f"private_{combine}", "events": private,
                          "combine": combine})
        specs.append({"name": "private_weighted", "events": private,
                      "combine": "weighted"})
    if has_private and has_xsnp:
        full = private + ["xsnp_hitm"]
        for combine in ("arithmetic", "geometric", "harmonic"):
            specs.append({"name": f"full_{combine}", "events": full,
                          "combine": combine})
        specs.append({"name": "full_weighted", "events": full,
                      "combine": "weighted"})
        specs.append({"name": "private_geometric_plus_xsnp", "events": full,
                      "combine": "private_geo_xsnp"})

    read_events = [name for name in event_names if name.startswith("read_private_")]
    write_events = [name for name in event_names
                    if name.startswith(("write_private_", "dirty_"))]
    coherence_events = [name for name in event_names
                        if name.startswith("coherence_")]
    if read_events or write_events:
        specs.append({"name": "fixed-cost-only", "events": [],
                      "combine": "physical_baseline", "basis": "schedstat"})
        physical = read_events + write_events
        for tau in (10.0, 100.0, 1000.0):
            specs.append({"name": f"tmas_private_t{int(tau)}", "events": physical,
                          "read_events": read_events, "write_events": write_events,
                          "coherence_events": [], "combine": "physical",
                          "basis": "schedstat", "residency_tau_ms": tau,
                          "coherence_topology": "none"})
        if coherence_events:
            all_events = physical + coherence_events
            specs.append({"name": "tmas_rw_coherence_same_llc_zero",
                          "events": all_events, "read_events": read_events,
                          "write_events": write_events,
                          "coherence_events": coherence_events,
                          "combine": "physical", "basis": "schedstat",
                          "residency_tau_ms": 100.0,
                          "coherence_topology": "cross_only"})
            specs.append({"name": "tmas_rw_coherence_topology_learned",
                          "events": all_events, "read_events": read_events,
                          "write_events": write_events,
                          "coherence_events": coherence_events,
                          "combine": "physical", "basis": "schedstat",
                          "residency_tau_ms": 100.0,
                          "coherence_topology": "split"})
    return specs


def model_label(spec):
    if not spec["events"]:
        return "none"
    label = f"{spec['combine']}:" + "+".join(spec["events"])
    if spec["combine"] == "physical":
        label += f";tau_ms={spec['residency_tau_ms']};topology={spec['coherence_topology']}"
    return label


def design_matrix(rows, spec, scales=None):
    """Build fold-local normalized composites without leaking test statistics."""
    if spec["combine"] in {"baseline", "physical_baseline"}:
        return np.empty((len(rows), 0)), {}, []
    raw = np.asarray([
        [math.log1p(max(0.0, row[f"{event}__per_kcycle"])) for event in spec["events"]]
        for row in rows
    ], dtype=float)
    if scales is None:
        if spec["combine"] == "single":
            scale_values = np.ones(raw.shape[1])
        else:
            scale_values = np.percentile(raw, 95, axis=0)
            scale_values = np.where(scale_values > 1e-12, scale_values, 1.0)
        scales = dict(zip(spec["events"], scale_values))
    scale_values = np.asarray([scales[event] for event in spec["events"]], dtype=float)
    normalized = raw / scale_values
    combine = spec["combine"]
    if combine == "physical":
        event_index = {event: index for index, event in enumerate(spec["events"])}
        residency = np.asarray([
            1.0 - math.exp(-max(0.0, float(row["warm_ms"])) /
                           spec["residency_tau_ms"])
            for row in rows
        ])
        same_llc = np.asarray([1.0 if row.get("same_llc", False) else 0.0
                               for row in rows])
        columns, terms = [], []
        for role in ("read_events", "write_events"):
            for event in spec.get(role, []):
                columns.append(normalized[:, event_index[event]] * residency)
                terms.append(f"{event}*residency")
        for event in spec.get("coherence_events", []):
            signal = normalized[:, event_index[event]]
            topology = spec.get("coherence_topology")
            if topology == "cross_only":
                columns.append(signal * (1.0 - same_llc))
                terms.append(f"{event}*cross_llc")
            elif topology == "split":
                columns.extend((signal * same_llc, signal * (1.0 - same_llc)))
                terms.extend((f"{event}*same_llc", f"{event}*cross_llc"))
        return np.column_stack(columns), scales, terms
    if combine in {"single", "weighted"}:
        return normalized, scales, list(spec["events"])
    if combine == "arithmetic":
        return np.mean(normalized, axis=1, keepdims=True), scales, [spec["name"]]
    if combine == "geometric":
        values = np.prod(np.maximum(normalized, 0.0), axis=1) ** (1.0 / normalized.shape[1])
        return values[:, None], scales, [spec["name"]]
    if combine == "harmonic":
        positive = np.all(normalized > 0.0, axis=1)
        values = np.zeros(len(rows))
        values[positive] = normalized.shape[1] / np.sum(1.0 / normalized[positive], axis=1)
        return values[:, None], scales, [spec["name"]]
    if combine == "private_geo_xsnp":
        private = np.sqrt(np.maximum(normalized[:, 0], 0.0) *
                          np.maximum(normalized[:, 1], 0.0))
        return np.column_stack((private, normalized[:, 2])), scales, ["private_geometric", "xsnp_hitm"]
    raise ValueError(f"unknown combination {combine}")


def fit_nonnegative_linear(x_train, y_train):
    """Fit non-negative slopes with a free intercept on old and new sklearn."""
    try:
        model = LinearRegression(positive=True).fit(x_train, y_train)
        return np.asarray(model.coef_, dtype=float), float(model.intercept_)
    except TypeError:
        # ``positive`` was added to scikit-learn after releases still shipped
        # by some long-term-support distributions.  With a free intercept,
        # centering X and y reduces the constrained problem to NNLS.
        x_mean = np.mean(x_train, axis=0)
        y_mean = float(np.mean(y_train))
        coefficients, _ = nnls(x_train - x_mean, y_train - y_mean)
        intercept = y_mean - float(x_mean @ coefficients)
        return coefficients, intercept


def fit_zero_intercept_nonnegative(x_train, y_train):
    """A physical cache cost has non-negative terms and no hidden offset."""
    if not x_train.shape[1]:
        return np.asarray([], dtype=float)
    coefficients, _ = nnls(x_train, y_train)
    return coefficients


def fit_signal_model(train, test, spec):
    if spec["combine"] == "baseline":
        return np.zeros(len(test)), [], 0.0, {}, []
    if spec["combine"] == "physical_baseline":
        predicted = np.asarray([row["fixed_migration_cost_ns"] for row in test], dtype=float)
        return predicted, [], 0.0, {}, []
    x_train, scales, terms = design_matrix(train, spec)
    x_test, _, _ = design_matrix(test, spec, scales)
    if spec.get("basis") == "schedstat":
        y_train = np.asarray([row["observed_cache_cost_ns"] for row in train], dtype=float)
        coefficients = fit_zero_intercept_nonnegative(x_train, y_train)
        cache_cost = np.maximum(0.0, x_test @ coefficients)
        fixed = np.asarray([row["fixed_migration_cost_ns"] for row in test], dtype=float)
        return fixed + cache_cost, list(coefficients), 0.0, scales, terms
    y_train = np.asarray([row["dynamic_extra_ns"] for row in train], dtype=float)
    coefficients, intercept = fit_nonnegative_linear(x_train, y_train)
    predicted = x_test @ coefficients + intercept
    return predicted, list(coefficients), intercept, scales, terms


def write_csv(path: Path, rows: list[dict], fields: list[str] | None = None):
    if not rows:
        path.write_text("")
        return
    fields = fields or list(rows[0])
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def bootstrap_ci(values, statistic, repetitions=2000, seed=20261124):
    values = np.asarray(values, dtype=float)
    if not len(values):
        return float("nan"), float("nan")
    rng = np.random.default_rng(seed)
    estimates = np.empty(repetitions)
    for index in range(repetitions):
        estimates[index] = statistic(rng.choice(values, size=len(values), replace=True))
    return tuple(np.percentile(estimates, [2.5, 97.5]))


def main(root_name: str):
    root = Path(root_name)
    raw_rows = [json.loads(line) for line in (root / "trials.jsonl").read_text().splitlines() if line.strip()]
    for row in raw_rows:
        # Filename order guarantees no semantics, so recover the pass by matching event sets.
        row["event_names"] = tuple(sorted(event_map(row)))
    pass_by_events = {}
    with (root / "events.tsv").open() as stream:
        for line in stream:
            if not line.strip() or line.startswith("#"):
                continue
            pass_name, name, _ = line.rstrip().split("\t")[:3]
            pass_by_events.setdefault(pass_name, []).append(name)
    eventset_to_pass = {tuple(sorted(names + ["cycles", "instructions"])): p for p, names in pass_by_events.items()}
    for row in raw_rows:
        row["event_pass"] = eventset_to_pass.get(row["event_names"], "unknown")

    key_fields = ["event_pass", "mode", "bytes", "intensity", "load_workers", "seed",
                  "src", "dst", "peer", "warm_ms", "pre_ms", "post_ops", "include_kernel"]
    grouped = defaultdict(dict)
    for row in raw_rows:
        key = tuple(row.get(field) for field in key_fields)
        grouped[key][row["placement"]] = row

    pairs, incomplete, excluded = [], [], []
    for key, placements in grouped.items():
        if set(placements) != {"stay", "move"}:
            incomplete.append({**dict(zip(key_fields, key)), "placements": ",".join(sorted(placements))})
            continue
        stay, move = placements["stay"], placements["move"]
        result = dict(zip(key_fields, key))
        result.update({
            "family": family(stay["mode"]),
            "stay_ns": stay["post_ns"], "move_ns": move["post_ns"],
            "stay_ns_per_op": stay["ns_per_op"], "move_ns_per_op": move["ns_per_op"],
            "move_minus_stay_ns": move["post_ns"] - stay["post_ns"],
            "move_over_stay": move["post_ns"] / stay["post_ns"],
            "oracle_move": int(move["post_ns"] < stay["post_ns"]),
            "same_llc": bool(stay.get("same_llc", False)),
            "src_llc_id": stay.get("src_llc_id", -1),
            "dst_llc_id": stay.get("dst_llc_id", -1),
            "peer_llc_id": stay.get("peer_llc_id", -1),
            "stay_placement_call_ns": stay.get("placement_call_ns", float("nan")),
            "move_placement_call_ns": move.get("placement_call_ns", float("nan")),
            "stay_post_run_ns": stay.get("post_run_ns", float("nan")),
            "move_post_run_ns": move.get("post_run_ns", float("nan")),
            "stay_post_wait_ns": stay.get("post_wait_ns", float("nan")),
            "move_post_wait_ns": move.get("post_wait_ns", float("nan")),
            "stay_post_slices": stay.get("post_slices", float("nan")),
            "move_post_slices": move.get("post_slices", float("nan")),
            "schedstat_valid": bool(stay.get("schedstat_valid", False) and
                                    move.get("schedstat_valid", False)),
        })
        if result["schedstat_valid"]:
            result["queueing_delta_ns"] = (result["move_post_wait_ns"] -
                                             result["stay_post_wait_ns"])
            result["measured_load_benefit_ns"] = -result["queueing_delta_ns"]
            result["observed_migration_cost_ns"] = (result["move_minus_stay_ns"] -
                                                      result["queueing_delta_ns"])
        stay_events, move_events = event_map(stay), event_map(move)
        common = sorted(set(stay_events) & set(move_events))
        for name in common:
            a, b = stay_events[name], move_events[name]
            ratios = [x["time_running"] / x["time_enabled"] if x["time_enabled"] else 0.0 for x in (a, b)]
            result[f"{name}__running_ratio"] = min(ratios)
            result[f"{name}__count"] = (a["count"] + b["count"]) / 2.0
        bad_ratios = [name for name in common if result[f"{name}__running_ratio"] < 0.99]
        if bad_ratios:
            excluded.append({**dict(zip(key_fields, key)), "reason": "multiplexed_or_not_running",
                             "details": "+".join(bad_ratios)})
            continue
        if stay["actual_post_cpu"] != stay["src"] or move["actual_post_cpu"] != move["dst"]:
            excluded.append({**dict(zip(key_fields, key)), "reason": "affinity_mismatch",
                             "details": f"stay={stay['actual_post_cpu']},move={move['actual_post_cpu']}"})
            continue
        cycles = result.get("cycles__count", float("nan"))
        instructions = result.get("instructions__count", float("nan"))
        pre_ns = (stay["pre_ns"] + move["pre_ns"]) / 2.0
        for name in common:
            count = result[f"{name}__count"]
            result[f"{name}__per_kcycle"] = 1000.0 * count / cycles if cycles > 0 else float("nan")
            result[f"{name}__per_kinst"] = 1000.0 * count / instructions if instructions > 0 else float("nan")
            result[f"{name}__per_us"] = 1000.0 * count / pre_ns if pre_ns > 0 else float("nan")
        pairs.append(result)

    write_csv(root / "incomplete-pairs.csv", incomplete)
    write_csv(root / "excluded-pairs.csv", excluded)
    if not pairs:
        raise SystemExit("no complete stay/move pairs found")

    # The legacy baseline estimates fixed overhead minus queueing benefit with
    # a compute control.  The schedstat decomposition below instead removes
    # measured run-queue delay and uses compute only for irreducible movement cost.
    compute_delta = {}
    fixed_migration_cost = {}
    for event_pass in sorted({r["event_pass"] for r in pairs}):
        for load in sorted({r["load_workers"] for r in pairs}):
            for warm_ms in sorted({r["warm_ms"] for r in pairs}):
                controls = [r for r in pairs
                            if r["event_pass"] == event_pass and
                            r["load_workers"] == load and r["warm_ms"] == warm_ms and
                            r["mode"] == "compute"]
                values = [r["move_minus_stay_ns"] for r in controls]
                compute_delta[(event_pass, load, warm_ms)] = median(values)
                physical = [max(0.0, r["observed_migration_cost_ns"])
                            for r in controls if r.get("schedstat_valid")]
                fixed_migration_cost[(event_pass, load, warm_ms)] = median(physical)
    for row in pairs:
        key = (row["event_pass"], row["load_workers"], row["warm_ms"])
        baseline = compute_delta[key]
        row["compute_baseline_delta_ns"] = baseline
        row["dynamic_extra_ns"] = row["move_minus_stay_ns"] - baseline
        if row.get("schedstat_valid"):
            fixed = fixed_migration_cost[key]
            row["fixed_migration_cost_ns"] = fixed
            row["observed_cache_cost_ns"] = max(
                0.0, row["observed_migration_cost_ns"] - fixed)

    all_fields = sorted({key for row in pairs for key in row})
    write_csv(root / "paired-trials.csv", pairs, all_fields)

    fold_rows, prediction_rows, coefficient_rows = [], [], []
    deployment_rows, normalizer_rows, control_rows = [], [], []
    for event_pass in sorted({r["event_pass"] for r in pairs}):
        pass_rows = [r for r in pairs if r["event_pass"] == event_pass and r["mode"] != "compute"]
        event_names = sorted({key[:-len("__per_kcycle")] for r in pass_rows for key in r
                              if key.endswith("__per_kcycle") and not key.startswith(("cycles__", "instructions__"))})
        specs = model_specs(event_names)
        if not all(r.get("schedstat_valid") for r in pass_rows):
            specs = [spec for spec in specs if spec.get("basis") != "schedstat"]
        families = sorted({r["family"] for r in pass_rows})
        for held_out in families:
            train = [r for r in pass_rows if r["family"] != held_out]
            test = [r for r in pass_rows if r["family"] == held_out]
            if not train or not test:
                continue
            for spec in specs:
                model_name = spec["name"]
                features = model_label(spec)
                predicted_extra, coefficients, intercept, scales, terms = fit_signal_model(train, test, spec)
                for term, value in zip(terms, coefficients):
                    coefficient_rows.append({"event_pass": event_pass, "held_out_family": held_out,
                                             "model": model_name, "term": term, "coefficient": value})
                coefficient_rows.append({"event_pass": event_pass, "held_out_family": held_out,
                                         "model": model_name, "term": "intercept",
                                         "coefficient": intercept})
                for event, scale in scales.items():
                    normalizer_rows.append({"scope": "cross-validation",
                                            "event_pass": event_pass,
                                            "held_out_family": held_out, "model": model_name,
                                            "event": event, "p95_log1p_per_kcycle": scale})

                observed_delta = np.asarray([r["move_minus_stay_ns"] for r in test])
                physical = spec.get("basis") == "schedstat"
                if physical:
                    benefit = np.asarray([r["measured_load_benefit_ns"] for r in test])
                    fixed = np.asarray([r["fixed_migration_cost_ns"] for r in test])
                    predicted_delta = predicted_extra - benefit
                    observed_extra = np.asarray([r["observed_cache_cost_ns"] for r in test])
                    predicted_cost_score = np.maximum(0.0, predicted_extra - fixed)
                else:
                    baseline = np.asarray([r["compute_baseline_delta_ns"] for r in test])
                    predicted_delta = baseline + predicted_extra
                    observed_extra = np.asarray([r["dynamic_extra_ns"] for r in test])
                    predicted_cost_score = predicted_extra
                predicted_move = predicted_delta < 0
                oracle_move = observed_delta < 0
                observed_cost = observed_extra > 0
                predicted_cost = predicted_cost_score > 0
                decision = classification_metrics(oracle_move, predicted_move, "decision_")
                cost = classification_metrics(observed_cost, predicted_cost, "cost_")
                regrets = []
                for r, choice, predicted_d, predicted_e, predicted_c, cost_choice in zip(
                        test, predicted_move, predicted_delta, predicted_extra,
                        predicted_cost_score, predicted_cost):
                    chosen = r["move_ns"] if choice else r["stay_ns"]
                    best = min(r["move_ns"], r["stay_ns"])
                    regret = (chosen - best) / best
                    regrets.append(regret)
                    sample_id = "|".join(str(r[field]) for field in
                                         ["event_pass", "mode", "bytes", "intensity",
                                          "load_workers", "warm_ms", "seed",
                                          "src", "dst", "peer"])
                    prediction_rows.append({
                        "sample_id": sample_id, "event_pass": event_pass,
                        "held_out_family": held_out, "model": model_name,
                        "features": features,
                        "decision_basis": "measured_schedstat_wait" if physical else "compute_control",
                        "mode": r["mode"], "family": r["family"], "bytes": r["bytes"],
                        "intensity": r["intensity"], "load_workers": r["load_workers"],
                        "oracle_move": r["oracle_move"], "predicted_move": int(choice),
                        "observed_cost_positive": int((r["observed_cache_cost_ns"] > 0)
                                                      if physical else
                                                      (r["dynamic_extra_ns"] > 0)),
                        "predicted_cost_positive": int(cost_choice),
                        "observed_delta_ns": r["move_minus_stay_ns"],
                        "predicted_delta_ns": predicted_d,
                        "observed_dynamic_extra_ns": r["dynamic_extra_ns"],
                        "predicted_dynamic_extra_ns": predicted_e,
                        "observed_cost_ns": (r["observed_cache_cost_ns"] if physical
                                             else r["dynamic_extra_ns"]),
                        "predicted_cost_ns": predicted_c,
                        "regret_pct": 100 * regret,
                        "harmful_admit": int(choice and not r["oracle_move"]),
                        "missed_beneficial": int((not choice) and r["oracle_move"]),
                    })
                fold_rows.append({
                    "event_pass": event_pass, "held_out_family": held_out, "model": model_name,
                    "features": features,
                    "decision_basis": "measured_schedstat_wait" if physical else "compute_control",
                    "samples": len(test),
                    "median_regret_pct": 100 * median(regrets),
                    "p95_regret_pct": 100 * float(np.percentile(regrets, 95)),
                    "harmful_admits": decision["decision_fp"],
                    "missed_beneficial": decision["decision_fn"],
                    "balanced_accuracy": decision["decision_balanced_accuracy"],
                    "auc": safe_auc(oracle_move, -predicted_delta),
                    "decision_auc": safe_auc(oracle_move, -predicted_delta),
                    "cost_auc": safe_auc(observed_cost, predicted_cost_score),
                    "dynamic_mae_ns": float(np.mean(np.abs(observed_extra - predicted_cost_score))),
                    **decision, **cost,
                })

        controls = [r for r in pairs if r["event_pass"] == event_pass and r["mode"] == "compute"]
        if controls:
            for spec in specs:
                predicted_extra, _, _, _, _ = fit_signal_model(pass_rows, controls, spec)
                observed_delta = np.asarray([r["move_minus_stay_ns"] for r in controls])
                physical = spec.get("basis") == "schedstat"
                if physical:
                    benefit = np.asarray([r["measured_load_benefit_ns"] for r in controls])
                    fixed = np.asarray([r["fixed_migration_cost_ns"] for r in controls])
                    observed_extra = np.asarray([r["observed_cache_cost_ns"] for r in controls])
                    predicted_cost_score = np.maximum(0.0, predicted_extra - fixed)
                    predicted_delta = predicted_extra - benefit
                else:
                    observed_extra = np.asarray([r["dynamic_extra_ns"] for r in controls])
                    baseline = np.asarray([r["compute_baseline_delta_ns"] for r in controls])
                    predicted_cost_score = predicted_extra
                    predicted_delta = baseline + predicted_extra
                decision = classification_metrics(observed_delta < 0, predicted_delta < 0,
                                                  "decision_")
                cost = classification_metrics(observed_extra > 0,
                                              predicted_cost_score > 0, "cost_")
                control_rows.append({
                    "event_pass": event_pass, "model": spec["name"],
                    "features": model_label(spec), "control": "compute",
                    "decision_basis": "measured_schedstat_wait" if physical else "compute_control",
                    "samples": len(controls),
                    "median_predicted_cache_cost_ns": median(predicted_cost_score),
                    "p95_predicted_cache_cost_ns": float(np.percentile(predicted_cost_score, 95)),
                    "false_cache_cost_positive_rate": float(np.mean(predicted_cost_score > 0)),
                    "decision_auc": safe_auc(observed_delta < 0, -predicted_delta),
                    "cost_auc": safe_auc(observed_extra > 0, predicted_cost_score),
                    **decision, **cost,
                })

        # Refit every candidate on cache/sharing workloads. The frozen model
        # and its fold-local scales are for later macrobenchmark validation.
        for spec in specs:
            _, coefficients, intercept, scales, terms = fit_signal_model(pass_rows, pass_rows, spec)
            for term, value in zip(terms, coefficients):
                deployment_rows.append({"event_pass": event_pass, "model": spec["name"],
                                        "features": model_label(spec), "term": term,
                                        "decision_basis": ("measured_schedstat_wait" if
                                                           spec.get("basis") == "schedstat" else
                                                           "compute_control"),
                                        "coefficient": value,
                                        "normalization": "p95(log1p(events_per_kcycle))"})
            deployment_rows.append({"event_pass": event_pass, "model": spec["name"],
                                    "features": model_label(spec), "term": "intercept",
                                    "decision_basis": ("measured_schedstat_wait" if
                                                       spec.get("basis") == "schedstat" else
                                                       "compute_control"),
                                    "coefficient": intercept,
                                    "normalization": "p95(log1p(events_per_kcycle))"})
            for event, scale in scales.items():
                normalizer_rows.append({"scope": "deployment", "event_pass": event_pass,
                                        "held_out_family": "", "model": spec["name"],
                                        "event": event, "p95_log1p_per_kcycle": scale})

    write_csv(root / "model-folds.csv", fold_rows)
    write_csv(root / "oof-predictions.csv", prediction_rows)
    write_csv(root / "model-coefficients.csv", coefficient_rows)
    write_csv(root / "model-normalizers.csv", normalizer_rows)
    write_csv(root / "deployment-models.csv", deployment_rows)
    write_csv(root / "control-validation.csv", control_rows)
    summaries = []
    summary_groups, prediction_groups = defaultdict(list), defaultdict(list)
    for row in fold_rows:
        summary_groups[(row["event_pass"], row["model"], row["features"])].append(row)
    for row in prediction_rows:
        prediction_groups[(row["event_pass"], row["model"], row["features"])].append(row)
    baseline_by_sample = {
        (r["event_pass"], r["sample_id"], r["decision_basis"]): r
        for r in prediction_rows
        if ((r["decision_basis"] == "compute_control" and r["model"] == "benefit-only") or
            (r["decision_basis"] == "measured_schedstat_wait" and
             r["model"] == "fixed-cost-only"))
    }
    for (event_pass, model_name, features), rows in summary_groups.items():
        predictions = prediction_groups[(event_pass, model_name, features)]
        regrets = [float(r["regret_pct"]) for r in predictions]
        median_low, median_high = bootstrap_ci(regrets, np.median)
        decision_basis = predictions[0]["decision_basis"]
        paired_delta = [float(r["regret_pct"]) -
                        float(baseline_by_sample[(event_pass, r["sample_id"],
                                                  decision_basis)]["regret_pct"])
                        for r in predictions]
        delta_low, delta_high = bootstrap_ci(paired_delta, np.mean)
        y_true = np.asarray([int(r["oracle_move"]) for r in predictions], dtype=bool)
        y_pred = np.asarray([int(r["predicted_move"]) for r in predictions], dtype=bool)
        observed_cost = np.asarray([int(r["observed_cost_positive"]) for r in predictions], dtype=bool)
        predicted_cost = np.asarray([int(r["predicted_cost_positive"]) for r in predictions], dtype=bool)
        predicted_delta = np.asarray([float(r["predicted_delta_ns"]) for r in predictions])
        predicted_extra = np.asarray([float(r["predicted_cost_ns"]) for r in predictions])
        observed_extra = np.asarray([float(r["observed_cost_ns"]) for r in predictions])
        decision = classification_metrics(y_true, y_pred, "decision_")
        cost = classification_metrics(observed_cost, predicted_cost, "cost_")
        summaries.append({
            "event_pass": event_pass, "model": model_name, "features": features,
            "decision_basis": decision_basis,
            "folds": len(rows), "samples": len(predictions),
            "median_regret_pct": median(regrets), "median_regret_ci_low": median_low,
            "median_regret_ci_high": median_high, "mean_regret_pct": float(np.mean(regrets)),
            "p95_regret_pct": float(np.percentile(regrets, 95)),
            "mean_regret_delta_vs_benefit_pct": float(np.mean(paired_delta)),
            "delta_ci_low": delta_low, "delta_ci_high": delta_high,
            "harmful_admits": decision["decision_fp"],
            "harmful_admit_rate": decision["decision_false_positive_rate"],
            "missed_beneficial": decision["decision_fn"],
            "beneficial_block_rate": decision["decision_false_negative_rate"],
            "balanced_accuracy": decision["decision_balanced_accuracy"],
            "auc": safe_auc(y_true, -predicted_delta), "f1": decision["decision_f1"],
            "decision_auc": safe_auc(y_true, -predicted_delta),
            "cost_auc": safe_auc(observed_cost, predicted_extra),
            "dynamic_mae_ns": float(np.mean(np.abs(observed_extra - predicted_extra))),
            **decision, **cost,
        })
    baselines = {(row["event_pass"], row["decision_basis"]): row for row in summaries
                 if row["model"] in {"benefit-only", "fixed-cost-only"}}
    for row in summaries:
        baseline = baselines[(row["event_pass"], row["decision_basis"])]
        row["comparison_baseline"] = baseline["model"]
        row["balanced_accuracy_delta_vs_baseline"] = (
            row["decision_balanced_accuracy"] - baseline["decision_balanced_accuracy"])
        row["decision_auc_delta_vs_baseline"] = (
            row["decision_auc"] - baseline["decision_auc"])
    summaries.sort(key=lambda r: (r["p95_regret_pct"], -r["decision_balanced_accuracy"]))
    write_csv(root / "model-summary.csv", summaries)
    write_csv(root / "physical-model-summary.csv",
              [row for row in summaries
               if row["decision_basis"] == "measured_schedstat_wait"])

    classification_rows = []
    for row in summaries:
        common = {key: row[key] for key in
                  ("event_pass", "model", "features", "decision_basis", "samples")}
        for task, prefix, positive, auc_key in (
                ("admission", "decision_", "beneficial_migration", "decision_auc"),
                ("incremental_cost", "cost_", "positive_incremental_cost", "cost_auc")):
            classification_rows.append({
                **common, "task": task, "positive_class": positive,
                "tp": row[f"{prefix}tp"], "tn": row[f"{prefix}tn"],
                "fp": row[f"{prefix}fp"], "fn": row[f"{prefix}fn"],
                "accuracy": row[f"{prefix}accuracy"],
                "balanced_accuracy": row[f"{prefix}balanced_accuracy"],
                "precision": row[f"{prefix}precision"], "recall": row[f"{prefix}recall"],
                "specificity": row[f"{prefix}specificity"], "f1": row[f"{prefix}f1"],
                "false_positive_rate": row[f"{prefix}false_positive_rate"],
                "false_negative_rate": row[f"{prefix}false_negative_rate"],
                "auc": row[auc_key],
            })
    write_csv(root / "classification-report.csv", classification_rows)

    selectivity = []
    for event_pass in sorted({r["event_pass"] for r in pairs}):
        event_names = sorted({key[:-len("__per_kcycle")] for r in pairs if r["event_pass"] == event_pass for key in r
                              if key.endswith("__per_kcycle") and not key.startswith(("cycles__", "instructions__"))})
        for name in event_names:
            for fam in sorted({r["family"] for r in pairs if r["event_pass"] == event_pass}):
                values = [r[f"{name}__per_kcycle"] for r in pairs
                          if r["event_pass"] == event_pass and r["family"] == fam]
                selectivity.append({"event_pass": event_pass, "event": name, "family": fam,
                                    "samples": len(values), "median_per_kcycle": median(values),
                                    "p95_per_kcycle": float(np.percentile(values, 95))})
    write_csv(root / "signal-selectivity.csv", selectivity)
    print(f"paired trials: {len(pairs)}; incomplete pairs: {len(incomplete)}; excluded pairs: {len(excluded)}")
    if summaries:
        best = summaries[0]
        print("best held-out model: " + best["event_pass"] + "/" + best["model"] +
              f"; median regret={best['median_regret_pct']:.3f}%")
        physical = [row for row in summaries
                    if row["decision_basis"] == "measured_schedstat_wait" and
                    row["model"] != "fixed-cost-only"]
        if physical:
            best_physical = max(physical,
                                key=lambda row: (row["decision_balanced_accuracy"],
                                                 row["decision_auc"]))
            print("best physical TMAS accuracy: " + best_physical["event_pass"] + "/" +
                  best_physical["model"] +
                  f"; balanced_accuracy={best_physical['decision_balanced_accuracy']:.3f}, " +
                  f"decision_auc={best_physical['decision_auc']:.3f}, " +
                  f"cost_auc={best_physical['cost_auc']:.3f}, " +
                  "balanced_accuracy_delta_vs_fixed=" +
                  f"{best_physical['balanced_accuracy_delta_vs_baseline']:.3f}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(f"usage: {sys.argv[0]} RESULT_DIRECTORY")
    main(sys.argv[1])
