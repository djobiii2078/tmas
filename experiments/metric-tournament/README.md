# TMAS migration-metric tournament

This experiment selects an architecture-specific TMAS signal by asking a
causal question: do counters sampled immediately before a migration opportunity
predict the paired forced-move versus forced-stay outcome?

The benchmark opens task-attached perf events as a group, warms on `src`,
samples only the fixed pre-decision window, starts the requested source load,
and then runs fixed work on either `src` or `dst`. The runner alternates the
order of the paired placements and is resumable. The analyzer subtracts the
load-specific compute-control delta for the legacy models. New physical TMAS
models record per-task scheduler run delay and decompose

```
move - stay = migration cost - waiting time saved
```

They use a compute control only for irreducible migration cost, then fit
non-negative, zero-hidden-offset cache terms. The analyzer also retains the
single-event and co-measured combination models and uses leave-one-workload-family-out
validation. It reports decision regret, harmful admissions, missed beneficial
migrations, TP/TN/FP/FN, accuracy, balanced accuracy, precision, recall,
specificity, F1, AUC, and prediction error. It separately evaluates admission
accuracy and accuracy at detecting positive incremental movement cost.

## Prerequisites

- Disable TMAS while collecting validation counters; the current prototype
  otherwise owns PMC0.
- Disable SMT or offline sibling logical CPUs for the primary experiment.
- Reserve `src`, `dst`, and `peer` from unrelated work and move interrupts away.
- Set frequency/thermal controls consistently and record them separately.
- `perf_event_paranoid` must permit task-attached counters. Running with `sudo`
  is the simplest controlled setup.
- Python requires NumPy, SciPy, scikit-learn, and Matplotlib. Older
  scikit-learn releases are supported through a SciPy NNLS compatibility path.

The runner performs a mandatory PMU preflight before collecting trials. It
opens each listed raw event individually and then opens every complete pass as
a simultaneous group. A counter must receive at least 99% running time. The
run stops before the first trial if an encoding is unavailable or the group
would be multiplexed/unschedulable. Results are recorded in
`event-preflight.csv`; a zero event count is allowed because availability is
different from a workload actually exercising that event.

## Smoke test

```bash
cd experiments/metric-tournament
sudo ./run_metric_tournament.sh --src 0 --dst 2 --peer 4 --quick \
  --output results/smoke
```

To check encodings and PMU capacity without starting the tournament:

```bash
sudo ./run_metric_tournament.sh --src 0 --dst 2 --peer 4 \
  --preflight-only --output results/x86-preflight
```

Inspect `lscpu-extended.txt` before trusting the topology.
The x86 event files are model-specific; do not override the automatic choice
with a file for another processor.

On Intel family 6 model 85 (Skylake-SP/Skylake-X), including the Xeon Gold
6142, the runner automatically selects `events-x86-skylakex.tsv`.  On family 6
model 63 (Haswell-X, including the Xeon E5-2683 v3), it selects
`events-x86-haswell.tsv`. The combined `events-x86-broadwellx.tsv` also accepts
model 63 because the selected raw encodings are shared. On family 6 model 79
(Broadwell-EP/Broadwell-X, including the Xeon E5-2640 v4), the runner selects
`events-x86-broadwellx.tsv`. All
three files include private-read, private-write, and
coherence passes, but event names are not proof of semantics: retain the PMU
preflight and verify the raw encodings against the exact processor guide.

Broadwell-X reports `L1D.REPLACEMENT` as raw `0x0151` and
`L2_RQSTS.DEMAND_DATA_RD_HIT` as `0xc124`, matching the kernel sampler. Intel
marks `MEM_LOAD_UOPS_L3_HIT_RETIRED.XSNP_HITM` (`0x04d2`) with erratum BDM100;
the tournament must therefore validate its incremental value rather than
assuming it is reliable.

## Full x86 experiment

For the Xeon Gold 6142, collect several residency times so that the analysis
can determine whether private-cache movement cost grows as the thread warms:

```bash
sudo ./run_metric_tournament.sh --src 2 --dst 4 --peer 6 \
  --event-file events-x86-skylakex.tsv \
  --required-events read_private_l2_hit,write_private_rfo,coherence_hitm \
  --modes 'compute private-read private-write stream read-read read-write write-write false-share' \
  --sizes '16384 65536 262144 1048576 4194304 16777216' \
  --intensities '0 25 50 75 100' --loads '0 1 2 4 6 8' \
  --repetitions 20 --warm-times '10 100 1000 2000' \
  --pre-ms 5 --post-ops 1000000 \
  --output results/skylakex-rw-cost
```

`events-x86-skylakex.tsv` contains three non-multiplexed passes:

- `legacy_candidate`: the original L1 replacement, L2 demand-hit, and HITM
  signals;
- `tmas_rw`: L2 demand-read hits, all RFO ownership requests, and HITM; and
- `tmas_depth`: L2 demand-read misses, RFO misses, and L2 writebacks.

The analyzer never combines events from different passes. This preserves a
common sampling window and lets `tmas_rw` test the proposed read-private,
write-private, and coherence decomposition directly.

