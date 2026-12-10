#!/usr/bin/env python3
"""Fail-fast PMU availability check for metric-tournament event files."""
from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
from pathlib import Path


MIN_RUNNING_RATIO = 0.99


def read_passes(path: Path) -> dict[str, list[tuple[str, str]]]:
    passes: dict[str, list[tuple[str, str]]] = {}
    seen: set[str] = set()
    with path.open() as stream:
        for number, line in enumerate(stream, 1):
            if not line.strip() or line.startswith("#"):
                continue
            fields = line.rstrip().split("\t")
            if len(fields) < 3:
                raise SystemExit(f"{path}:{number}: expected pass, name, and raw config")
            pass_name, name, config = fields[:3]
            if name in seen:
                raise SystemExit(f"{path}:{number}: duplicate event name {name!r}")
            try:
                int(config, 0)
            except ValueError as error:
                raise SystemExit(f"{path}:{number}: invalid raw config {config!r}") from error
            passes.setdefault(pass_name, []).append((name, config))
            seen.add(name)
    if not passes:
        raise SystemExit(f"{path}: no events found")
    return passes


def run_probe(args, label: str, events: list[tuple[str, str]]) -> list[dict]:
    raw_events = ",".join(f"{name}:{config}" for name, config in events)
    command = [
        str(args.probe), "--src", str(args.src), "--dst", str(args.dst),
        "--peer", str(args.peer), "--placement", "stay", "--mode", "compute",
        "--bytes", "65536", "--warm-ms", "20", "--pre-ms", "20",
        "--post-ops", "10000", "--load-workers", "0", "--intensity", "100",
        "--seed", "424242", "--raw-events", raw_events,
    ]
    if args.include_kernel:
        command.append("--include-kernel")
    result = subprocess.run(command, text=True, capture_output=True)
    rows: list[dict] = []
    if result.returncode:
        detail = result.stderr.strip().replace("\n", " ") or f"exit {result.returncode}"
        for name, config in events:
            rows.append({"scope": label, "event": name, "config": config,
                         "count": "", "time_enabled": "", "time_running": "",
                         "running_ratio": 0.0, "status": "FAIL", "detail": detail})
        return rows
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as error:
        detail = f"invalid probe JSON: {error}"
        for name, config in events:
            rows.append({"scope": label, "event": name, "config": config,
                         "count": "", "time_enabled": "", "time_running": "",
                         "running_ratio": 0.0, "status": "FAIL", "detail": detail})
        return rows
    measured = {item["name"]: item for item in payload.get("events", [])}
    for name, config in events:
        item = measured.get(name)
        if not item:
            rows.append({"scope": label, "event": name, "config": config,
                         "count": "", "time_enabled": "", "time_running": "",
                         "running_ratio": 0.0, "status": "FAIL",
                         "detail": "event absent from probe output"})
            continue
        enabled = int(item.get("time_enabled", 0))
        running = int(item.get("time_running", 0))
        ratio = running / enabled if enabled else 0.0
        rows.append({"scope": label, "event": name, "config": config,
                     "count": int(item.get("count", 0)), "time_enabled": enabled,
                     "time_running": running, "running_ratio": ratio,
                     "status": "PASS" if ratio >= MIN_RUNNING_RATIO else "FAIL",
                     "detail": "" if ratio >= MIN_RUNNING_RATIO else
                               f"running ratio {ratio:.6f} < {MIN_RUNNING_RATIO:.2f}"})
    return rows


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--probe", required=True, type=Path)
    parser.add_argument("--event-file", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--src", required=True, type=int)
    parser.add_argument("--dst", required=True, type=int)
    parser.add_argument("--peer", required=True, type=int)
    parser.add_argument("--require-events", default="")
    parser.add_argument("--include-kernel", action="store_true")
    args = parser.parse_args()
    passes = read_passes(args.event_file)
    available = {name for events in passes.values() for name, _ in events}
    required = {name for name in args.require_events.split(",") if name}
    missing = sorted(required - available)
    if missing:
        raise SystemExit("event file is missing required metrics: " + ", ".join(missing))
    rows: list[dict] = []
    for pass_name, events in passes.items():
        for event in events:
            rows.extend(run_probe(args, f"individual:{event[0]}", [event]))
        rows.extend(run_probe(args, f"group:{pass_name}", events))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    fields = ["scope", "event", "config", "count", "time_enabled", "time_running",
              "running_ratio", "status", "detail"]
    with args.output.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    failures = [row for row in rows if row["status"] != "PASS"]
    for row in rows:
        print(f"{row['status']:4s} {row['scope']:28s} {row['event']:24s} "
              f"running={float(row['running_ratio']):.3f}")
    if failures:
        print(f"PMU preflight failed for {len(failures)} event checks; "
              f"see {args.output}", file=sys.stderr)
        return 1
    print(f"PMU preflight passed; report: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
