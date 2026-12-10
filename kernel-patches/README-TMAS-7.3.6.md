# TMAS patches for Linux 7.3.6

Base revisions:

- Linux stable tag `v7.3.6`, commit
  `1a0388846138eda9f6eb4258ff227a223afc2f52`.
- sched-ext/scx commit
  `0b69842ffefd8d20ad83f41b90f1c885934581ab` (release 1.1.5 merge).

Apply in this order:

```bash
git -C linux checkout v7.3.6
git -C linux apply /path/to/0001-tmas-linux-7.3.6-eevdf-and-sched-ext.patch
git -C linux apply /path/to/0004-tmas-supported-rule-7.3.6.patch
git -C linux apply /path/to/0005-tmas-skylakex-private-read-and-tracing-7.3.6.patch
git -C linux apply /path/to/0009-tmas-broadwell-x-private-read-7.3.6.patch
git -C linux apply /path/to/0010-tmas-wait-reduction-7.3.6.patch
git -C linux apply /path/to/0008-sched-cache-nice-tries-override-7.3.6.patch

git -C scx checkout 0b69842ffefd8d20ad83f41b90f1c885934581ab
git -C scx apply /path/to/0002-tmas-scx-lavd-0b69842.patch
git -C scx apply /path/to/0003-tmas-scx-pandemonium-0b69842.patch
```

The current `0005` already contains the BPF tracepoint argument-limit fix. If
an older copy of `0005` is already applied and fails to compile in
`include/trace/events/sched.h` at `reuse_left`, apply
`0006-tmas-tracepoint-bpf-arg-limit-hotfix-7.3.6.patch` on that tree instead.
Do not apply `0006` after the current `0005`.

Likewise, `0007-tmas-haswell-x-private-read-hotfix-7.3.6.patch` is only for
an already-patched tree whose older `0005` rejects Intel family 6 model 63.
The current `0005` includes that Haswell-X profile, so new trees do not apply
`0007`.

Patch `0008` adds the research-only
`kernel.sched_cache_nice_tries_override` sysctl.  Its default value, `-1`,
preserves every scheduling domain's topology-derived value. Values `0..32`
replace the threshold at all four fair-scheduler consumers. Use `-1` for the
stock baseline; do not describe the override as a standard Linux tuning ABI.

Enable `CONFIG_SCHED_TMAS=y` and, on supported Intel family 6 models 63, 79,
and 85,
`CONFIG_SCHED_TMAS_PMU_SKYLAKEX=y`. The symbol retains its original name for
configuration compatibility. The Linux patch adds the same gate to EEVDF
wakeup placement and load balancing, exports `scx_bpf_tmas_admit()` to
sched_ext, and implements the 5-same-decisions/5-reuses memory policy. Runtime
knobs are under `kernel.sched_tmas_*`.

Patches 0005 and 0009 supply Haswell-X, Broadwell-X, and Skylake-X private-read
profiles. All use
pinned `L1D.REPLACEMENT` and `L2_RQSTS.DEMAND_DATA_RD_HIT` events. The backend
selects a 4,096-line L2 bound on models 63 and 79 and a 16,384-line bound on
model 85, and refuses other models. Intel marks Haswell-X `L2_RQSTS` demand-read events
with errata HSD78/HSM80, so the signal-validation experiment must quantify
next-page-prefetcher bias before reporting model-63 results. Arm and
coherence-cost backends remain separate work. Do not silently run the
cache-enabled profile without a backend:
the harness now requires both a nonzero `sched_tmas_pmu_ready_cpus` value and
the `sched_tmas_decision` tracepoint.

For model 79, use `events-x86-broadwellx.tsv` for the metric tournament. Intel
documents the selected L1 and L2 raw encodings on Broadwell Server, but marks
the `XSNP_HITM` event with erratum BDM100. Treat coherence as a candidate and
retain the workload-held-out signal validation before freezing coefficients.

Validation status:

- the pre-Broadwell patch stack was checked against the exact revisions and
  compiled as described below;
- `0009` is a syntactically valid incremental patch against the current
  post-`0005` source; run the repository `make ... check` target against the
  server's exact source before building;
- `kernel/sched/fair.o`, `kernel/sched/core.o`, and
  `kernel/sched/tmas_pmu_skylakex.o` compile against the official 7.3.6
  release with both TMAS configuration options and `CONFIG_BPF_EVENTS=y`;
- a full sched_ext build still needs a normal sched_ext kernel configuration
  (`BPF_SYSCALL`, `BPF_JIT`, and `DEBUG_INFO_BTF`) and should be completed on
  the build host before booting the kernel;
- the scx adapters are weak-kfunc compatible, so stock kernels still load the
  schedulers and simply bypass TMAS.

Do not report results from this integration until trace data confirms that
`l1_replacements`, `l2_demand_hits`, and `private_cost` change, accepted plus
blocked equals candidates, and the
`off` profile produces the stock scheduler result. Patch `0010` replaces the
integer runnable-count benefit with a weight-aware estimate of reduced queued
service time. It also makes TMAS authoritative over the soft `task_hot()` veto
for same-LLC candidates, after affinity/running-task eligibility checks.
Validate its traced `src_wait_ns` and `dst_wait_ns` values.
