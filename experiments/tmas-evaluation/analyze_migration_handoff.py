#!/usr/bin/env python3
import csv, json, os, statistics, sys
from collections import defaultdict

root = sys.argv[1]
rows = [json.loads(line) for line in open(os.path.join(root, "trials.jsonl")) if line.strip()]
groups = defaultdict(list)
for row in rows:
    groups[(row["mode"], row["bytes"], row["keepalive"])].append(row)

def percentile(values, q):
    values = sorted(values)
    position = (len(values) - 1) * q
    lo, hi = int(position), min(int(position) + 1, len(values) - 1)
    return values[lo] + (values[hi] - values[lo]) * (position - lo)

summary = []
for (mode, size, keepalive), samples in sorted(groups.items()):
    result = {"mode": mode, "bytes": size, "keepalive": keepalive,
              "trials": len(samples)}
    for field in ("affinity_call_ns", "request_to_first_dst_ns",
                  "return_to_first_dst_ns", "post_ns"):
        values = [row[field] for row in samples]
        result[f"median_{field}"] = statistics.median(values)
        result[f"p95_{field}"] = percentile(values, .95)
    summary.append(result)
with open(os.path.join(root, "handoff-summary.csv"), "w", newline="") as stream:
    writer = csv.DictWriter(stream, fieldnames=list(summary[0]))
    writer.writeheader(); writer.writerows(summary)
fixed = [row["request_to_first_dst_ns"] for row in rows
         if row["mode"] == "compute" and row["keepalive"] == 0]
if fixed:
    with open(os.path.join(root, "cfixed-handoff-ns.txt"), "w") as stream:
        stream.write(f"{int(statistics.median(fixed))}\n")
print(f"summarized {len(rows)} trials into {len(summary)} cells")
