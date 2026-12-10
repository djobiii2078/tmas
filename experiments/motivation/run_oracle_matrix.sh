#!/usr/bin/env bash
set -euo pipefail
src=${SRC_CPU:-0}; dst=${DST_CPU:-1}; peer=${PEER_CPU:-2}; secs=${SECONDS_PER_RUN:-10}; reps=${REPETITIONS:-20}
out=${OUT_DIR:-results/oracle-$(date +%Y%m%d-%H%M%S)}; mkdir -p "$out"; make
printf 'rep,mode,load,placement,iterations,migrations,elapsed_ns\n' >"$out/oracle-raw.csv"
for rep in $(seq 1 "$reps"); do
  for mode in shared private; do
    for load in 0 1 2 4; do
      for placement in src dst pair; do
        f="$out/r${rep}-${mode}-l${load}-${placement}.csv"
        ./cache_worksteal --src "$src" --dst "$dst" --peer "$peer" --load "$load" \
          --seconds "$secs" --mode "$mode" --placement "$placement" >"$f"
        awk -F, -v r="$rep" -v m="$mode" -v l="$load" -v p="$placement" 'NR>1{last=$0} END{split(last,a,","); print r "," m "," l "," p "," a[4] "," a[3] "," a[1]}' "$f" >>"$out/oracle-raw.csv"
      done
    done
  done
done
python3 plot_oracle.py "$out"
echo "results: $out"
