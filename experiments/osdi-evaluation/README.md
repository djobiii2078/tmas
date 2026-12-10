# OSDI 2027 evaluation entry points

This directory is the reproducible, paper-facing layer above the lower-level
TMAS harnesses.  It does not duplicate benchmark implementations.  Every run
stores the resolved kernel knobs, topology, kernel release, command line, and
raw per-trial data below a new output directory.

## 0. Preflight

Start from the site file used by `../tmas-evaluation`:

```bash
cp ../tmas-evaluation/example.env my-lab.env
./run_osdi_micro.sh preflight --config ./my-lab.env --src 2 --dst 4 --peer 6
./run_osdi_services.sh --config ./my-lab.env --dry-run
```

The full motivation sweep requires the research migration-recency control
(`sched_migration_cost_ns`). Linux v7.3.6 keeps the underlying value internal;
the kernel-patches Makefile applies
`0002-linux-7.3.6-stock-migration-cost-sysctl.patch` after the cache-nice
override. A kernel without that control can run only
`--recency-ns default`. Linux does **not** normally export
`cache_nice_tries`: it is a field of each scheduling domain, initialized from
topology rather than a standard sysctl/debugfs knob. A numeric
`--cache-nice-tries` list therefore requires an explicit research-kernel
override (discovered automatically or supplied with `--cache-nice-path`).
This keeps a research ablation from being mislabelled as ordinary Linux
tuning.

## 1. Constructed oracle: does each policy take the known action?

Use two pre-registered bounded-request cases for the headline decision
experiment. A warmed, dependent L1-resident read request has the fixed label
`stay`; a register-resident 2x2 matrix request running against a less-loaded
destination has the fixed label `move`. The requests have a fixed operation
count and report completion time. They are not continuously runnable
throughput loops, for which any finite cache-reconstruction cost is eventually
amortized. The stay case uses low-weight background contention to exercise the
weight-aware waiting-time estimate without manufacturing a multi-millisecond
queueing benefit.

```bash
sudo ./run_constructed_oracle.sh \
  --config ./my-lab.env --scheduler eevdf --cas on \
  --src 2 --dst 4 --peer 6 \
  --stay-load-pair 1:0 --move-load-pair 2:0 \
  --stay-bytes 64 --stay-ops 1024 --move-ops 16777216 \
  --stay-target-nice -5 --stay-load-nice 19 \
  --move-target-nice 0 --move-load-nice 0 \
  --warmup-ms 100 --measure-ms 250 \
  --forced-move-penalty-ns 8000 \
  --decision-setup-ns 1000000 \
  --decision-horizon-ms 10 --repetitions 30 \
  --validation-margin-pct 1 \
  --output results/constructed-oracle
```

At each decision point the target repeatedly yields on the loaded source during
a one-millisecond setup window while a temporary destination worker exits. The
destination's resulting new-idle pull is a real load-balancing opportunity;
the timed bounded request starts only after admission, and no userspace
operation forces the target to move. The dependent-read construction touches
one cache line so its short request exposes cache reconstruction and fixed
migration cost instead of amortizing them. Pinning, native Linux, and full TMAS
are scored against the fixed actions.
Forced-move and pinned/stay measurements are manipulation checks only; they do
not determine or relabel the oracle. The analyzer requires every bounded
request to finish and both forced-placement checks to agree with the
pre-registered labels by the configured margin. Otherwise it exits with status
3 and deliberately does not emit policy accuracy. The primary outputs are
`constructed-oracle-summary.csv`, `constructed-oracle-policy-trials.csv`, and
`constructed-oracle.{pdf,png}`. Candidate, admitted, and blocked counts come
from separate diagnostic replays and therefore do not perturb throughput.
The analyzer also rejects a campaign if any TMAS diagnostic replay contains no
admission candidate for the benchmark PID; a mere placement outcome is not
accepted as evidence that TMAS made a decision.
The summary reports mean and median throughput together with mean, median,
p95, p99, and maximum fixed-work execution time. Execution-time ratios use the
paired forced-placement oracle, making the `all` row meaningful even though
the stay and move requests contain different operation counts. Two additional
paper figures are generated: `introduction-constructed-pin-linux.pdf` shows
runs with harmful migrations and missed beneficial migrations for pinning and
stock Linux; `evaluation-constructed-tmas.pdf` reports run-level action accuracy and
mean/p95 execution time relative to the oracle for Linux and TMAS.

