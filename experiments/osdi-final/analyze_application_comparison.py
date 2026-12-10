#!/usr/bin/env python3
"""Produce within-scheduler baseline-versus-TMAS application comparisons."""
import csv
import math
import random
import statistics
import sys
import zlib
from collections import defaultdict
from pathlib import Path


root = Path(sys.argv[1])
rows = []


def ratio(candidate, baseline):
    return candidate / baseline if candidate not in (None, 0) and baseline not in (None, 0) else math.nan


def geomean(values):
    values = [value for value in values if value > 0 and math.isfinite(value)]
    return math.exp(statistics.fmean(math.log(value) for value in values)) if values else math.nan


def bootstrap_ci(values, seed, samples=2000):
    values = [value for value in values if value > 0 and math.isfinite(value)]
    if len(values) < 2:
        return math.nan, math.nan
    rng = random.Random(seed)
    estimates = []
    for _ in range(samples):
        estimates.append(geomean([values[rng.randrange(len(values))] for _ in values]))
    estimates.sort()
    return estimates[int(0.025 * samples)], estimates[int(0.975 * samples)]


service_file = root / "services" / "service-trials.csv"
if service_file.exists():
    source = list(csv.DictReader(service_file.open(newline="")))
    keys = ["scheduler", "cas", "service", "driver", "clients", "threads", "pipeline",
            "background_load_pct", "background_workers", "background_workload"]
    cells = defaultdict(dict)
    for row in source:
        cells[(tuple(row[k] for k in keys), row["rep"])][row["tmas_profile"]] = row
    paired = defaultdict(list)
    for (key, _rep), profiles in cells.items():
        for candidate in ("pin", "full"):
            if {"off", candidate}.issubset(profiles):
                paired[(key, candidate)].append((profiles["off"], profiles[candidate]))
    for (key, candidate), trials in paired.items():
        tp_ratios, p99_ratios = [], []
        for base, full in trials:
            if base["throughput_ops_s"] and full["throughput_ops_s"]:
                tp_ratios.append(float(full["throughput_ops_s"]) / float(base["throughput_ops_s"]))
            if base["p99_us"] and full["p99_us"]:
                p99_ratios.append(float(full["p99_us"]) / float(base["p99_us"]))
        tp_ratio, p99_ratio = geomean(tp_ratios), geomean(p99_ratios)
        tp_lo, tp_hi = bootstrap_ci(tp_ratios, zlib.crc32(("tp" + repr(key)).encode()))
        p99_lo, p99_hi = bootstrap_ci(p99_ratios, zlib.crc32(("p99" + repr(key)).encode()))
        rows.append({**dict(zip(keys, key)), "application_class": "service", "kernel": "",
                     "baseline_profile": "off", "candidate_profile": candidate,
                     "matched_trials": len(trials),
                     "throughput_ratio_candidate_over_off": tp_ratio,
                     "latency_ratio_candidate_over_off": p99_ratio,
                     "throughput_ratio_full_over_off": tp_ratio if candidate == "full" else math.nan,
                     "throughput_ratio_ci_low": tp_lo, "throughput_ratio_ci_high": tp_hi,
                     "throughput_delta_pct": 100 * (tp_ratio - 1),
                     "latency_ratio_full_over_off": p99_ratio if candidate == "full" else math.nan,
                     "latency_ratio_ci_low": p99_lo, "latency_ratio_ci_high": p99_hi,
                     "latency_delta_pct": 100 * (p99_ratio - 1),
                     "latency_improvement_pct": 100 * (1 - p99_ratio),
                     "runtime_ratio_full_over_off": math.nan,
                     "runtime_ratio_ci_low": math.nan, "runtime_ratio_ci_high": math.nan,
                     "off_candidates": sum(int(x[0]["candidates"]) for x in trials),
                     "candidate_candidates": sum(int(x[1]["candidates"]) for x in trials),
                     "full_candidates": sum(int(x[1]["candidates"]) for x in trials) if candidate == "full" else 0,
                     "off_blocked": sum(int(x[0]["blocked"]) for x in trials),
                     "candidate_blocked": sum(int(x[1]["blocked"]) for x in trials),
                     "full_blocked": sum(int(x[1]["blocked"]) for x in trials) if candidate == "full" else 0})

