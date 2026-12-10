#define _GNU_SOURCE
#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <time.h>
#include <unistd.h>

enum workload_mode {
    MODE_PRIVATE_READ, MODE_PRIVATE_WRITE, MODE_STREAM, MODE_COMPUTE,
    MODE_SHARED, MODE_FALSE_SHARE, MODE_L1_DEPENDENT, MODE_MATRIX_2X2
};
enum placement_mode { PLACE_STAY, PLACE_MOVE, PLACE_LINUX };

struct config {
    int src, dst, peer, src_load_threads, dst_load_threads;
    int warmup_ms, measure_ms, window_us;
    int balance_trigger;
    int target_nice, load_nice;
    uint64_t target_ops, balance_delay_ns, decision_setup_ns;
    size_t hot_bytes;
    enum workload_mode mode;
    enum placement_mode placement;
};

static struct config cfg = {
    .src = 0, .dst = 1, .peer = 2,
    .src_load_threads = 1, .dst_load_threads = 0,
    .warmup_ms = 2000, .measure_ms = 2000, .window_us = 1000,
    .balance_trigger = 0,
    .target_nice = 0, .load_nice = 0, .target_ops = 0,
    .balance_delay_ns = 50000,
    .decision_setup_ns = 0,
    .hot_bytes = 256 * 1024, .mode = MODE_PRIVATE_READ,
    .placement = PLACE_LINUX,
};
static _Atomic int phase; /* 0 warm-up, 1 opportunity active, 2 stop */
static _Atomic int target_about_to_yield;
static _Atomic int forced_move_request;
static _Atomic int forced_move_ready;
static _Atomic uint64_t shared_lines[8];
static pthread_t target_thread;

struct load_worker_arg {
    int cpu;
    uintptr_t seed;
};

static uint64_t now_ns(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC_RAW, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ULL + (uint64_t)ts.tv_nsec;
}

static void set_cpu(int cpu)
{
    cpu_set_t mask;
    int ret;
    CPU_ZERO(&mask); CPU_SET(cpu, &mask);
    ret = pthread_setaffinity_np(pthread_self(), sizeof(mask), &mask);
    if (ret) { errno = ret; perror("pthread_setaffinity_np"); exit(2); }
}

static void set_thread_cpu(pthread_t thread, int cpu)
{
    cpu_set_t mask;
    int ret;
    CPU_ZERO(&mask); CPU_SET(cpu, &mask);
    ret = pthread_setaffinity_np(thread, sizeof(mask), &mask);
    if (ret) { errno = ret; perror("pthread_setaffinity_np target"); exit(2); }
}

static void set_pair(int a, int b)
{
    cpu_set_t mask;
    int ret;
    CPU_ZERO(&mask); CPU_SET(a, &mask); CPU_SET(b, &mask);
    ret = pthread_setaffinity_np(pthread_self(), sizeof(mask), &mask);
    if (ret) { errno = ret; perror("pthread_setaffinity_np"); exit(2); }
}

static void *load_worker(void *arg)
{
    const struct load_worker_arg *worker = arg;
    uintptr_t x = worker->seed;
    set_cpu(worker->cpu);
    if (setpriority(PRIO_PROCESS, 0, cfg.load_nice)) {
        perror("setpriority load worker");
        exit(2);
    }
    while (atomic_load_explicit(&phase, memory_order_acquire) == 0)
        __asm__ volatile("pause");
    while (atomic_load_explicit(&phase, memory_order_relaxed) == 1) {
        x = x * 2862933555777941757ULL + 3037000493ULL;
        __asm__ volatile("" : "+r"(x));
    }
    return NULL;
}

