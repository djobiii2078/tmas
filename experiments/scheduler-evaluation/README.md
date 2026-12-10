# Scheduler decision and memory ablations

`run_ablation.sh OUTPUT TASK_COMM -- COMMAND...` runs Linux, observe-only SCAM,
SCAM without memory, block-only memory, mechanism removals, hook removals, and
1/1, 3/3, 5/5, and 10/10 two-sided memory configurations. It
captures candidate decisions and actual migrations separately and produces raw
CSV plus PDF/PNG plots.

For the paper, extend each run's command to emit application latency/throughput
CSV, then join it by configuration and repetition with `decision-summary.csv`.
The candidate trace reports `cache_cost=0` for memoized decisions because the
saved model computation is intentionally skipped. Never interpret that zero as
zero cache pressure.

The kernel exposes the disabled-by-default `sched:sched_scam_decision`
tracepoint. The runner enables it only during measurement; the scheduler no
longer emits unconditional `trace_printk` records on context switches.