gapbs_file = root / "gapbs" / "gapbs-trials.csv"
if gapbs_file.exists():
    source = list(csv.DictReader(gapbs_file.open(newline="")))
    keys = ["scheduler", "cas", "kernel", "background_load_pct"]
    cells = defaultdict(dict)
    for row in source:
        cells[(tuple(row[k] for k in keys), row["rep"])][row["tmas_profile"]] = row
    paired = defaultdict(list)
    for (key, _rep), profiles in cells.items():
        for candidate in ("pin", "full"):
            if {"off", candidate}.issubset(profiles):
                paired[(key, candidate)].append((profiles["off"], profiles[candidate]))
    for (key, candidate), trials in paired.items():
        runtime_ratios = [float(full["benchmark_seconds"]) / float(base["benchmark_seconds"])
                          for base, full in trials if base["benchmark_seconds"] and full["benchmark_seconds"]]
        runtime_ratio = geomean(runtime_ratios)
        runtime_lo, runtime_hi = bootstrap_ci(runtime_ratios, zlib.crc32(("runtime" + repr(key)).encode()))
        scheduler, cas, kernel, load = key
        rows.append({"scheduler": scheduler, "cas": cas, "service": "gapbs", "driver": "",
                     "clients": "", "threads": "", "pipeline": "", "background_load_pct": load,
                     "background_workers": "", "background_workload": "", "application_class": "gapbs",
                     "baseline_profile": "off", "candidate_profile": candidate,
                     "matched_trials": len(trials),
                     "kernel": kernel, "throughput_ratio_full_over_off": math.nan,
                     "throughput_ratio_ci_low": math.nan, "throughput_ratio_ci_high": math.nan,
                     "throughput_delta_pct": math.nan, "latency_ratio_full_over_off": math.nan,
                     "latency_ratio_ci_low": math.nan, "latency_ratio_ci_high": math.nan,
                     "latency_delta_pct": math.nan, "latency_improvement_pct": math.nan,
                     "runtime_ratio_candidate_over_off": runtime_ratio,
                     "runtime_ratio_full_over_off": runtime_ratio if candidate == "full" else math.nan,
                     "runtime_ratio_ci_low": runtime_lo, "runtime_ratio_ci_high": runtime_hi,
                     "off_candidates": sum(int(x[0]["candidates"]) for x in trials),
                     "candidate_candidates": sum(int(x[1]["candidates"]) for x in trials),
                     "full_candidates": sum(int(x[1]["candidates"]) for x in trials) if candidate == "full" else 0,
                     "off_blocked": sum(int(x[0]["blocked"]) for x in trials),
                     "candidate_blocked": sum(int(x[1]["blocked"]) for x in trials),
                     "full_blocked": sum(int(x[1]["blocked"]) for x in trials) if candidate == "full" else 0})

fields = ["application_class", "scheduler", "cas", "service", "kernel", "driver", "clients", "threads",
          "pipeline", "background_load_pct", "background_workers", "background_workload",
          "baseline_profile", "candidate_profile", "matched_trials",
          "throughput_ratio_candidate_over_off", "latency_ratio_candidate_over_off",
          "runtime_ratio_candidate_over_off",
          "throughput_ratio_full_over_off", "throughput_delta_pct", "latency_ratio_full_over_off",
          "throughput_ratio_ci_low", "throughput_ratio_ci_high",
          "latency_delta_pct", "latency_improvement_pct", "latency_ratio_ci_low", "latency_ratio_ci_high",
          "runtime_ratio_full_over_off", "runtime_ratio_ci_low", "runtime_ratio_ci_high", "off_candidates",
          "candidate_candidates", "full_candidates", "off_blocked", "candidate_blocked", "full_blocked"]
with (root / "application-comparison.csv").open("w", newline="") as handle:
    writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
    writer.writeheader(); writer.writerows(rows)
print(f"wrote {len(rows)} paired application comparisons")
