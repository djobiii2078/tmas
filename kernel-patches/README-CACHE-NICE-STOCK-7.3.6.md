# Stock Linux 7.3.6 cache-nice experiment

Use `0001-linux-7.3.6-stock-cache-nice-tries-override.patch` on a pristine
Linux 7.3.6 source tree. It has no TMAS/SCAM dependency. Do not apply the
incremental `0008-sched-cache-nice-tries-override-7.3.6.patch`; that file is
only for a tree carrying the TMAS patch series.

```bash
export LINUX_SRC=/users/Djob/linux-7.3.6-cache-nice
export TMAS_REPO=/users/Djob/pinning-is-it-good_OSDI
export CACHE_NICE_PATCH="$TMAS_REPO/kernel-patches/0001-linux-7.3.6-stock-cache-nice-tries-override.patch"

cd "$LINUX_SRC"
patch --dry-run --batch --forward -p1 < "$CACHE_NICE_PATCH"
patch --batch --forward -p1 < "$CACHE_NICE_PATCH"
make olddefconfig
make -j"$(nproc)" LOCALVERSION=-cache-nice bindeb-pkg
```

After installing the generated image and rebooting, verify:

```bash
uname -r
cat /proc/sys/kernel/sched_cache_nice_tries_override
sudo sysctl -w kernel.sched_cache_nice_tries_override=0
sudo sysctl -w kernel.sched_cache_nice_tries_override=-1
```

`-1` retains every scheduling domain's topology-derived threshold. Values
`0..32` apply a system-wide experimental override. The motivation harness
discovers the sysctl automatically and restores its initial value on exit.