For Haswell-X, run the corresponding physical decomposition as follows:

```bash
sudo ./run_metric_tournament.sh --src 0 --dst 2 --peer 4 \
  --event-file events-x86-haswell.tsv \
  --required-events read_private_l2_hit,write_private_rfo,coherence_hitm \
  --modes 'compute private-read private-write stream read-read read-write write-write false-share' \
  --sizes '16384 65536 262144 1048576 4194304 16777216' \
  --intensities '0 25 50 75 100' --loads '0 1 2 4' \
  --repetitions 20 --warm-ms 2000 --pre-ms 5 --post-ops 1000000 \
  --output results/x86-main
```

The `tmas_candidate` pass co-measures `L1_REPLACEMENT`, `L2_DEMAND_HIT`, and
`XSNP_HITM`. Composite scores are valid only because these counters cover the
same pre-decision interval. If that group cannot run on the target PMU, the
preflight aborts rather than silently analyzing an incomplete pass.

The analyzer compares:

- each raw signal independently;
- arithmetic, geometric, and harmonic means of the normalized L1-replacement
  and L2-demand-hit rates;
- a learned non-negative weighted combination of those private-cache signals;
- arithmetic, geometric, harmonic, and learned weighted combinations of all
  three signals; and
- a two-channel model that learns separate weights for the geometric private
  pressure and `XSNP_HITM`;
- non-negative read-private and write-private cost models with 10, 100, and
  1000 ms residency constants;
- a topology-gated model that forces coherence cost to zero within one LLC;
  and
- a model that learns separate same-LLC and cross-LLC coherence coefficients,
  directly testing whether the zero-same-LLC assumption is supported.

Every multi-event score uses `log1p(events per thousand cycles)` and a p95
normalizer learned only from the training folds. This prevents event scale and
held-out data from determining the result. `compute` is the explicit
non-cache-sensitive ALU control: it is excluded from signal fitting and then
evaluated separately for false cache-cost detections.

Every raw trial also records LLC IDs, affinity-call duration, post-window task
runtime, run-queue delay, and scheduling slices from `/proc/self/schedstat`.
`paired-trials.csv` exposes `measured_load_benefit_ns`,
`observed_migration_cost_ns`, `fixed_migration_cost_ns`, and
`observed_cache_cost_ns`. Models whose `decision_basis` is
`measured_schedstat_wait` evaluate the cache-cost signal with realized waiting
time held explicit. The later in-kernel experiment must replace that offline
quantity with the scheduler's pre-decision waiting-time estimate.

## Arm experiment

First verify the encodings in `events-arm-neoverse-v1.tsv` against the exact
core PMU manual, then run the same command with the Arm topology. Include
`cache-maint` in `--modes` to detect contamination of `L1D_CACHE_INVAL` by
explicit cache maintenance.

## Outputs

- `raw/*.json`: immutable trial records and counter running/enabled times.
- `event-preflight.csv`: individual-event and complete-group PMU availability.
- `trials.jsonl`: concatenated raw records.
- `paired-trials.csv`: paired outcomes and normalized PMU features.
- `incomplete-pairs.csv`: missing stay/move partners.
- `excluded-pairs.csv`: multiplexed counters or failed affinity checks.
- `signal-selectivity.csv`: per-family signal distributions.
- `model-folds.csv`: held-out results for every model/family.
- `oof-predictions.csv`: every out-of-family prediction and its regret.
- `model-summary.csv`: model-selection table.
- `physical-model-summary.csv`: physical candidates only, with balanced-accuracy
  and admission-AUC deltas relative to the fixed-migration-cost baseline.
- `classification-report.csv`: tidy admission and incremental-cost confusion
  matrices with TP/TN/FP/FN, accuracy, balanced accuracy, F1, and AUC.
- `control-validation.csv`: false cache-pressure detections on the non-cache
  `compute` workload.
- `model-coefficients.csv`: coefficients for every held-out fold.
- `model-normalizers.csv`: fold-local and deployment p95 signal scales.
- `deployment-models.csv`: each model refit on all microbenchmark rows, to be
  frozen before external Redis/Memcached validation.
- `metric-tournament.{pdf,png}`: regret, normalized decision errors, balanced
  accuracy, AUC, and F1 summary.
- `physical-tmas-models.{pdf,png}`: focused comparison of the run-delay-based
  physical models, including admission AUC and cache-cost AUC.

For admission reports, the positive class is a beneficial migration:
TP=beneficial admitted, TN=harmful blocked, FP=harmful admitted, and
FN=beneficial blocked. For incremental-cost reports, the positive class is a
move whose measured cost exceeds the load-specific non-cache compute baseline.
For physical models it instead means positive cache cost after measured
run-queue delay and the compute-derived fixed migration cost are removed.
Always inspect balanced accuracy and both error rates; ordinary accuracy and F1
can look good when most evaluated migrations are beneficial.

Do not select a signal from the smoke test. Freeze the chosen event set and
coefficients before running Redis and Memcached as external validation.
