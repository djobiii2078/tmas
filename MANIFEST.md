# Artifact manifest

## Kernel patches

- TMAS Linux 7.3.6 base integration, supported admission rule, Intel PMU
  backend, Broadwell-X support, waiting-time reduction, and research tunables.
- Standalone stock-Linux migration-recency and cache-nice controls for the
  motivation sweep.
- Patch application, configuration, and kernel build Makefile.
- ARM64 Raspberry Pi 5 prototype generated from `Tchoutcha/scam_arm`, based
  on Raspberry Pi Linux 6.18.58 commit `7bc8e3ebb16d`.

## Experiment campaigns

| Campaign | Runner | Primary analyzer |
|---|---|---|
| Constructed oracle | `osdi-evaluation/run_constructed_oracle.sh` | `analyze_constructed_oracle.py` |
| Linux knob sweep | `osdi-evaluation/run_constructed_knob_sweep.sh` | `analyze_constructed_knob_sweep.py` |
| Handoff calibration | `tmas-evaluation/run_migration_handoff.sh` | `analyze_migration_handoff.py` |
| Metric selection | `osdi-final/run_metric_validation.sh` | `metric-tournament/analyze_metric_tournament.py` |
| Opportunity matrix | `osdi-final/run_opportunity_oracle.sh` | `analyze_opportunity_oracle.py` |
| Private-read ablation | `osdi-final/run_private_read_ablation.sh` | `analyze_ablation.py` |
| Coherence ablation | `osdi-final/run_false_share_ablation.sh` | `analyze_ablation.py` |
| Redis/Memcached | `osdi-final/run_application_matrix.sh` | `analyze_application_comparison.py` |
| Observation overhead | `osdi-final/run_tmas_overhead.sh` | `analyze_overhead.py` |
| Phase changes | `osdi-final/run_phase_changes.sh` | `analyze_phase_changes.py` |
| Fairness | `osdi-final/run_fairness.sh` | `analyze_fairness.py` |

## Excluded material

The package excludes raw results, generated figures and tables, compiled
benchmarks, Python caches, kernel trees, paper sources, and SSH credentials.
