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
#include <unistd.h>

/* A trace-friendly workload, not an oracle by itself.  Paired affinity runs
 * label stay/move outcomes; sched tracepoints label what Linux actually did. */
struct cfg { int src, dst, peer, load_threads, seconds, shared; size_t bytes; };
static struct cfg cfg = { .src=0, .dst=1, .peer=2, .load_threads=1,
                          .seconds=10, .shared=1, .bytes=4*1024*1024 };
static _Atomic int stop_now;
static _Atomic uint64_t shared_line[8];
static const char *placement = "pair";

static uint64_t ns(void) {
    struct timespec t; clock_gettime(CLOCK_MONOTONIC_RAW, &t);
    return (uint64_t)t.tv_sec * 1000000000ull + (uint64_t)t.tv_nsec;
}
static void pin_one(int cpu) {
    cpu_set_t m; CPU_ZERO(&m); CPU_SET(cpu, &m);
    if (pthread_setaffinity_np(pthread_self(), sizeof(m), &m)) { perror("affinity"); exit(2); }
}
static void allow_pair(int a, int b) {
    cpu_set_t m; CPU_ZERO(&m); CPU_SET(a, &m); CPU_SET(b, &m);
    if (pthread_setaffinity_np(pthread_self(), sizeof(m), &m)) { perror("affinity"); exit(2); }
}
static void *peer_fn(void *unused) {
    (void)unused; pin_one(cfg.peer); uint64_t x=1;
    while (!atomic_load_explicit(&stop_now, memory_order_relaxed)) {
        if (cfg.shared) atomic_fetch_add_explicit(&shared_line[x++ & 7], 1, memory_order_relaxed);
        else { x = x * 2862933555777941757ULL + 3037000493ULL; __asm__ volatile("" : "+r"(x)); }
    }
    return NULL;
}
static void *load_fn(void *arg) {
    pin_one(cfg.src); uintptr_t x=(uintptr_t)arg+1;
    while (!atomic_load_explicit(&stop_now, memory_order_relaxed)) { x=x*1103515245+12345; __asm__ volatile("" : "+r"(x)); }
    return NULL;
}
int main(int argc, char **argv) {
    for (int i=1; i<argc; i++) {
        if (!strcmp(argv[i],"--src") && ++i<argc) cfg.src=atoi(argv[i]);
        else if (!strcmp(argv[i],"--dst") && ++i<argc) cfg.dst=atoi(argv[i]);
        else if (!strcmp(argv[i],"--peer") && ++i<argc) cfg.peer=atoi(argv[i]);
        else if (!strcmp(argv[i],"--load") && ++i<argc) cfg.load_threads=atoi(argv[i]);
        else if (!strcmp(argv[i],"--seconds") && ++i<argc) cfg.seconds=atoi(argv[i]);
        else if (!strcmp(argv[i],"--bytes") && ++i<argc) cfg.bytes=strtoull(argv[i],0,0);
        else if (!strcmp(argv[i],"--mode") && ++i<argc) cfg.shared=!strcmp(argv[i],"shared");
        else if (!strcmp(argv[i],"--placement") && ++i<argc) placement=argv[i];
        else { fprintf(stderr,"usage: %s --src N --dst N --peer N --load N --seconds N --bytes N --mode shared|private --placement pair|src|dst\n",argv[0]); return 2; }
    }
    if (cfg.src==cfg.dst || cfg.src==cfg.peer || cfg.dst==cfg.peer) { fprintf(stderr,"choose three distinct CPUs\n"); return 2; }
    uint64_t *buf; if (posix_memalign((void**)&buf, 64, cfg.bytes)) return 2;
    size_t n=cfg.bytes/sizeof(*buf); for (size_t i=0;i<n;i++) buf[i]=(i+64/sizeof(*buf))%n;
    pthread_t peer, *loads=calloc((size_t)cfg.load_threads,sizeof(*loads));
    pthread_create(&peer,0,peer_fn,0);
    for (int i=0;i<cfg.load_threads;i++) pthread_create(&loads[i],0,load_fn,(void*)(uintptr_t)i);
    if (!strcmp(placement,"src")) pin_one(cfg.src);
    else if (!strcmp(placement,"dst")) pin_one(cfg.dst);
    else if (!strcmp(placement,"pair")) allow_pair(cfg.src,cfg.dst);
    else { fprintf(stderr,"unknown placement %s\n",placement); return 2; }
    fprintf(stdout,"elapsed_ns,cpu,migrations,iterations,mode,load,bytes\n"); fflush(stdout);
    uint64_t begin=ns(), last=begin, iters=0, migrations=0; int last_cpu=sched_getcpu(); size_t p=0;
    while (ns()-begin < (uint64_t)cfg.seconds*1000000000ull) {
        for (int j=0;j<1024;j++) {
            p=buf[p];
            if (cfg.shared) atomic_fetch_add_explicit(&shared_line[p&7],1,memory_order_relaxed);
            else buf[p]^=(uint64_t)p;
            iters++;
        }
        int cpu=sched_getcpu(); if (cpu!=last_cpu) { migrations++; last_cpu=cpu; }
        uint64_t now=ns(); if (now-last>=10000000ull) {
            printf("%llu,%d,%llu,%llu,%s,%d,%zu\n",(unsigned long long)(now-begin),cpu,
              (unsigned long long)migrations,(unsigned long long)iters,cfg.shared?"shared":"private",cfg.load_threads,cfg.bytes);
            fflush(stdout); last=now;
        }
    }
    atomic_store(&stop_now,1); pthread_join(peer,0); for(int i=0;i<cfg.load_threads;i++) pthread_join(loads[i],0);
    free(loads); free(buf); return 0;
}
