#!/usr/bin/env python3
"""Measure benchmark sched_migrate_task -> first switch-in on destination."""
import csv, glob, os, re, statistics, sys

root = sys.argv[1]
src_filter = int(sys.argv[2]) if len(sys.argv) > 2 else None
dst_filter = int(sys.argv[3]) if len(sys.argv) > 3 else None
line_prefix = re.compile(r"^.*\[(?P<cpu>\d+)\].*\s(?P<ts>\d+\.\d+):\s+")
migrate = re.compile(
    r"sched_migrate_task:.*\bcomm=(?P<comm>\S+)\s+pid=(?P<pid>\d+).*"
    r"\borig_cpu=(?P<src>\d+)\s+dest_cpu=(?P<dst>\d+)"
)
# trace-cmd has emitted both the key/value representation and the compact
# ``prev_comm:pid [...] ==> next_comm:pid [...]`` representation.  Linux 7.3.6
# commonly uses the latter.
switch_kv = re.compile(r"sched_switch:.*==>.*\bnext_pid=(?P<pid>\d+)\b")
switch_compact = re.compile(r"sched_switch:.*==>\s+\S+:(?P<pid>\d+)\s+\[")
rows = []
skipped_outside_measurement = 0
for path in sorted(glob.glob(os.path.join(root, "*.trace.txt"))):
    result_path = path[:-len(".trace.txt")] + ".csv"
    observed_in_measurement = None
    if os.path.exists(result_path):
        with open(result_path, newline="") as result_stream:
            observed_in_measurement = any(
                int(row.get("migrations", 0)) > 0
                for row in csv.DictReader(result_stream)
            )
    pending = {}
    with open(path, errors="replace") as stream:
        for line in stream:
            prefix = line_prefix.match(line)
            if not prefix:
                continue
            ts = float(prefix.group("ts")); cpu = int(prefix.group("cpu"))
            event = migrate.search(line)
            if event:
                comm = event.group("comm")
                src, dst = int(event.group("src")), int(event.group("dst"))
                # COMM is truncated to TASK_COMM_LEN in the trace.  Restrict
                # calibration to our workload and, when supplied, its actual
                # scheduler opportunity (src -> dst).  This excludes the
                # initial affinity move to src and unrelated system tasks.
                if not comm.startswith("cache_opportun"):
                    continue
                if src_filter is not None and src != src_filter:
                    continue
                if dst_filter is not None and dst != dst_filter:
                    continue
                pending[int(event.group("pid"))] = (ts, src, dst)
                continue
            event = switch_kv.search(line) or switch_compact.search(line)
            if not event:
                continue
            pid = int(event.group("pid"))
            if pid not in pending:
                continue
            start, src, dst = pending[pid]
            if cpu != dst or ts < start:
                continue
            # A runnable task can also move while the benchmark is shutting
            # down in pthread_join().  The workload's sampled migration count
            # tells us whether src -> dst occurred inside the measurement
            # interval; do not calibrate from post-measurement handoffs.
            if observed_in_measurement is False:
                skipped_outside_measurement += 1
                del pending[pid]
                continue
            rows.append({"trace": os.path.basename(path), "pid": pid,
                         "src": src, "dst": dst,
                         "migration_to_run_ns": round((ts - start) * 1e9)})
            del pending[pid]

with open(os.path.join(root, "kernel-migration-latencies.csv"), "w", newline="") as stream:
    fields = ["trace", "pid", "src", "dst", "migration_to_run_ns"]
    writer = csv.DictWriter(stream, fieldnames=fields); writer.writeheader(); writer.writerows(rows)
if rows:
    values = sorted(row["migration_to_run_ns"] for row in rows)
    p95 = values[round((len(values) - 1) * .95)]
    suffix = (f" skipped_post_measurement={skipped_outside_measurement}"
              if skipped_outside_measurement else "")
    print(f"migrations={len(values)} median_ns={statistics.median(values):.0f} "
          f"p95_ns={p95}{suffix}")
else:
    scope = (f" from CPU {src_filter} to CPU {dst_filter}"
             if src_filter is not None and dst_filter is not None else "")
    print(f"no matched benchmark scheduler migrations{scope}", file=sys.stderr)