static void *opportunity_helper(void *unused)
{
    uint64_t i = 0;
    (void)unused;
    set_cpu(cfg.peer);
    if (setpriority(PRIO_PROCESS, 0, 0)) {
        perror("setpriority opportunity helper");
        exit(2);
    }
    /* A scheduler migration is requested by another CPU. The measured target
     * does not execute the affinity syscall. Forced-placement setup completes
     * before its timed request; analysis adds the independently calibrated
     * kernel C_fixed rather than charging userspace syscall processing. */
    if (cfg.placement == PLACE_MOVE) {
        while (!atomic_load_explicit(&forced_move_request, memory_order_acquire))
            __asm__ volatile("pause");
        set_thread_cpu(target_thread, cfg.dst);
        atomic_store_explicit(&forced_move_ready, 1, memory_order_release);
    }
    while (atomic_load_explicit(&phase, memory_order_acquire) == 0)
        __asm__ volatile("pause");
    while (atomic_load_explicit(&phase, memory_order_relaxed) == 1) {
        if (cfg.mode == MODE_SHARED || cfg.mode == MODE_FALSE_SHARE) {
            size_t index = cfg.mode == MODE_FALSE_SHARE ? 1 : (i++ & 7);
            atomic_fetch_add_explicit(&shared_lines[index], 1,
                                      memory_order_relaxed);
        } else {
            __asm__ volatile("pause");
        }
    }
    return NULL;
}

static void *destination_idle_trigger(void *unused)
{
    uint64_t deadline;
    (void)unused;
    set_cpu(cfg.dst);
    if (setpriority(PRIO_PROCESS, 0, 0)) {
        perror("setpriority idle trigger");
        exit(2);
    }
    /* Keep dst non-idle during warm-up. Once the target announces that it is
     * about to yield on src, allow enough time for it to enter src's runqueue,
     * then exit. The resulting dst new-idle transition creates a real pull
     * opportunity; it does not force the target's affinity or migration. */
    while (!atomic_load_explicit(&target_about_to_yield, memory_order_acquire))
        __asm__ volatile("pause");
    deadline = now_ns() + cfg.balance_delay_ns;
    while (now_ns() < deadline)
        __asm__ volatile("pause");
    return NULL;
}

static uint64_t rng_next(uint64_t *state)
{
    uint64_t x = *state;
    x ^= x << 13; x ^= x >> 7; x ^= x << 17;
    return *state = x;
}

static size_t *make_cycle(size_t bytes)
{
    size_t n = bytes / sizeof(size_t), *order, *next;
    uint64_t rng = 0x6a09e667f3bcc909ULL;
    if (n < 2) return NULL;
    if (posix_memalign((void **)&next, 64, n * sizeof(*next))) return NULL;
    order = malloc(n * sizeof(*order));
    if (!order) { free(next); return NULL; }
    for (size_t i = 0; i < n; i++) order[i] = i;
    for (size_t i = n - 1; i > 0; i--) {
        size_t j = (size_t)(rng_next(&rng) % (i + 1));
        size_t tmp = order[i]; order[i] = order[j]; order[j] = tmp;
    }
    for (size_t i = 0; i < n; i++) next[order[i]] = order[(i + 1) % n];
    free(order);
    return next;
}

