#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
source "$here/../tmas-evaluation/lib.sh"
config=; scheduler=eevdf; cas=on; src=0; dst=2; peer=4
profiles=off,full; modes=compute,private-read; task_counts=2,4,8
seconds=5; reps=20; hot=262144; out="$here/results/fairness-$(date +%Y%m%d-%H%M%S)"; dry=0
while (($#)); do case $1 in
  --config) config=$2; shift 2;; --scheduler) scheduler=$2; shift 2;; --cas) cas=$2; shift 2;;
  --src) src=$2; shift 2;; --dst) dst=$2; shift 2;; --peer) peer=$2; shift 2;;
  --profiles) profiles=$2; shift 2;; --modes) modes=$2; shift 2;; --task-counts) task_counts=$2; shift 2;;
  --seconds) seconds=$2; shift 2;; --repetitions) reps=$2; shift 2;; --hot-bytes) hot=$2; shift 2;;
  --output) out=$2; shift 2;; --dry-run) dry=1; shift;;
  -h|--help) echo "usage: sudo $0 --config FILE [--src N --dst N --profiles off,full --task-counts 2,4,8 --output DIR]"; exit 0;;
  *) die "unknown argument $1";; esac; done
[[ -r $config ]] || die "--config FILE is required"
source "$config"; validate_cpu_triplet "$src" "$dst" "$peer"; require_same_llc "$src" "$dst"
out=$(absolute_path "$out"); binary="$experiments_dir/motivation/fairness_pair"
IFS=, read -ra profile_list <<<"$profiles"; IFS=, read -ra mode_list <<<"$modes"; IFS=, read -ra count_list <<<"$task_counts"
if ((dry)); then
  activate_scheduler "$scheduler" "$cas" 1
  echo "+ make -C $experiments_dir/motivation fairness_pair"
  echo "+ profiles=$profiles modes=$modes tasks=$task_counts seconds=$seconds reps=$reps"
  exit 0
fi
mkdir -p "$out"; make -C "$experiments_dir/motivation" fairness_pair
activate_scheduler "$scheduler" "$cas" 0
snapshot="$out/sysctl-before.txt"; tmas_snapshot "$snapshot"
trap 'tmas_restore "$snapshot" || true; deactivate_sched_ext 0 || true' EXIT INT TERM
echo 'run_id,profile,rep,mode,tasks,seconds,result_file' >"$out/fairness-manifest.csv"
for profile in "${profile_list[@]}"; do
  assert_tmas_adapter "$profile"; tmas_apply_profile "$profile"
  capture_tmas_metadata "$out/meta-$profile" "$scheduler" "$cas" "$profile"
  for rep in $(seq 1 "$reps"); do for mode in "${mode_list[@]}"; do for tasks in "${count_list[@]}"; do
    tag="$profile-r$rep-$mode-n$tasks"
    "$binary" --src "$src" --dst "$dst" --tasks "$tasks" --seconds "$seconds" --mode "$mode" --hot-bytes "$hot" >"$out/$tag.csv"
    echo "$tag,$profile,$rep,$mode,$tasks,$seconds,$tag.csv" >>"$out/fairness-manifest.csv"
  done; done; done
done
python3 "$here/analyze_fairness.py" "$out"
echo "fairness results: $out"
