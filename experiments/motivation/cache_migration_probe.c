#define _GNU_SOURCE
#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

static volatile int start_load, stop_load;
static int src_cpu, dst_cpu, workers;
static uint64_t nsec(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC_RAW, &t); return (uint64_t)t.tv_sec * 1000000000ull + t.tv_nsec; }
static void pin_one(int cpu) { cpu_set_t s; CPU_ZERO(&s); CPU_SET(cpu, &s); if (sched_setaffinity(0, sizeof(s), &s)) { perror("sched_setaffinity"); exit(2); } }
static void pin_pair(void) { cpu_set_t s; CPU_ZERO(&s); CPU_SET(src_cpu, &s); CPU_SET(dst_cpu, &s); if (sched_setaffinity(0, sizeof(s), &s)) { perror("sched_setaffinity"); exit(2); } }
static void *load_fn(void *p) { (void)p; pin_one(src_cpu); while (!__atomic_load_n(&start_load, __ATOMIC_ACQUIRE)) sched_yield(); uint64_t x = 1; while (!__atomic_load_n(&stop_load, __ATOMIC_RELAXED)) x = x * 2862933555777941757ull + 3037000493ull; return (void *)(uintptr_t)x; }
static unsigned long argul(const char *s) { char *e; errno = 0; unsigned long v = strtoul(s, &e, 0); if (errno || !*s || *e) { fprintf(stderr, "invalid number: %s\n", s); exit(2); } return v; }

int main(int argc, char **argv) {
    const char *mode = "hot", *placement = "stay"; size_t bytes = 262144, ops = 1000000; int warm_ms = 2000;
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--src") && ++i < argc) src_cpu = argul(argv[i]);
        else if (!strcmp(argv[i], "--dst") && ++i < argc) dst_cpu = argul(argv[i]);
        else if (!strcmp(argv[i], "--workers") && ++i < argc) workers = argul(argv[i]);
        else if (!strcmp(argv[i], "--bytes") && ++i < argc) bytes = argul(argv[i]);
        else if (!strcmp(argv[i], "--ops") && ++i < argc) ops = argul(argv[i]);
        else if (!strcmp(argv[i], "--warm-ms") && ++i < argc) warm_ms = argul(argv[i]);
        else if (!strcmp(argv[i], "--mode") && ++i < argc) mode = argv[i];
        else if (!strcmp(argv[i], "--placement") && ++i < argc) placement = argv[i];
        else { fprintf(stderr, "bad argument near %s\n", argv[i]); return 2; }
    }
    if (src_cpu == dst_cpu || bytes < 128 || ops < 1 || workers < 0) return 2;
    size_t n = bytes / sizeof(uint32_t); uint32_t *next = NULL;
    if (posix_memalign((void **)&next, 64, n * sizeof(*next))) return 2;
    size_t stride = 8191; while (stride >= n) stride = stride / 2 | 1;
    for (size_t i = 0; i < n; i++) next[i] = (uint32_t)((i + stride) % n);
    pin_one(src_cpu); uint32_t idx = 0; uint64_t until = nsec() + (uint64_t)warm_ms * 1000000ull;
    while (nsec() < until) idx = next[idx];
    pthread_t *th = calloc((size_t)workers, sizeof(*th));
    for (int i = 0; i < workers; i++) pthread_create(&th[i], NULL, load_fn, NULL);
    int cpu_before = sched_getcpu(), migrations = 0, last = cpu_before;
    __atomic_store_n(&start_load, 1, __ATOMIC_RELEASE); uint64_t begin = nsec();
    if (!strcmp(placement, "move")) pin_one(dst_cpu); else if (!strcmp(placement, "linux")) pin_pair(); else if (strcmp(placement, "stay")) return 2;
    uint64_t acc = idx + 1; const size_t batch = 4096;
    for (size_t done = 0; done < ops; ) {
        size_t take = ops - done < batch ? ops - done : batch;
        if (!strcmp(mode, "hot")) for (size_t j = 0; j < take; j++) idx = next[idx];
        else if (!strcmp(mode, "compute")) for (size_t j = 0; j < take; j++) acc = acc * 2862933555777941757ull + 3037000493ull;
        else return 2;
        done += take; int now = sched_getcpu(); if (now != last) { migrations++; last = now; }
    }
    uint64_t elapsed = nsec() - begin; __atomic_store_n(&stop_load, 1, __ATOMIC_RELAXED);
    for (int i = 0; i < workers; i++) pthread_join(th[i], NULL);
    printf("mode,placement,workers,bytes,ops,elapsed_ns,ns_per_op,cpu_before,cpu_after,migrations,checksum\n");
    printf("%s,%s,%d,%zu,%zu,%llu,%.6f,%d,%d,%d,%llu\n", mode, placement, workers, bytes, ops, (unsigned long long)elapsed, (double)elapsed / ops, cpu_before, sched_getcpu(), migrations, (unsigned long long)(acc + idx));
    free(th); free(next); return 0;
}
