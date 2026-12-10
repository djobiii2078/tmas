#!/usr/bin/env bash
set -euo pipefail
if [[ $# -lt 3 ]]; then echo "usage: $0 OUTPUT_PREFIX TASK_COMM -- command..." >&2; exit 2; fi
prefix=$1; comm=$2; shift 2; [[ ${1:-} == -- ]] && shift
mkdir -p "$(dirname "$prefix")"
command -v trace-cmd >/dev/null || { echo "trace-cmd is required" >&2; exit 2; }
sudo trace-cmd record -o "$prefix.dat" -e sched:sched_migrate_task -e sched:sched_switch \
  -e sched:sched_wakeup -e sched:sched_scam_decision -- "$@" \
  >"$prefix.workload.stdout" 2>"$prefix.workload.stderr"
sudo trace-cmd report -i "$prefix.dat" >"$prefix.trace.txt"
python3 "$(dirname "$0")/parse_trace.py" "$prefix.trace.txt" "$prefix.decisions.csv" "$comm"