Regenerate analysis and figures from an existing completed campaign with:

```bash
python3 ./analyze_constructed_oracle.py ../../results/constructed-oracle-wait-250ms
python3 ./plot_constructed_paper.py ../../results/constructed-oracle-wait-250ms
```

Forced affinity is completed before timing, so the oracle does not charge a
userspace affinity syscall. Analysis adds `--forced-move-penalty-ns`, which
must be the independently calibrated kernel migration fixed cost used by TMAS.

## 2. Generalization: can Linux's global heuristics emulate admission?

For the primary heuristic sweep, retain the two validated bounded requests:

```bash
sudo ./run_constructed_knob_sweep.sh \
  --config ../osdi-final/my-lab.env --scheduler eevdf --cas on \
  --src 2 --dst 4 --peer 6 \
  --recency-ns default,0,50000,500000,2000000 \
  --cache-nice-tries default,0,1,2,4 \
  --repetitions 10 --measure-ms 250 \
  --output ../../results/constructed-knob-sweep
```

Every cell independently validates the forced stay/move manipulation before
scoring pinning, Linux, and TMAS. Cell order and within-cell policy order are
randomized. Use 10 repetitions only as a systems/debugging pilot, then freeze
the complete grid and rerun that same grid with 30 repetitions; do not select
knob values based on the pilot outcome.
`constructed-knob-regret.pdf` presents median, mean, and p95 oracle regret;
`constructed-knob-ranking.txt` records the effective knob values and accuracy.

The broader workload sweep below remains a generalization experiment rather
than the source of the paper's constructed-oracle accuracy claim.

```bash
sudo ./run_motivation_knobs.sh \
  --config ./my-lab.env --scheduler eevdf --cas on \
  --src 2 --dst 4 --peer 6 \
  --recency-ns default,0,50000,500000,2000000 \
  --modes compute,private-read,private-write,stream,shared,false-share \
  --load-pairs 0:0,1:0,0:1,4:2,2:4,4:4,8:7,7:8 \
  --repetitions 20 --oracle-margin-pct 1 \
  --decision-horizon-ms 1000 --compare-tmas \
  --output results/osdi-motivation
```

The schema-v2 campaign randomizes whole blocks in every repetition: one shared
forced-stay/forced-move reference, every Linux knob pair, and one full-TMAS
block at the native Linux knobs. A frozen median reference across repetitions
labels all policies, so reference noise cannot give each knob pair a different
oracle. A migration is timely only when the benchmark observes it within
`--decision-horizon-ms`; later moves are reported separately rather than being
credited as immediate admission decisions. All throughput runs are trace-free,
and the analyzer rejects incomplete campaigns.

Primary comparison outputs are `policy-trials.csv`, `policy-summary.csv`,
`default-linux-vs-tmas.csv`, `linux-vs-tmas-deltas.csv`, and
`linux-vs-tmas-paired-summary.csv`. The matched summary reports TMAS/Linux
throughput ratios and bootstrap confidence intervals by workload and load
pair. `linux-vs-tmas.{pdf,png}` contrasts native Linux, the best *observed*
Linux knob pair, and TMAS; `linux-vs-tmas-throughput.{pdf,png}` shows matched
TMAS/Linux throughput deltas with 95% bootstrap intervals. The best observed pair is an exploratory upper
bound; use a disjoint tuning split before calling it a tuned baseline.

The native `default/default` Linux block is also the source for the introduction's
pinning comparison. Forced stay represents pinning the measured thread to its
source CPU; the natural Linux placement represents no pinning. The analyzer
writes `introduction-default-trials.csv`,
`introduction-default-summary.csv`, and
`introduction-default-by-load.{pdf,png}`. The paper-facing figure reports every
workload and source:destination load pair in four compact panels: pinned and
unpinned throughput gap to the oracle, followed by pinned and unpinned bad
opportunities. Bad-opportunity cells show harmful migrations / missed
beneficial migrations. A second aggregate diagnostic is written as
`introduction-default-pin-vs-unpinned.{pdf,png}`. The figures report the
geometric-mean throughput gap to the paired forced-placement oracle and counts
harmful migrations and missed beneficial migrations by workload. The oracle
margin excludes stay/move differences smaller than the configured percentage
from error counts, while retaining every trial in the throughput aggregate.
The default load matrix is directionally balanced: every unequal
`source:destination` load pair has its mirror, and equal-load controls are
included. Mirrored pairs keep total background contention fixed while
reversing whether migration moves the measured thread toward a less- or
more-loaded CPU.

