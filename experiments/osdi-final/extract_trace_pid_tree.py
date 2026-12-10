#!/usr/bin/env python3
"""Print the traced root PID and every recursively forked child as CSV."""
import re
import sys

trace, root = sys.argv[1], int(sys.argv[2])
fork = re.compile(r"sched_process_fork:.*\bpid=(\d+).*\bchild_pid=(\d+)")
edges = []
for line in open(trace, errors="replace"):
    match = fork.search(line)
    if match:
        edges.append((int(match.group(1)), int(match.group(2))))
pids = {root}
changed = True
while changed:
    changed = False
    for parent, child in edges:
        if parent in pids and child not in pids:
            pids.add(child); changed = True
print(",".join(str(pid) for pid in sorted(pids)))
