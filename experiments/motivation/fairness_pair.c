#define _GNU_SOURCE
#include <errno.h>
#include <math.h>
#include <pthread.h>
#include <sched.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

struct worker { int id, src, dst, private_read; size_t *next, cursor; uint64_t ops, migrations, cpu_ns; int final_cpu; };
static _Atomic int ready, go, stop_flag;
static uint64_t now_ns(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC_RAW,&t); return (uint64_t)t.tv_sec*1000000000ULL+t.tv_nsec; }
static void pin_one(int cpu) { cpu_set_t s; CPU_ZERO(&s); CPU_SET(cpu,&s); int r=pthread_setaffinity_np(pthread_self(),sizeof(s),&s); if(r){errno=r;perror("affinity");exit(2);} }
static void pin_pair(int a,int b) { cpu_set_t s; CPU_ZERO(&s); CPU_SET(a,&s); CPU_SET(b,&s); int r=pthread_setaffinity_np(pthread_self(),sizeof(s),&s); if(r){errno=r;perror("affinity");exit(2);} }
static void *run_worker(void *arg) {
    struct worker *w=arg; uint64_t v=(uint64_t)w->id+1; pin_one(w->src);
    for (int k=0;k<4096;k++) w->cursor=w->next[w->cursor];
    atomic_fetch_add_explicit(&ready,1,memory_order_release);
    while(!atomic_load_explicit(&go,memory_order_acquire)) __asm__ volatile("pause");
    pin_pair(w->src,w->dst); int prev=sched_getcpu(); struct timespec a,b; clock_gettime(CLOCK_THREAD_CPUTIME_ID,&a);
    while(!atomic_load_explicit(&stop_flag,memory_order_relaxed)) {
        if(w->private_read) for(int j=0;j<256;j++) w->cursor=w->next[w->cursor];
        else { for(int j=0;j<256;j++) v=v*2862933555777941757ULL+3037000493ULL; __asm__ volatile("" : "+r"(v)); }
        w->ops+=256; int cpu=sched_getcpu(); if(cpu!=prev){w->migrations++;prev=cpu;}
    }
    clock_gettime(CLOCK_THREAD_CPUTIME_ID,&b); w->cpu_ns=(uint64_t)(b.tv_sec-a.tv_sec)*1000000000ULL+b.tv_nsec-a.tv_nsec; w->final_cpu=prev; return NULL;
}
static size_t gcd_size(size_t a, size_t b) {
    while (b) { size_t t = a % b; a = b; b = t; }
    return a;
}
static size_t *cycle(size_t bytes, unsigned salt) {
    size_t n=bytes/sizeof(size_t),*p; if(n<2||posix_memalign((void**)&p,64,n*sizeof(*p))) return NULL;
    size_t step=17+2*salt; while (gcd_size(n,step)!=1) step+=2; for(size_t i=0;i<n;i++) p[i]=(i+step)%n; return p;
}
int main(int argc,char **argv) {
    int src=0,dst=1,tasks=4,seconds=3,private_read=1; size_t bytes=262144;
    for(int i=1;i<argc;i++) {
        if(!strcmp(argv[i],"--src")&&++i<argc)src=atoi(argv[i]); else if(!strcmp(argv[i],"--dst")&&++i<argc)dst=atoi(argv[i]);
        else if(!strcmp(argv[i],"--tasks")&&++i<argc)tasks=atoi(argv[i]); else if(!strcmp(argv[i],"--seconds")&&++i<argc)seconds=atoi(argv[i]);
        else if(!strcmp(argv[i],"--hot-bytes")&&++i<argc)bytes=strtoull(argv[i],NULL,0); else if(!strcmp(argv[i],"--mode")&&++i<argc)private_read=!strcmp(argv[i],"private-read");
        else {fprintf(stderr,"bad argument: %s\n",argv[i]);return 2;}
    }
    if(src==dst||tasks<2||seconds<1)return 2;
    struct worker *w=calloc((size_t)tasks,sizeof(*w)); pthread_t *t=calloc((size_t)tasks,sizeof(*t));
    for(int i=0;i<tasks;i++){w[i]=(struct worker){.id=i,.src=src,.dst=dst,.private_read=private_read,.next=cycle(bytes,(unsigned)i)};if(!w[i].next)return 2;if(pthread_create(&t[i],NULL,run_worker,&w[i]))return 2;}
    while(atomic_load_explicit(&ready,memory_order_acquire)<tasks) __asm__ volatile("pause");
    atomic_store_explicit(&go,1,memory_order_release); uint64_t start=now_ns(),end=start+(uint64_t)seconds*1000000000ULL; while(now_ns()<end) { struct timespec z={0,10000000}; nanosleep(&z,NULL); }
    atomic_store(&stop_flag,1); puts("thread,ops,cpu_time_ns,final_cpu,migrations,mode,tasks,hot_bytes,pid");
    for(int i=0;i<tasks;i++){pthread_join(t[i],NULL);printf("%d,%llu,%llu,%d,%llu,%s,%d,%zu,%ld\n",i,(unsigned long long)w[i].ops,(unsigned long long)w[i].cpu_ns,w[i].final_cpu,(unsigned long long)w[i].migrations,private_read?"private-read":"compute",tasks,bytes,(long)getpid());free(w[i].next);} free(w);free(t);return 0;
}
