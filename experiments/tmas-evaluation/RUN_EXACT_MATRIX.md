# Exact Linux 7.3.6 TMAS command sequence

The commands below assume the artifact is at
`/users/Djob/pinning-is-it-good_OSDI` and the clean Linux stable source is at
`/users/Djob/linux-7.3.6`. Change only these two exported paths if necessary.

## 1. Define paths and verify topology

```bash
export ARTIFACT=/users/Djob/pinning-is-it-good_OSDI
export LINUX_SRC=/users/Djob/linux-7.3.6
export EXP=$ARTIFACT/experiments/tmas-evaluation
export MATRIX=$ARTIFACT/results/supported-rule-matrix

cd "$ARTIFACT"
lscpu -e=CPU,CORE,SOCKET,NODE,CACHE,ONLINE
cat /sys/devices/system/cpu/cpu2/topology/thread_siblings_list
cat /sys/devices/system/cpu/cpu4/topology/thread_siblings_list
cat /sys/devices/system/cpu/cpu6/topology/thread_siblings_list
```

CPUs 2, 4, and 6 must be different physical cores. CPUs 2 and 4 should share
an LLC for the primary same-LLC experiment.

## 2. Calibrate C_fixed on stock Linux 7.3.6

```bash
uname -r
cd "$ARTIFACT/kernel-patches"
make calibrate-cfixed SRC_CPU=2 DST_CPU=4 PEER_CPU=6 \
  CALIBRATION_OUT="$MATRIX/cfixed-light"
cat "$MATRIX/cfixed-light/cfixed-calibration.csv"
cat "$MATRIX/cfixed-light/cfixed-ns.txt"
```

This uses only natural scheduler migrations from the compute control. If fewer
than ten migrations are observed, repeat with `--repetitions 20` by launching
`calibrate_cfixed.sh` directly.

## 3. Patch and build Linux 7.3.6

Run on either a clean `v7.3.6` Git checkout or an untouched official 7.3.6
release tarball. The Makefile detects which layout is present.

```bash
cd "$LINUX_SRC"
make -s kernelversion

if test -d .git; then
  git status --short
  git describe --always --dirty
else
  echo "release tarball source (no Git metadata)"
fi

cd "$ARTIFACT/kernel-patches"
make LINUX_SRC="$LINUX_SRC" check
make LINUX_SRC="$LINUX_SRC" apply
make LINUX_SRC="$LINUX_SRC" config OLD_CONFIG="/boot/config-$(uname -r)"
make LINUX_SRC="$LINUX_SRC" build JOBS="$(nproc)" LOCALVERSION=-tmas
make LINUX_SRC="$LINUX_SRC" bindeb-pkg JOBS="$(nproc)" LOCALVERSION=-tmas
```

On Debian/Ubuntu, inspect and install the generated packages explicitly:

```bash
ls -lh /users/Djob/linux-*.deb
sudo dpkg -i /users/Djob/linux-image-7.3.6-tmas_*.deb \
  /users/Djob/linux-headers-7.3.6-tmas_*.deb
sudo update-grub
```

Select the new kernel using the machine's normal bootloader procedure, reboot,
then verify rather than assuming the correct entry booted:

```bash
uname -r
grep CONFIG_SCHED_TMAS /boot/config-"$(uname -r)"
grep CONFIG_SCHED_TMAS_PMU_SKYLAKEX /boot/config-"$(uname -r)"
test -e /proc/sys/kernel/sched_tmas_fixed_cost_ns
test "$(cat /proc/sys/kernel/sched_tmas_pmu_ready_cpus)" -gt 0
test -d /sys/kernel/tracing/events/sched/sched_tmas_decision
```

## 4. Set the calibrated runtime value

```bash
cd "$ARTIFACT/kernel-patches"
sudo make set-cfixed CFIXED_FILE="$MATRIX/cfixed-light/cfixed-ns.txt"
sysctl kernel.sched_tmas_fixed_cost_ns
```

Change it at any time without rebuilding:

```bash
sudo sysctl -w kernel.sched_tmas_fixed_cost_ns=5000
```

To persist the calibrated value, replace `VALUE` with the contents of
`cfixed-ns.txt`:

```bash
printf 'kernel.sched_tmas_fixed_cost_ns=VALUE\n' | \
  sudo tee /etc/sysctl.d/90-tmas.conf
sudo sysctl --system
```

## 5. Collect the three policy phases

Use exactly the same governor, turbo/C-state settings, CPU isolation, IRQ
affinity, and benchmark command in all boots.

All three phases can now use the same patched 7.3.6 boot. `linux` disables the
gate, `old-scam` selects policy 1, and `tmas` selects policy 0. A separate
unpatched-stock boot remains useful as a sanity check, but is not required for
the primary controlled comparison.

### Linux scheduler with the gate disabled

