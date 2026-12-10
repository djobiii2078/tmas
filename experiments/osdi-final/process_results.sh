#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
oracle=; applications=; ablation=; metrics=; overhead=; phases=; fairness=; margin=1
while (($#)); do case $1 in
  --oracle) oracle=$2; shift 2;; --applications) applications=$2; shift 2;;
  --ablation) ablation=$2; shift 2;; --metrics) metrics=$2; shift 2;;
  --overhead) overhead=$2; shift 2;; --phases) phases=$2; shift 2;; --fairness) fairness=$2; shift 2;;
  --oracle-margin-pct) margin=$2; shift 2;; -h|--help)
    echo "usage: $0 [--oracle DIR] [--applications DIR] [--ablation DIR] [--metrics DIR] [--overhead DIR] [--phases DIR] [--fairness DIR]"; exit 0;;
  *) echo "unknown argument: $1" >&2; exit 2;; esac; done
if [[ -n $oracle ]]; then
  python3 "$here/../tmas-evaluation/analyze_micro.py" "$oracle"
  python3 "$here/analyze_opportunity_oracle.py" "$oracle" --margin-pct "$margin"
  if python3 -c 'import matplotlib' 2>/dev/null; then
    python3 "$here/plot_opportunity_oracle.py" "$oracle" || true
  fi
fi
if [[ -n $ablation ]]; then
  python3 "$here/../tmas-evaluation/analyze_micro.py" "$ablation"
  python3 "$here/analyze_ablation.py" "$ablation"
  if python3 -c 'import matplotlib' 2>/dev/null; then
    python3 "$here/plot_ablation.py" "$ablation" || true
  fi
fi
if [[ -n $applications ]]; then
  [[ ! -f $applications/services/manifest.csv ]] || python3 "$here/../tmas-evaluation/analyze_services.py" "$applications/services"
  [[ ! -f $applications/gapbs/gapbs-manifest.csv ]] || python3 "$here/analyze_gapbs.py" "$applications/gapbs"
  python3 "$here/analyze_application_comparison.py" "$applications"
fi
if [[ -n $metrics ]]; then
  python3 "$here/../metric-tournament/analyze_metric_tournament.py" "$metrics"
  if python3 -c 'import matplotlib' 2>/dev/null; then
    python3 "$here/../metric-tournament/plot_metric_tournament.py" "$metrics" || true
  fi
fi
[[ -z $overhead ]] || python3 "$here/analyze_overhead.py" "$overhead"
[[ -z $phases ]] || python3 "$here/analyze_phase_changes.py" "$phases"
[[ -z $fairness ]] || python3 "$here/analyze_fairness.py" "$fairness"
