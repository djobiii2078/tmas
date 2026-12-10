#define _GNU_SOURCE
#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

static _Atomic int ready, request_started, stop_keepalive;
static _Atomic uint64_t first_target_ns, post_begin_ns, post_end_ns;
static int src_cpu, dst_cpu, controller_cpu, keepalive;
static unsigned warm_ms = 1000;
static uint64_t post_ops = 1000000;
static size_t bytes = 256 * 1024, words;
static uint64_t *data;
static const char *mode = "compute";

static uint64_t now_ns(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC_RAW, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ULL + ts.tv_nsec;
}

static void pin_thread(pthread_t thread, int cpu)
{
    cpu_set_t mask;
    int error;
    CPU_ZERO(&mask); CPU_SET(cpu, &mask);
    error = pthread_setaffinity_np(thread, sizeof(mask), &mask);
    if (error) { errno = error; perror("pthread_setaffinity_np"); exit(2); }
}

static inline uint64_t batch(uint64_t state, uint64_t *cursor, unsigned count)
{
    for (unsigned i = 0; i < count; i++) {
        if (!strcmp(mode, "private-read")) {
            *cursor = data[*cursor % words] % words;
            state += *cursor;
        } else if (!strcmp(mode, "private-write")) {
            state = state * 2862933555777941757ULL + 3037000493ULL;
            data[(state >> 16) % words]++;
        } else if (!strcmp(mode, "stream")) {
            data[(*cursor)++ % words]++;
        } else {
            state = state * 2862933555777941757ULL + 3037000493ULL;
        }
    }
    __asm__ volatile("" : "+r"(state) :: "memory");
    return state;
}

static void *worker_main(void *unused)
{
    uint64_t state = 1, cursor = 0, end;
    (void)unused;
    pin_thread(pthread_self(), src_cpu);
    end = now_ns() + (uint64_t)warm_ms * 1000000ULL;
    while (now_ns() < end) state = batch(state, &cursor, 256);
    atomic_store_explicit(&ready, 1, memory_order_release);
    while (!atomic_load_explicit(&request_started, memory_order_acquire))
        state = batch(state, &cursor, 64);
    while (sched_getcpu() != dst_cpu)
        state = batch(state, &cursor, 64);
    atomic_store_explicit(&first_target_ns, now_ns(), memory_order_release);
    atomic_store_explicit(&post_begin_ns, now_ns(), memory_order_release);
    for (uint64_t done = 0; done < post_ops; done += 64)
        state = batch(state, &cursor, post_ops - done < 64 ? post_ops - done : 64);
    atomic_store_explicit(&post_end_ns, now_ns(), memory_order_release);
    return (void *)(uintptr_t)(state != 0);
}

static void *keepalive_main(void *unused)
{
    uint64_t state = 7;
    (void)unused;
    pin_thread(pthread_self(), dst_cpu);
    while (!atomic_load_explicit(&stop_keepalive, memory_order_relaxed))
        state = state * 2862933555777941757ULL + 3037000493ULL;
    return (void *)(uintptr_t)(state != 0);
}

static long long signed_delta(uint64_t later, uint64_t earlier)
{
    return later >= earlier ? (long long)(later - earlier) :
                              -(long long)(earlier - later);
}

int main(int argc, char **argv)
{
    pthread_t worker, keeper;
    uint64_t request_begin, request_end, first, post_begin, post_end;
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--src") && ++i < argc) src_cpu = atoi(argv[i]);
        else if (!strcmp(argv[i], "--dst") && ++i < argc) dst_cpu = atoi(argv[i]);
        else if (!strcmp(argv[i], "--controller") && ++i < argc) controller_cpu = atoi(argv[i]);
        else if (!strcmp(argv[i], "--mode") && ++i < argc) mode = argv[i];
        else if (!strcmp(argv[i], "--bytes") && ++i < argc) bytes = strtoull(argv[i], NULL, 0);
        else if (!strcmp(argv[i], "--warm-ms") && ++i < argc) warm_ms = atoi(argv[i]);
        else if (!strcmp(argv[i], "--post-ops") && ++i < argc) post_ops = strtoull(argv[i], NULL, 0);
        else if (!strcmp(argv[i], "--dst-keepalive") && ++i < argc) keepalive = atoi(argv[i]);
        else { fprintf(stderr, "invalid argument\n"); return 2; }
    }
    if (src_cpu == dst_cpu || controller_cpu == src_cpu || controller_cpu == dst_cpu ||
        !post_ops || bytes < 4096 || (strcmp(mode, "compute") &&
        strcmp(mode, "private-read") && strcmp(mode, "private-write") &&
        strcmp(mode, "stream"))) return 2;
    words = bytes / sizeof(*data);
    if (posix_memalign((void **)&data, 64, words * sizeof(*data))) return 2;
    for (size_t i = 0; i < words; i++) data[i] = (i * 11400714819323198485ULL) % words;
    pin_thread(pthread_self(), controller_cpu);
    if (keepalive && pthread_create(&keeper, NULL, keepalive_main, NULL)) return 2;
    if (pthread_create(&worker, NULL, worker_main, NULL)) return 2;
    while (!atomic_load_explicit(&ready, memory_order_acquire)) sched_yield();
    /* Leave dst idle but recently active; do not turn keepalive into load. */
    if (keepalive) {
        atomic_store_explicit(&stop_keepalive, 1, memory_order_release);
        pthread_join(keeper, NULL);
    }
    request_begin = now_ns();
    atomic_store_explicit(&request_started, 1, memory_order_release);
    pin_thread(worker, dst_cpu);
    request_end = now_ns();
    pthread_join(worker, NULL);
    first = atomic_load_explicit(&first_target_ns, memory_order_acquire);
    post_begin = atomic_load_explicit(&post_begin_ns, memory_order_acquire);
    post_end = atomic_load_explicit(&post_end_ns, memory_order_acquire);
    printf("{\"mode\":\"%s\",\"bytes\":%zu,\"keepalive\":%d,"
           "\"src\":%d,\"dst\":%d,\"controller\":%d,"
           "\"affinity_call_ns\":%llu,\"request_to_first_dst_ns\":%llu,"
           "\"return_to_first_dst_ns\":%lld,\"post_ns\":%llu,\"post_ops\":%llu}\n",
           mode, bytes, keepalive, src_cpu, dst_cpu, controller_cpu,
           (unsigned long long)(request_end - request_begin),
           (unsigned long long)(first - request_begin),
           signed_delta(first, request_end),
           (unsigned long long)(post_end - post_begin),
           (unsigned long long)post_ops);
    free(data);
    return 0;
}
