# ARM64 Raspberry Pi patch

This directory packages the kernel-only delta from
[`Tchoutcha/scam_arm`](https://github.com/Tchoutcha/scam_arm), commit
`7f7dcedc41e66bec2b22af3ea277a6ec9c3b52e7`. The repository documents its
pristine base as Raspberry Pi `rpi-6.18.y` commit
`7bc8e3ebb16d7287ad155d8d33c01c04dda1ee3d`, which reports Linux 6.18.58.

The generated format-patch contains exactly the 14 modified kernel files and
750 inserted lines. Benchmark notes and previously generated CSV data from the
source repository are deliberately excluded.

The source calls the mechanism SCAM and retains its original sysctl ABI. In the
paper artifact it is the ARM prototype of TMAS; the legacy names are preserved
so that the patch remains auditable against the published repository.

## Obtain and patch the kernel

```bash
git clone --branch rpi-6.18.y https://github.com/raspberrypi/linux.git linux-rpi
git -C linux-rpi checkout 7bc8e3ebb16d7287ad155d8d33c01c04dda1ee3d

make LINUX_SRC="$PWD/linux-rpi" check
make LINUX_SRC="$PWD/linux-rpi" apply
make LINUX_SRC="$PWD/linux-rpi" config
make LINUX_SRC="$PWD/linux-rpi" -j"$(nproc)" build
```

The default configuration target is `bcm2712_defconfig`, appropriate for a
Raspberry Pi 5. Override `ARCH`, `CROSS_COMPILE`, or `JOBS` on the `make`
command line when necessary.

## Mechanism and event

The patch creates a pinned per-CPU `PERF_TYPE_RAW` event for architectural
`L1D_CACHE_INVAL` (`0x48`), attributes context-switch deltas to tasks, and
consults the resulting cache cost at wake-placement and load-balancing
migration opportunities. It also exposes refusal-memory and observation
controls. The prototype assumes a 2.4 GHz Cortex-A76-class setup when converting
cycles to time; calibrate and document this assumption for another platform.

## Boot-time verification

```bash
grep CONFIG_SCHED_PMC_LLC "/boot/config-$(uname -r)"
sudo dmesg | grep 'sched_pmc_llc:'
test -r /proc/sys/kernel/sched_llc_vs_sched
test -r /proc/sys/kernel/sched_llc_vs_sched_enable
```

Enable the original admission policy with:

```bash
sudo sysctl -w kernel.sched_llc_vs_sched=1
sudo sysctl -w kernel.sched_llc_vs_sched_enable=1
```

Modes `1` and `3`, refusal-memory controls, and the remaining tunables are
described by the source implementation in `kernel/sched/fair.c`. Record every
effective sysctl value with an experimental result.

## Validation performed while packaging

The patch was applied to the exact base above. With
`CONFIG_SCHED_PMC_LLC=y`, the modified ARM64 objects
`arch/arm64/kernel/pmc_llc.o`, `kernel/sched/core.o`, `kernel/sched/fair.o`,
`kernel/fork.o`, and `fs/proc/base.o` compile successfully using
`aarch64-linux-gnu-gcc` and `bcm2712_defconfig`.
