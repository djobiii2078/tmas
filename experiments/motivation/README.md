# Controlled cache-sensitive work-stealing experiment

This harness separates three questions that the service benchmark conflates: did
Linux propose a move, did it execute the move, and would moving have been faster?

1. Choose three physical CPUs. `SRC_CPU` and `DST_CPU` should first share an LLC;
   `PEER_CPU` must be a different physical core. Repeat across LLC and NUMA domains.
2. Run `run_matrix.sh` as root (or grant the minimum BPF tracing permissions).
3. Repeat each point with the measured thread forced to `SRC_CPU` and forced to
   `DST_CPU`. Those paired runs label a phase as stay-beneficial or move-beneficial.
4. Run default Linux, full SCAM, and every ablation with identical CPU topology,
   frequency controls, working set, and random seed.
5. Record `sched_migrate_task`, `sched_switch`, `sched_wakeup`, and the proposed
   `scam_decision` tracepoint. Report candidates separately from actual migrations.
6. Run `./summarize.py RESULTS_DIRECTORY` for a smoke-test summary. The final
   oracle analysis must join `scam_decision` records with paired forced outcomes.

The `shared` mode creates write/write coherence traffic; `private` is the negative
control. Add read/write, false-sharing, and phase-changing variants before the paper
is finalized. Use at least 30 repetitions for noisy tail results and report bootstrap
confidence intervals. The benchmark's observed CPU changes are only a smoke check;
kernel tracepoints are the authoritative migration count.

For the corrected opportunity experiment, `trial-summary.csv` also reports
`steady_p99_window_ns_op`. It is computed by dividing each valid steady-state
sampling-window duration by the operations completed in that window and taking
the per-trial p99. This exposes poor scheduling windows, but it is not
per-request latency and must not be labeled as such in the paper.

`../run_cache_specific_motivation.sh` is the stricter follow-up experiment. It
times a fixed number of operations, sweeps working-set size, pairs forced
stay/move trials within each repetition, and reports the scale-free completion-
time ratio `move / stay`. The paper plot is generated with:

```sh
python3 analyze_cache_specific.py RESULTS/raw RESULTS/cache-specific-samples.csv
MPLCONFIGDIR=/tmp/scam-mpl python3 plot_cache_specific.py \
  RESULTS/cache-specific-samples.csv RESULTS/cache-specific.pdf
```

Do not subtract the compute and pointer-chasing deltas in absolute ns/op. Their
baseline runtimes differ, so that difference is not a cache-specific residual.
The current fixed-work sweep establishes a task- and load-dependent admission
boundary. A cache-causality claim additionally requires a runtime-matched
control, independent variation of fixed work and fixed duration, and the counter
selectivity experiment described in the paper.

`run_oracle_matrix.sh` automates forced-source, forced-destination, and normal
two-CPU placement runs and produces `oracle-throughput.pdf`. Treat source versus
destination as a paired counterfactual only after checking that the CPUs have
equivalent capacity/frequency and that the peer placement is held constant.
