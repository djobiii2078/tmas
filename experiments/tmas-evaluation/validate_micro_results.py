#!/usr/bin/env python3
"""Reject TMAS matrices whose trace or private-cache sampler was ineffective."""
import csv
import pathlib
import sys


def die(message):
    raise SystemExit(f"TMAS result validation failed: {message}")


if len(sys.argv) != 3:
    raise SystemExit(f"usage: {sys.argv[0]} RESULT_ROOT PROFILES_TSV")

root = pathlib.Path(sys.argv[1])
profile_path = pathlib.Path(sys.argv[2])

profile_cache = {}
for line in profile_path.read_text().splitlines():
    line = line.strip()
    if not line or line.startswith("#"):
        continue
    fields = line.split()
    if len(fields) < 7:
        die(f"malformed profile row: {line}")
    profile_cache[fields[0]] = int(fields[6])

with (root / "micro-summary.csv").open(newline="") as stream:
    summaries = list(csv.DictReader(stream))
with (root / "micro-trials.csv").open(newline="") as stream:
    trials = list(csv.DictReader(stream))

if not summaries or not trials:
    die("analysis produced no trials")

for row in summaries:
    profile = row["tmas_profile"]
    if profile == "off":
        continue
    candidates = int(row["candidates"])
    accepted = int(row["accepted"])
    blocked = int(row["blocked"])
    if not candidates:
        die(f"profile {profile!r} recorded zero sched_tmas_decision candidates")
    if accepted + blocked != candidates:
        die(f"profile {profile!r}: accepted + blocked != candidates")

    has_private_read = any(
        trial["tmas_profile"] == profile and trial["mode"] == "private-read"
        for trial in trials
    )
    if profile_cache.get(profile, 0) and has_private_read:
        l1 = int(row.get("l1_replacements") or 0)
        l2 = int(row.get("l2_demand_hits") or 0)
        nonzero = int(row.get("nonzero_private_samples") or 0)
        if not l1 or not l2 or not nonzero:
            die(
                f"profile {profile!r} exercised private-read but the PMU data "
                f"path stayed zero (l1={l1}, l2={l2}, samples={nonzero})"
            )

print("TMAS trace and private-cache sampler validation passed")