static inline void do_batch(size_t *next, size_t *cursor, uint64_t *compute,
                            uint64_t *ops)
{
    if (cfg.mode == MODE_PRIVATE_READ || cfg.mode == MODE_L1_DEPENDENT) {
        for (int i = 0; i < 256; i++) *cursor = next[*cursor];
    } else if (cfg.mode == MODE_MATRIX_2X2) {
        /* A deliberately register-resident 2x2 integer matrix kernel.  Its
         * migration state is negligible compared with the queueing benefit
         * of leaving an overloaded source CPU. */
        uint64_t a00 = *compute | 1, a01 = a00 + 3;
        uint64_t a10 = a00 + 5, a11 = a00 + 7;
        uint64_t b00 = a00 + 11, b01 = a00 + 13;
        uint64_t b10 = a00 + 17, b11 = a00 + 19;
        for (int i = 0; i < 64; i++) {
            uint64_t c00 = a00 * b00 + a01 * b10;
            uint64_t c01 = a00 * b01 + a01 * b11;
            uint64_t c10 = a10 * b00 + a11 * b10;
            uint64_t c11 = a10 * b01 + a11 * b11;
            a00 = c00 ^ (c11 >> 1); a01 = c01 + 0x9e3779b97f4a7c15ULL;
            a10 = c10 ^ (c00 << 1); a11 = c11 + 0xbf58476d1ce4e5b9ULL;
        }
        *compute = a00 ^ a01 ^ a10 ^ a11;
    } else if (cfg.mode == MODE_PRIVATE_WRITE) {
        for (int i = 0; i < 256; i++) {
            *compute = *compute * 2862933555777941757ULL + 3037000493ULL;
            next[(*compute >> 16) % (cfg.hot_bytes / sizeof(*next))]++;
        }
    } else if (cfg.mode == MODE_STREAM) {
        size_t count = cfg.hot_bytes / sizeof(*next);
        for (int i = 0; i < 256; i++) {
            next[(*cursor)++ % count]++;
        }
    } else if (cfg.mode == MODE_SHARED) {
        for (int i = 0; i < 256; i++)
            atomic_fetch_add_explicit(&shared_lines[(*cursor)++ & 7], 1,
                                      memory_order_relaxed);
    } else if (cfg.mode == MODE_FALSE_SHARE) {
        for (int i = 0; i < 256; i++)
            atomic_fetch_add_explicit(&shared_lines[0], 1,
                                      memory_order_relaxed);
    } else {
        for (int i = 0; i < 256; i++)
            *compute = *compute * 2862933555777941757ULL + 3037000493ULL;
        __asm__ volatile("" : "+r"(*compute));
    }
    *ops += 256;
}

static const char *mode_name(void)
{
    switch (cfg.mode) {
    case MODE_PRIVATE_READ: return "private-read";
    case MODE_PRIVATE_WRITE: return "private-write";
    case MODE_STREAM: return "stream";
    case MODE_COMPUTE: return "compute";
    case MODE_SHARED: return "shared";
    case MODE_FALSE_SHARE: return "false-share";
    case MODE_L1_DEPENDENT: return "l1-dependent";
    case MODE_MATRIX_2X2: return "matrix-2x2";
    }
    return "unknown";
}
static const char *placement_name(void)
{
    return cfg.placement == PLACE_STAY ? "stay" :
           cfg.placement == PLACE_MOVE ? "move" : "linux";
}

static void usage(const char *prog)
{
    fprintf(stderr, "usage: %s --src N --dst N --peer N "
            "[--src-load N --dst-load N | --load N] "
            "--warmup-ms N --measure-ms N --window-us N --hot-bytes N "
            "[--target-ops N] [--target-nice -20..19] [--load-nice -20..19] "
            "[--balance-delay-ns N] [--decision-setup-ns N] "
            "--mode private-read|hot|private-write|stream|compute|shared|false-share|l1-dependent|matrix-2x2 "
            "[--balance-trigger] "
            "--placement stay|move|linux\n", prog);
}