The existing logs can also generate a scope-safe introduction diagnostic:

```bash
python3 experiments/osdi-evaluation/plot_introduction_scope.py \
  results/osdi-motivation
```

This writes `introduction-admission-scope.{pdf,png}` and its auditable derived
CSV. Panel (a) compares pinning and natural Linux with the paired best static
placement. Panel (b) separates run-level action errors from trials in which
Linux eventually took the same binary action but retained performance regret.
These categories are deliberately not called candidate-level admission
errors: the present traces record successful migrations but not candidates
rejected inside `can_migrate_task()`.

With a research kernel that exports an override, add:

```bash
  --cache-nice-path /proc/sys/kernel/sched_cache_nice_tries_override \
  --cache-nice-tries default,0,1,2,4,8
```

Patch `0008-sched-cache-nice-tries-override-7.3.6.patch` supplies that
control for the TMAS stack. For a pristine stock kernel, apply
`0001-linux-7.3.6-stock-cache-nice-tries-override.patch` followed by
`0002-linux-7.3.6-stock-migration-cost-sysctl.patch`. The cache-nice control's
`-1` sentinel preserves the per-domain topology values; the
harness records the value read at startup as `default` and restores it on exit.

## 3. Counter selection and coefficient calibration

Use the metric tournament's mandatory PMU preflight and leave-one-workload-
family-out validation.  The Haswell-X server (family 6, model 63) must use the
Haswell event file; Skylake-X encodings are rejected by the runner.

```bash
sudo ../metric-tournament/run_metric_tournament.sh \
  --src 2 --dst 4 --peer 6 \
  --event-file ../metric-tournament/events-x86-haswell.tsv \
  --modes 'compute private-read private-write stream read-read read-write write-write false-share' \
  --sizes '16384 65536 262144 1048576 4194304 16777216' \
  --intensities '0 25 50 75 100' --loads '0 1 2 4 6 8' \
  --repetitions 20 --warm-times '10 100 1000 2000' \
  --output results/osdi-coefficients
```

Freeze the chosen events, normalizers, fixed cost, and coefficients from
`deployment-models.csv` before running the policy and service matrices.  The
external application runs are validation, not another fitting set.

## 4. Policy and ablation matrix

```bash
sudo ./run_osdi_micro.sh matrix --config ./my-lab.env \
  --src 2 --dst 4 --peer 6 --output results/osdi-policy
```

This runs Linux and full TMAS on the same controlled matrix, then the registered
TMAS ablations.  Run CFS and EEVDF in separate boots and output roots.  The
site file's activation command must assert the booted kernel; a command-line
label cannot switch the fair scheduler.

For sched_ext, use the same command with `--schedulers scx_lavd,scx_pandemonium`
only after each scheduler has a real TMAS proposal adapter.  Stock sched_ext is
a valid baseline; stock sched_ext relabelled as “+TMAS” is not.

## 5. Redis, Memcached, and YCSB

```bash
sudo ./run_osdi_services.sh --config ./my-lab.env \
  --schedulers eevdf,scx_lavd,scx_pandemonium \
  --profiles off,full --output results/osdi-services
```

The wrapper fixes the paper matrix to background occupancies
0/28/50/71/100%, memtier client/pipeline values 1/10/100, and both memtier and
YCSB.  It delegates dataset prefill, remote client execution, tracing, and
analysis to `run_service_matrix.sh`.

## 6. Arm

Arm results must use a core-specific, verified event file and the same oracle
labels.  Run the metric tournament with `compute` and `cache-maint` controls,
then run the policy matrix with the Arm TMAS kernel.  `L1D_CACHE_INVAL` is
reported as an empirical proxy; its event name does not establish equivalence
to an x86 event.

```bash
sudo ./run_osdi_arm.sh signal --event-file ../metric-tournament/events-arm-cortex-a76.tsv \
  --src 0 --dst 1 --peer 2 --output results/osdi-arm
sudo ./run_osdi_arm.sh policy --config ./my-arm.env \
  --event-file ../metric-tournament/events-arm-cortex-a76.tsv \
  --src 0 --dst 1 --peer 2 --output results/osdi-arm
```

All paper numbers should be generated from the aggregate CSV files.  Keep the
raw trace and trial directories because aggregate tables alone cannot support
paired confidence intervals or exclusions.
