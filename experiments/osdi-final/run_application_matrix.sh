#!/usr/bin/env bash
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
config=; schedulers=eevdf; profiles=off,pin,full; cas=on; trace_reps=1
background=0,28,50,71,100; repetitions=10; seconds=10
clients=1,10,100; pipelines=1,10,100; threads=4; drivers=memtier
output="$here/results/apps-$(date +%Y%m%d-%H%M%S)"; ssh_key=; dry=0
usage() { cat <<EOF
usage: sudo $0 --config FILE [options]
  --schedulers LIST --cas on|off|unchanged --profiles LIST --drivers memtier,ycsb
  --clients LIST --pipelines LIST --threads N
  --background-loads LIST --repetitions N --seconds N (max 10)
  --ssh-key FILE  private identity file for the server-to-client SSH connection
  --output DIR --dry-run
  --diagnostic-trace-repetitions N

With --diagnostic-trace-repetitions 0, the harness validates the requested
TMAS profile and PMU backend but does not require sched_tmas_decision.

Runs Redis and Memcached from the remote client, then GAPBS locally on the
server. Measured phases are capped at ten seconds; service startup and dataset
prefill are outside that measured interval.
EOF
}
while (($#)); do case $1 in
  --config) config=$2; shift 2;; --schedulers) schedulers=$2; shift 2;;
  --cas) cas=$2; shift 2;; --diagnostic-trace-repetitions) trace_reps=$2; shift 2;;
  --profiles) profiles=$2; shift 2;; --drivers) drivers=$2; shift 2;;
  --clients) clients=$2; shift 2;; --pipelines) pipelines=$2; shift 2;;
  --threads) threads=$2; shift 2;; --background-loads) background=$2; shift 2;;
  --repetitions) repetitions=$2; shift 2;; --seconds) seconds=$2; shift 2;;
  --ssh-key) ssh_key=$2; shift 2;;
  --output) output=$2; shift 2;; --dry-run) dry=1; shift;;
  -h|--help) usage; exit 0;; *) echo "unknown argument: $1" >&2; exit 2;; esac; done
[[ -n $config && -r $config ]] || { echo "--config FILE is required" >&2; exit 2; }
[[ $cas == on || $cas == off || $cas == unchanged ]] || { echo "--cas must be on, off, or unchanged" >&2; exit 2; }
[[ $trace_reps =~ ^[0-9]+$ ]] || { echo "--diagnostic-trace-repetitions must be non-negative" >&2; exit 2; }
[[ $seconds =~ ^[1-9]$|^10$ ]] || { echo "--seconds must be between 1 and 10" >&2; exit 2; }
mkdir -p "$output"
common=(--config "$config" --schedulers "$schedulers" --profiles "$profiles"
  --background-loads "$background" --seconds "$seconds" --repetitions "$repetitions"
  --diagnostic-trace-repetitions "$trace_reps")
service_args=("${common[@]}" --cas "$cas" --services "redis,memcached" --drivers "$drivers"
  --clients "$clients" --threads "$threads" --pipelines "$pipelines"
  --output "$output/services")
[[ -z $ssh_key ]] || service_args+=(--ssh-key "$ssh_key")
gapbs_args=("${common[@]}" --cas "$cas" --output "$output/gapbs")
((dry)) && { service_args+=(--dry-run); gapbs_args+=(--dry-run); }
"$here/../tmas-evaluation/run_service_matrix.sh" "${service_args[@]}"
"$here/run_gapbs_matrix.sh" "${gapbs_args[@]}"
((dry)) || python3 "$here/analyze_application_comparison.py" "$output"
echo "application results: $output"