int main(int argc, char **argv)
{
    size_t *next, cursor = 0;
    uint64_t compute = 1, ops = 0, last_ops = 0, migrations = 0;
    uint64_t opportunity_ns, decision_origin_ns, end_ns, next_window, previous_window;
    uint64_t previous_sample_ns, first_migration_ns = UINT64_MAX;
    uint64_t src_residency_ns = 0, dst_residency_ns = 0;
    uint64_t current = 0, completion_ns = 0, last_report_ns = UINT64_MAX;
    int previous_cpu, initial_cpu;
    pthread_t *loads, helper_thread, idle_trigger_thread;
    struct load_worker_arg *load_args;
    int total_load_threads;

    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--src") && ++i < argc) cfg.src = atoi(argv[i]);
        else if (!strcmp(argv[i], "--dst") && ++i < argc) cfg.dst = atoi(argv[i]);
        else if (!strcmp(argv[i], "--peer") && ++i < argc) cfg.peer = atoi(argv[i]);
        else if (!strcmp(argv[i], "--load") && ++i < argc) {
            /* Backward-compatible alias for the original source-only load. */
            cfg.src_load_threads = atoi(argv[i]);
            cfg.dst_load_threads = 0;
        } else if (!strcmp(argv[i], "--src-load") && ++i < argc)
            cfg.src_load_threads = atoi(argv[i]);
        else if (!strcmp(argv[i], "--dst-load") && ++i < argc)
            cfg.dst_load_threads = atoi(argv[i]);
        else if (!strcmp(argv[i], "--warmup-ms") && ++i < argc) cfg.warmup_ms = atoi(argv[i]);
        else if (!strcmp(argv[i], "--measure-ms") && ++i < argc) cfg.measure_ms = atoi(argv[i]);
        else if (!strcmp(argv[i], "--window-us") && ++i < argc) cfg.window_us = atoi(argv[i]);
        else if (!strcmp(argv[i], "--hot-bytes") && ++i < argc) cfg.hot_bytes = strtoull(argv[i], NULL, 0);
        else if (!strcmp(argv[i], "--target-ops") && ++i < argc) cfg.target_ops = strtoull(argv[i], NULL, 0);
        else if (!strcmp(argv[i], "--target-nice") && ++i < argc) cfg.target_nice = atoi(argv[i]);
        else if (!strcmp(argv[i], "--load-nice") && ++i < argc) cfg.load_nice = atoi(argv[i]);
        else if (!strcmp(argv[i], "--balance-delay-ns") && ++i < argc) cfg.balance_delay_ns = strtoull(argv[i], NULL, 0);
        else if (!strcmp(argv[i], "--decision-setup-ns") && ++i < argc) cfg.decision_setup_ns = strtoull(argv[i], NULL, 0);
        else if (!strcmp(argv[i], "--balance-trigger")) cfg.balance_trigger = 1;
        else if (!strcmp(argv[i], "--mode") && ++i < argc) {
            if (!strcmp(argv[i], "hot") || !strcmp(argv[i], "private-read"))
                cfg.mode = MODE_PRIVATE_READ;
            else if (!strcmp(argv[i], "private-write")) cfg.mode = MODE_PRIVATE_WRITE;
            else if (!strcmp(argv[i], "stream")) cfg.mode = MODE_STREAM;
            else if (!strcmp(argv[i], "compute")) cfg.mode = MODE_COMPUTE;
            else if (!strcmp(argv[i], "shared")) cfg.mode = MODE_SHARED;
            else if (!strcmp(argv[i], "false-share")) cfg.mode = MODE_FALSE_SHARE;
            else if (!strcmp(argv[i], "l1-dependent")) cfg.mode = MODE_L1_DEPENDENT;
            else if (!strcmp(argv[i], "matrix-2x2")) cfg.mode = MODE_MATRIX_2X2;
            else { usage(argv[0]); return 2; }
        } else if (!strcmp(argv[i], "--placement") && ++i < argc) {
            if (!strcmp(argv[i], "stay")) cfg.placement = PLACE_STAY;
            else if (!strcmp(argv[i], "move")) cfg.placement = PLACE_MOVE;
            else if (!strcmp(argv[i], "linux")) cfg.placement = PLACE_LINUX;
            else { usage(argv[0]); return 2; }
        } else { usage(argv[0]); return 2; }
    }
    if (cfg.src == cfg.dst || cfg.src == cfg.peer || cfg.dst == cfg.peer ||
        cfg.warmup_ms < 1 || cfg.measure_ms < 1 || cfg.window_us < 100 ||
        cfg.src_load_threads < 0 || cfg.dst_load_threads < 0 ||
        cfg.target_nice < -20 || cfg.target_nice > 19 ||
        cfg.load_nice < -20 || cfg.load_nice > 19) {
        usage(argv[0]); return 2;
    }
    if (cfg.balance_trigger && cfg.dst_load_threads != 0) {
        fprintf(stderr, "--balance-trigger requires --dst-load 0 so dst can become idle\n");
        return 2;
    }

    next = make_cycle(cfg.hot_bytes);
    if (!next) { fprintf(stderr, "working-set allocation failed\n"); return 2; }
    total_load_threads = cfg.src_load_threads + cfg.dst_load_threads;
    loads = total_load_threads ? calloc((size_t)total_load_threads, sizeof(*loads)) : NULL;
    load_args = total_load_threads ? calloc((size_t)total_load_threads, sizeof(*load_args)) : NULL;
    if (total_load_threads && (!loads || !load_args)) return 2;
    set_cpu(cfg.src);
    if (setpriority(PRIO_PROCESS, 0, cfg.target_nice)) {
        perror("setpriority target");
        return 2;
    }
    target_thread = pthread_self();
    for (int i = 0; i < total_load_threads; i++) {
        load_args[i].cpu = i < cfg.src_load_threads ? cfg.src : cfg.dst;
        load_args[i].seed = (uintptr_t)i + 1;
        if (pthread_create(&loads[i], NULL, load_worker, &load_args[i])) return 2;
    }
    if (pthread_create(&helper_thread, NULL, opportunity_helper, NULL)) return 2;
    if (cfg.balance_trigger && cfg.placement == PLACE_LINUX &&
        pthread_create(&idle_trigger_thread, NULL,
                       destination_idle_trigger, NULL))
        return 2;

    /* Warm the exact working set while migration is impossible. */
    end_ns = now_ns() + (uint64_t)cfg.warmup_ms * 1000000ULL;
    while (now_ns() < end_ns) do_batch(next, &cursor, &compute, &ops);

    /* Pair-affinity and forced-placement setup are outside the timed request.
     * The analysis adds calibrated kernel migration cost to forced move. */
    if (cfg.placement == PLACE_LINUX) set_pair(cfg.src, cfg.dst);
    initial_cpu = sched_getcpu();
    if (cfg.placement == PLACE_MOVE) {
        atomic_store_explicit(&forced_move_request, 1, memory_order_release);
        while (!atomic_load_explicit(&forced_move_ready, memory_order_acquire))
            __asm__ volatile("pause");
        while (sched_getcpu() != cfg.dst)
            sched_yield();
    }
    atomic_store_explicit(&phase, 1, memory_order_release);
    decision_origin_ns = now_ns();
    if (cfg.balance_trigger && cfg.placement == PLACE_LINUX)
        atomic_store_explicit(&target_about_to_yield, 1, memory_order_release);
    if (cfg.decision_setup_ns ||
        (cfg.balance_trigger && cfg.placement == PLACE_LINUX)) {
        uint64_t deadline = decision_origin_ns + cfg.decision_setup_ns;

        /* Keep the target eligible on src long enough for dst's new-idle
         * balance to inspect it. Forced references use the same yielding
         * interval so their source competitors have identical setup. This
         * phase creates the admission opportunity and is outside timed work. */
        do {
            sched_yield();
            if (!migrations && sched_getcpu() != initial_cpu) {
                migrations = 1;
                first_migration_ns = now_ns() - decision_origin_ns;
            }
        } while (now_ns() < deadline);
    }
    /* PLACE_STAY deliberately retains source-only affinity. */

    opportunity_ns = now_ns();
    previous_cpu = sched_getcpu();
    previous_sample_ns = now_ns();
    if (previous_cpu != initial_cpu) {
        if (!migrations)
            migrations = 1;
        if (first_migration_ns == UINT64_MAX)
            first_migration_ns = previous_sample_ns - decision_origin_ns;
    }
    previous_window = opportunity_ns;
    next_window = opportunity_ns + (uint64_t)cfg.window_us * 1000ULL;
    end_ns = opportunity_ns + (uint64_t)cfg.measure_ms * 1000000ULL;
    ops = last_ops = 0;
    puts("elapsed_ns,window_ns,cpu,initial_cpu,first_migration_ns,src_residency_ns,dst_residency_ns,migrations,delta_ops,total_ops,mode,placement,load,src_load,dst_load,hot_bytes,pid,target_ops,completion_ns,completed,target_nice,load_nice");
    while ((current = now_ns()) < end_ns &&
           (!cfg.target_ops || ops < cfg.target_ops)) {
        int cpu;
        do_batch(next, &cursor, &compute, &ops);
        current = now_ns(); cpu = sched_getcpu();
        if (cfg.target_ops && !completion_ns && ops >= cfg.target_ops)
            completion_ns = current - opportunity_ns;
        /* Residency is sampled once per short work batch. Charge the batch to
         * the CPU observed at its end; the resulting uncertainty is bounded
         * by one 256-operation batch rather than by the reporting window. */
        if (cpu == cfg.src)
            src_residency_ns += current - previous_sample_ns;
        else if (cpu == cfg.dst)
            dst_residency_ns += current - previous_sample_ns;
        previous_sample_ns = current;
        if (cpu != previous_cpu) {
            migrations++;
            if (first_migration_ns == UINT64_MAX)
                first_migration_ns = current - decision_origin_ns;
            previous_cpu = cpu;
        }
        if (current >= next_window) {
            printf("%llu,%llu,%d,%d,%lld,%llu,%llu,%llu,%llu,%llu,%s,%s,%d,%d,%d,%zu,%ld,%llu,%llu,%d,%d,%d\n",
                   (unsigned long long)(current - opportunity_ns),
                   (unsigned long long)(current - previous_window), cpu, initial_cpu,
                   first_migration_ns == UINT64_MAX ? -1LL :
                       (long long)first_migration_ns,
                   (unsigned long long)src_residency_ns,
                   (unsigned long long)dst_residency_ns,
                   (unsigned long long)migrations,
                   (unsigned long long)(ops - last_ops),
                   (unsigned long long)ops, mode_name(), placement_name(),
                   cfg.src_load_threads, cfg.src_load_threads,
                   cfg.dst_load_threads, cfg.hot_bytes, (long)getpid(),
                   (unsigned long long)cfg.target_ops,
                   (unsigned long long)completion_ns,
                   !cfg.target_ops || ops >= cfg.target_ops,
                   cfg.target_nice, cfg.load_nice);
            fflush(stdout); last_ops = ops; previous_window = current;
            last_report_ns = current - opportunity_ns;
            do next_window += (uint64_t)cfg.window_us * 1000ULL;
            while (next_window <= current);
        }
    }
    current = now_ns();
    if (last_report_ns != current - opportunity_ns) {
        int cpu = sched_getcpu();
        printf("%llu,%llu,%d,%d,%lld,%llu,%llu,%llu,%llu,%llu,%s,%s,%d,%d,%d,%zu,%ld,%llu,%llu,%d,%d,%d\n",
               (unsigned long long)(current - opportunity_ns),
               (unsigned long long)(current - previous_window), cpu, initial_cpu,
               first_migration_ns == UINT64_MAX ? -1LL :
                   (long long)first_migration_ns,
               (unsigned long long)src_residency_ns,
               (unsigned long long)dst_residency_ns,
               (unsigned long long)migrations,
               (unsigned long long)(ops - last_ops),
               (unsigned long long)ops, mode_name(), placement_name(),
               cfg.src_load_threads, cfg.src_load_threads,
               cfg.dst_load_threads, cfg.hot_bytes, (long)getpid(),
               (unsigned long long)cfg.target_ops,
               (unsigned long long)completion_ns,
               !cfg.target_ops || ops >= cfg.target_ops,
               cfg.target_nice, cfg.load_nice);
        fflush(stdout);
    }
    atomic_store_explicit(&phase, 2, memory_order_release);
    for (int i = 0; i < total_load_threads; i++) pthread_join(loads[i], NULL);
    pthread_join(helper_thread, NULL);
    if (cfg.balance_trigger && cfg.placement == PLACE_LINUX)
        pthread_join(idle_trigger_thread, NULL);
    free(load_args); free(loads); free(next);
    return 0;
}