```bash
cd "$EXP"
for size in 65536 262144 1048576 4194304 16777216; do
  sudo ./run_policy_phase.sh --policy linux --scheduler eevdf \
    --src 2 --dst 4 --peer 6 \
    --load-pairs 0:0,1:0,2:1,4:2,4:3,4:4,6:5,8:7 \
    --modes compute,private-read,private-write,stream,shared,false-share \
    --hot-bytes "$size" --warmup-ms 1000 --measure-ms 2000 \
    --window-us 1000 --repetitions 30 \
    --output "$MATRIX/admission-$size"
done
```

### Legacy SCAM compatibility policy

```bash
test -e /proc/sys/kernel/sched_tmas_policy
sudo sysctl -w kernel.sched_tmas_policy=1
cd "$EXP"
for size in 65536 262144 1048576 4194304 16777216; do
  sudo ./run_policy_phase.sh --policy old-scam --scheduler eevdf \
    --src 2 --dst 4 --peer 6 \
    --load-pairs 0:0,1:0,2:1,4:2,4:3,4:4,6:5,8:7 \
    --modes compute,private-read,private-write,stream,shared,false-share \
    --hot-bytes "$size" --warmup-ms 1000 --measure-ms 2000 \
    --window-us 1000 --repetitions 30 \
    --output "$MATRIX/admission-$size"
done
```

### Supported-rule TMAS policy

```bash
test -e /proc/sys/kernel/sched_tmas_enabled
sudo sysctl -w kernel.sched_tmas_policy=0
sudo sysctl -w kernel.sched_tmas_private_weight_permille=1000
sudo sysctl -w kernel.sched_tmas_coherence_weight_permille=0
sudo sysctl -w kernel.sched_tmas_same_llc_zero=1
sudo sysctl -w kernel.sched_tmas_margin_ns=0
sudo sysctl -w kernel.sched_tmas_benefit_per_task_ns=0
sudo sysctl -w kernel.sched_tmas_fixed_cost_ns="$(cat "$MATRIX/cfixed-light/cfixed-ns.txt")"
```

```bash
cd "$EXP"
for size in 65536 262144 1048576 4194304 16777216; do
  sudo ./run_policy_phase.sh --policy tmas --scheduler eevdf \
    --src 2 --dst 4 --peer 6 \
    --load-pairs 0:0,1:0,2:1,4:2,4:3,4:4,6:5,8:7 \
    --modes compute,private-read,private-write,stream,shared,false-share \
    --hot-bytes "$size" --warmup-ms 1000 --measure-ms 2000 \
    --window-us 1000 --repetitions 30 \
    --output "$MATRIX/admission-$size"
done
```

## 6. Process and inspect the complete matrix

```bash
cd "$EXP"
for root in "$MATRIX"/admission-*; do
  python3 ./compare_policy_phases.py "$root"
done
python3 ./aggregate_policy_matrix.py "$MATRIX"

column -s, -t < "$MATRIX/matrix-summary.csv" | less -S
```

Inspect matched performance against Linux for each admission size:

```bash
column -s, -t < \
  "$MATRIX/admission-262144/policy-performance-comparison.csv" | less -S

column -s, -t < "$MATRIX/matrix-performance-comparison.csv" | less -S
```

The generated `policy-performance-comparison.pdf` has two panels: raw policy
throughput relative to Linux (with forced-oracle drift shown as diamonds), and
the policy's change in oracle-normalized efficiency. A throughput gain that is
matched by the forced-oracle drift is a run/platform effect, not a scheduler
gain.

The primary rows have `mode=all` and `working_set_bytes=all`. Inspect each
workload and size before reporting the aggregate. Preserve every raw trace and
per-trial CSV; do not retain only `matrix-summary.csv`.

## 7. Compare a TMAS rerun from a different result root

The comparison tool keeps Linux and old-SCAM rows from the original matrix and
allows the TMAS phase to come from a separate rerun root. It pairs raw TMAS
trials by working-set size, workload, source/destination load pair, and
repetition. The resulting
summary includes paired regret deltas with bootstrap confidence intervals and
an exact McNemar test for decision accuracy.

```bash
export ORIGINAL_MATRIX="$ARTIFACT/results/supported-rule-matrix"
export TMAS_8000_MATRIX="$ARTIFACT/results/supported-rule-matrix-8000"
export COMPARISON="$ARTIFACT/results/tmas-8000-vs-original"

python3 "$EXP/compare_tmas_folders.py" \
  "$ORIGINAL_MATRIX" "$TMAS_8000_MATRIX" \
  --reference-label tmas_previous \
  --candidate-label tmas_8000ns \
  --expect-candidate-fixed-cost-ns 8000 \
  --output "$COMPARISON"

column -s, -t < "$COMPARISON/tmas-comparison-summary.csv" | less -S
column -s, -t < "$COMPARISON/matrix-summary-with-candidate-tmas.csv" | less -S
```

The second output is the policy matrix to use for Linux versus old SCAM versus
the selected TMAS rerun. If either root contains only `matrix-summary.csv`, the
tool produces a summary-only comparison without paired confidence intervals.
