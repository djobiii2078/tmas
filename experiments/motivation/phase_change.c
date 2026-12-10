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

enum mode { M_COMPUTE, M_PRIVATE_READ, M_FALSE_SHARE };
static _Atomic int running, active_mode;
static _Atomic uint64_t shared_line[8];
static int src_cpu, dst_cpu, peer_cpu, src_load, dst_load;

static uint64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC_RAW, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ULL + ts.tv_nsec;
}
static void affinity_one(int cpu) {
    cpu_set_t set; CPU_ZERO(&set); CPU_SET(cpu, &set);
    int rc = pthread_setaffinity_np(pthread_self(), sizeof(set), &set);
    if (rc) { errno = rc; perror("pthread_setaffinity_np"); exit(2); }
}
static void affinity_pair(void) {
    cpu_set_t set; CPU_ZERO(&set); CPU_SET(src_cpu, &set); CPU_SET(dst_cpu, &set);
    int rc = pthread_setaffinity_np(pthread_self(), sizeof(set), &set);
    if (rc) { errno = rc; perror("pthread_setaffinity_np"); exit(2); }
}
static void *load_worker(void *arg) {
    int cpu = (int)(uintptr_t)arg;
    uintptr_t v = (uintptr_t)cpu + 1;
    affinity_one(cpu);
    while (!atomic_load_explicit(&running, memory_order_acquire)) __asm__ volatile("pause");
    while (atomic_load_explicit(&running, memory_order_relaxed)) {
        v = v * 2862933555777941757ULL + 3037000493ULL;
        __asm__ volatile("" : "+r"(v));
    }
    return NULL;
}
static void *peer_worker(void *unused) {
    (void)unused; affinity_one(peer_cpu);
    while (!atomic_load_explicit(&running, memory_order_acquire)) __asm__ volatile("pause");
    while (atomic_load_explicit(&running, memory_order_relaxed)) {
        if (atomic_load_explicit(&active_mode, memory_order_relaxed) == M_FALSE_SHARE)
            atomic_fetch_add_explicit(&shared_line[1], 1, memory_order_relaxed);
        else
            __asm__ volatile("pause");
    }
    return NULL;
}
static uint64_t rng_next(uint64_t *s) {
    uint64_t x=*s; x^=x<<13; x^=x>>7; x^=x<<17; return *s=x;
}
static size_t *make_cycle(size_t bytes) {
    size_t n=bytes/sizeof(size_t), *next, *order; uint64_t s=0x9e3779b97f4a7c15ULL;
    if (n < 2 || posix_memalign((void **)&next, 64, n*sizeof(*next))) return NULL;
    order=malloc(n*sizeof(*order)); if (!order) { free(next); return NULL; }
    for (size_t i=0;i<n;i++) order[i]=i;
    for (size_t i=n-1;i;i--) { size_t j=rng_next(&s)%(i+1), t=order[i]; order[i]=order[j]; order[j]=t; }
    for (size_t i=0;i<n;i++) next[order[i]]=order[(i+1)%n];
    free(order); return next;
}
static const char *mode_name(enum mode m) {
    return m==M_COMPUTE ? "compute" : m==M_PRIVATE_READ ? "private-read" : "false-share";
}
static enum mode parse_mode(const char *s) {
    if (!strcmp(s,"compute")) return M_COMPUTE;
    if (!strcmp(s,"private-read")) return M_PRIVATE_READ;
    if (!strcmp(s,"false-share")) return M_FALSE_SHARE;
    fprintf(stderr,"invalid mode: %s\n",s); exit(2);
}
int main(int argc, char **argv) {
    int phases=20, phase_ms=250, window_ms=25, warmup_ms=1000; size_t bytes=262144;
    enum mode first=M_PRIVATE_READ, second=M_COMPUTE;
    src_cpu=0; dst_cpu=1; peer_cpu=2;
    for (int i=1;i<argc;i++) {
        if (!strcmp(argv[i],"--src") && ++i<argc) src_cpu=atoi(argv[i]);
        else if (!strcmp(argv[i],"--dst") && ++i<argc) dst_cpu=atoi(argv[i]);
        else if (!strcmp(argv[i],"--peer") && ++i<argc) peer_cpu=atoi(argv[i]);
        else if (!strcmp(argv[i],"--src-load") && ++i<argc) src_load=atoi(argv[i]);
        else if (!strcmp(argv[i],"--dst-load") && ++i<argc) dst_load=atoi(argv[i]);
        else if (!strcmp(argv[i],"--phases") && ++i<argc) phases=atoi(argv[i]);
        else if (!strcmp(argv[i],"--phase-ms") && ++i<argc) phase_ms=atoi(argv[i]);
        else if (!strcmp(argv[i],"--window-ms") && ++i<argc) window_ms=atoi(argv[i]);
        else if (!strcmp(argv[i],"--warmup-ms") && ++i<argc) warmup_ms=atoi(argv[i]);
        else if (!strcmp(argv[i],"--hot-bytes") && ++i<argc) bytes=strtoull(argv[i],NULL,0);
        else if (!strcmp(argv[i],"--first") && ++i<argc) first=parse_mode(argv[i]);
        else if (!strcmp(argv[i],"--second") && ++i<argc) second=parse_mode(argv[i]);
        else { fprintf(stderr,"bad argument: %s\n",argv[i]); return 2; }
    }
    if (src_cpu==dst_cpu || src_cpu==peer_cpu || dst_cpu==peer_cpu || phases<2 ||
        phase_ms<10 || window_ms<1 || phase_ms%window_ms) return 2;
    size_t *next=make_cycle(bytes), cursor=0; if (!next) return 2;
    int nload=src_load+dst_load; pthread_t *loads=calloc((size_t)nload,sizeof(*loads)), peer;
    affinity_one(src_cpu);
    for (int i=0;i<nload;i++) {
        int cpu=i<src_load ? src_cpu : dst_cpu;
        if (pthread_create(&loads[i],NULL,load_worker,(void *)(uintptr_t)cpu)) return 2;
    }
    if (pthread_create(&peer,NULL,peer_worker,NULL)) return 2;
    atomic_store(&active_mode, first); atomic_store_explicit(&running,1,memory_order_release);
    uint64_t end=now_ns()+(uint64_t)warmup_ms*1000000ULL, v=1;
    while (now_ns()<end) for (int j=0;j<256;j++) cursor=next[cursor];
    affinity_pair();
    puts("phase,window,mode,elapsed_ns,ops,start_cpu,end_cpu,migrations,src_load,dst_load,hot_bytes,pid");
    for (int p=0;p<phases;p++) {
        enum mode m=(p&1)?second:first; atomic_store(&active_mode,m);
        for (int w=0;w<phase_ms/window_ms;w++) {
            uint64_t start=now_ns(), stop=start+(uint64_t)window_ms*1000000ULL, ops=0, migrations=0;
            int start_cpu=sched_getcpu(), prev=start_cpu;
            while (now_ns()<stop) {
                if (m==M_PRIVATE_READ) for (int j=0;j<256;j++) cursor=next[cursor];
                else if (m==M_FALSE_SHARE) for (int j=0;j<256;j++) atomic_fetch_add_explicit(&shared_line[0],1,memory_order_relaxed);
                else { for (int j=0;j<256;j++) v=v*2862933555777941757ULL+3037000493ULL; __asm__ volatile("" : "+r"(v)); }
                ops+=256; int cpu=sched_getcpu(); if (cpu!=prev) { migrations++; prev=cpu; }
            }
            printf("%d,%d,%s,%llu,%llu,%d,%d,%llu,%d,%d,%zu,%ld\n",p,w,mode_name(m),
                   (unsigned long long)(now_ns()-start),(unsigned long long)ops,start_cpu,prev,
                   (unsigned long long)migrations,src_load,dst_load,bytes,(long)getpid());
        }
        fflush(stdout);
    }
    atomic_store(&running,0); for (int i=0;i<nload;i++) pthread_join(loads[i],NULL); pthread_join(peer,NULL);
    free(loads); free(next); return 0;
}
