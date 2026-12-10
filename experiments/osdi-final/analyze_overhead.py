#!/usr/bin/env python3
import csv
import math
import random
import statistics
import sys
from collections import defaultdict
from pathlib import Path

root = Path(sys.argv[1])
rows = list(csv.DictReader((root / "overhead-trials.csv").open()))

# Reconstruct derived fields from the authoritative per-run benchmark CSVs.
# This also repairs campaigns produced by the pre-2026-12-07 harness, which
# extracted positional columns from a schema whose field order had changed.
for row in rows:
    result_path = root / row["result_file"]
    samples = list(csv.DictReader(result_path.open()))
    if not samples:
        raise SystemExit(f"empty benchmark result: {result_path}")
    last = samples[-1]
    missing = {"total_ops", "elapsed_ns", "migrations"} - set(last)
    if missing:
        raise SystemExit(f"{result_path}: missing fields {sorted(missing)}")
    ops = float(last["total_ops"])
    elapsed = float(last["elapsed_ns"])
    row["total_ops"] = f"{ops:.0f}"
    row["elapsed_ns"] = f"{elapsed:.0f}"
    row["ops_per_sec"] = f"{ops * 1e9 / elapsed:.9f}"
    row["cpu_migrations"] = last["migrations"]
    if row.get("energy_uj") and ops > 0:
        row["energy_uj_per_million_ops"] = f"{float(row['energy_uj']) * 1e6 / ops:.9f}"

validated_path = root / "overhead-trials-validated.csv"
with validated_path.open("w", newline="") as handle:
    writer = csv.DictWriter(handle, fieldnames=rows[0].keys())
    writer.writeheader()
    writer.writerows(rows)

groups = defaultdict(list)
for row in rows:
    groups[(row["profile"], row["mode"], row["load_pair"])].append(float(row["ops_per_sec"]))
per_trial = {(row["profile"], row["mode"], row["load_pair"], row["rep"]): float(row["ops_per_sec"])
             for row in rows}

def geometric_mean(values):
    return math.exp(statistics.mean(math.log(value) for value in values))

def percentile(values, probability):
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = position - lower
    return ordered[lower] * (1 - fraction) + ordered[upper] * fraction

def bootstrap_geomean_ci(values, seed, samples=10000):
    if len(values) < 2:
        value = geometric_mean(values)
        return value, value
    rng = random.Random(seed)
    logs = [math.log(value) for value in values]
    estimates = []
    for _ in range(samples):
        estimates.append(math.exp(sum(rng.choice(logs) for _ in logs) / len(logs)))
    return percentile(estimates, 0.025), percentile(estimates, 0.975)

output = []
for (profile, mode, load), values in sorted(groups.items()):
    mean = statistics.mean(values)
    paired = []
    power = []
    power_paired = []
    migrations = []
    for row in rows:
        if row["profile"] == profile and row["mode"] == mode and row["load_pair"] == load:
            off = per_trial.get(("off", mode, load, row["rep"]), 0)
            if off > 0:
                paired.append(float(row["ops_per_sec"]) / off)
            migrations.append(float(row["cpu_migrations"]))
            if row.get("energy_uj"):
                watts = float(row["energy_uj"]) / (float(row["elapsed_ns"]) / 1e9) / 1e6
                power.append(watts)
                off_row = next((candidate for candidate in rows
                                if candidate["profile"] == "off"
                                and candidate["mode"] == mode
                                and candidate["load_pair"] == load
                                and candidate["rep"] == row["rep"]), None)
                if off_row and off_row.get("energy_uj"):
                    off_watts = (float(off_row["energy_uj"])
                                 / (float(off_row["elapsed_ns"]) / 1e9) / 1e6)
                    power_paired.append(watts / off_watts)
    ratio = geometric_mean(paired)
    ci_low, ci_high = bootstrap_geomean_ci(
        paired, f"{profile}:{mode}:{load}:throughput")
    power_ratio = geometric_mean(power_paired) if power_paired else float("nan")
    output.append(dict(profile=profile, mode=mode, load_pair=load, trials=len(values),
                       mean_ops_per_sec=f"{mean:.6f}",
                       median_ops_per_sec=f"{statistics.median(values):.6f}",
                       ratio_vs_off=f"{ratio:.6f}",
                       ratio_ci_low=f"{ci_low:.6f}",
                       ratio_ci_high=f"{ci_high:.6f}",
                       overhead_vs_off_pct=f"{(1-ratio)*100:.6f}",
                       mean_cpu_migrations=f"{statistics.mean(migrations):.6f}",
                       mean_package_power_w=(f"{statistics.mean(power):.6f}" if power else ""),
                       package_power_ratio_vs_off=(f"{power_ratio:.6f}" if power_paired else ""),
                       mean_energy_uj_per_million_ops=(
                           f"{statistics.mean(float(row['energy_uj_per_million_ops']) for row in rows if row['profile']==profile and row['mode']==mode and row['load_pair']==load and row.get('energy_uj_per_million_ops')):.6f}"
                           if any(row['profile']==profile and row['mode']==mode and row['load_pair']==load and row.get('energy_uj_per_million_ops') for row in rows) else "")))
with (root / "overhead-summary.csv").open("w", newline="") as handle:
    writer = csv.DictWriter(handle, fieldnames=output[0].keys())
    writer.writeheader()
    writer.writerows(output)

row_index = {(row["profile"], row["mode"], row["load_pair"], row["rep"]): row
             for row in rows}
aggregate = []
for mode in ("compute", "private-read", "all"):
    for profile in ("observe", "full"):
        throughput_ratios = []
        power_ratios = []
        migration_deltas = []
        for key, row in row_index.items():
            if key[0] != profile or (mode != "all" and key[1] != mode):
                continue
            off = row_index[("off", key[1], key[2], key[3])]
            throughput_ratios.append(float(row["ops_per_sec"]) / float(off["ops_per_sec"]))
            migration_deltas.append(float(row["cpu_migrations"]) - float(off["cpu_migrations"]))
            if row.get("energy_uj") and off.get("energy_uj"):
                watts = float(row["energy_uj"]) / (float(row["elapsed_ns"]) / 1e9)
                off_watts = float(off["energy_uj"]) / (float(off["elapsed_ns"]) / 1e9)
                power_ratios.append(watts / off_watts)
        throughput_ratio = geometric_mean(throughput_ratios)
        throughput_low, throughput_high = bootstrap_geomean_ci(
            throughput_ratios, f"aggregate:{mode}:{profile}:throughput")
        power_ratio = geometric_mean(power_ratios)
        power_low, power_high = bootstrap_geomean_ci(
            power_ratios, f"aggregate:{mode}:{profile}:power")
        aggregate.append(dict(
            mode=mode, profile=profile, paired_trials=len(throughput_ratios),
            throughput_ratio_vs_off=f"{throughput_ratio:.6f}",
            throughput_ci_low=f"{throughput_low:.6f}",
            throughput_ci_high=f"{throughput_high:.6f}",
            package_power_ratio_vs_off=f"{power_ratio:.6f}",
            package_power_ci_low=f"{power_low:.6f}",
            package_power_ci_high=f"{power_high:.6f}",
            median_migration_delta=f"{statistics.median(migration_deltas):.6f}"))
aggregate_path = root / "overhead-aggregate.csv"
with aggregate_path.open("w", newline="") as handle:
    writer = csv.DictWriter(handle, fieldnames=aggregate[0].keys())
    writer.writeheader()
    writer.writerows(aggregate)
print(f"wrote {validated_path}")
print(f"wrote {root / 'overhead-summary.csv'}")
print(f"wrote {aggregate_path}")
