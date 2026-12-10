#define _GNU_SOURCE
#include <asm/unistd.h>
#include <errno.h>
#include <inttypes.h>
#include <linux/perf_event.h>
#include <pthread.h>
#include <sched.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

#define MAX_EVENTS 8
#define NAME_LEN 48
#define CACHELINE 64

enum workload_mode {
	MODE_COMPUTE, MODE_PRIVATE_READ, MODE_PRIVATE_WRITE, MODE_STREAM,
	MODE_READ_READ, MODE_READ_WRITE, MODE_WRITE_WRITE, MODE_FALSE_SHARE,
	MODE_CACHE_MAINT
};

struct raw_spec { char name[NAME_LEN]; uint64_t config; };
struct counter {
	char name[NAME_LEN];
	int fd;
	uint64_t value, enabled, running;
};
struct read_value { uint64_t value, enabled, running; };
struct schedstat_value { uint64_t run_ns, wait_ns, slices; };
struct shared_lines {
	_Atomic uint64_t a;
	_Atomic uint64_t b;
	char padding[CACHELINE - 2 * sizeof(uint64_t)];
	_Atomic uint64_t private_peer;
	char padding2[CACHELINE - sizeof(uint64_t)];
} __attribute__((aligned(CACHELINE)));

static struct shared_lines shared_data;
static _Atomic int peer_go, workers_go, stop_all;
static int src_cpu, dst_cpu, peer_cpu, load_workers;
static int warm_ms = 2000, pre_ms = 5, intensity = 100;
static uint64_t post_ops = 1000000, seed = 1;
static size_t working_bytes = 256 * 1024;
static enum workload_mode mode = MODE_PRIVATE_READ;
static uint32_t *next_index;
static uint64_t *data_words;
static size_t item_count, word_count;
static struct raw_spec raw_specs[MAX_EVENTS];
static int nr_raw, include_kernel, no_pmu;
static const char *placement = "stay", *mode_name = "private-read";

static uint64_t now_ns(void)
{
	struct timespec ts;
	clock_gettime(CLOCK_MONOTONIC_RAW, &ts);
	return (uint64_t)ts.tv_sec * 1000000000ULL + (uint64_t)ts.tv_nsec;
}

static bool read_schedstat(struct schedstat_value *value)
{
	FILE *stream = fopen("/proc/self/schedstat", "r");
	int fields;

	if (!stream)
		return false;
	fields = fscanf(stream, "%" SCNu64 " %" SCNu64 " %" SCNu64,
			&value->run_ns, &value->wait_ns, &value->slices);
	fclose(stream);
	return fields == 3;
}

static int read_llc_id(int cpu)
{
	char path[192], type[32];
	int best_level = -1, best_id = -1;

	for (int index = 0; index < 16; index++) {
		FILE *stream;
		int level, id;

		snprintf(path, sizeof(path),
			 "/sys/devices/system/cpu/cpu%d/cache/index%d/type", cpu, index);
		stream = fopen(path, "r");
		if (!stream)
			continue;
		if (fscanf(stream, "%31s", type) != 1) {
			fclose(stream);
			continue;
		}
		fclose(stream);
		if (strcmp(type, "Unified"))
			continue;

		snprintf(path, sizeof(path),
			 "/sys/devices/system/cpu/cpu%d/cache/index%d/level", cpu, index);
		stream = fopen(path, "r");
		if (!stream)
			continue;
		if (fscanf(stream, "%d", &level) != 1) {
			fclose(stream);
			continue;
		}
		fclose(stream);

		snprintf(path, sizeof(path),
			 "/sys/devices/system/cpu/cpu%d/cache/index%d/id", cpu, index);
		stream = fopen(path, "r");
		if (!stream)
			continue;
		if (fscanf(stream, "%d", &id) == 1 && level > best_level) {
			best_level = level;
			best_id = id;
		}
		fclose(stream);
	}
	return best_id;
}

static void die(const char *what)
{
	perror(what);
	exit(EXIT_FAILURE);
}

static void pin_current(int cpu)
{
	cpu_set_t set;
	CPU_ZERO(&set);
	CPU_SET(cpu, &set);
	if (sched_setaffinity(0, sizeof(set), &set))
		die("sched_setaffinity");
}

static uint64_t rng_next(uint64_t *state)
{
	uint64_t x = *state;
	x ^= x << 13;
	x ^= x >> 7;
	x ^= x << 17;
	return *state = x;
}

static enum workload_mode parse_mode(const char *name)
{
	static const char *const names[] = {
		"compute", "private-read", "private-write", "stream",
		"read-read", "read-write", "write-write", "false-share",
		"cache-maint"
	};
	for (size_t i = 0; i < sizeof(names) / sizeof(names[0]); i++)
		if (!strcmp(name, names[i]))
			return (enum workload_mode)i;
	fprintf(stderr, "unknown mode: %s\n", name);
	exit(2);
}

static bool has_peer(enum workload_mode m)
{
	return m >= MODE_READ_READ;
}

static void parse_raw_events(const char *arg)
{
	char *copy = strdup(arg), *save = NULL, *token;
	if (!copy)
		die("strdup");
	for (token = strtok_r(copy, ",", &save); token;
	     token = strtok_r(NULL, ",", &save)) {
		char *sep = strchr(token, ':');
		char *end = NULL;
		if (!sep || nr_raw >= MAX_EVENTS - 2) {
			fprintf(stderr, "bad or excessive raw event list: %s\n", arg);
			exit(2);
		}
		*sep = '\0';
		raw_specs[nr_raw].config = strtoull(sep + 1, &end, 0);
		if (!*token || !end || *end) {
			fprintf(stderr, "bad event specification: %s:%s\n", token, sep + 1);
			exit(2);
		}
		snprintf(raw_specs[nr_raw].name, NAME_LEN, "%s", token);
		nr_raw++;
	}
	free(copy);
}

static int perf_open(struct perf_event_attr *attr, int group_fd)
{
	return (int)syscall(__NR_perf_event_open, attr, 0, -1, group_fd, 0);
}

static int open_one_counter(struct counter *counter, uint32_t type,
			    uint64_t config, int group_fd, bool leader)
{
	struct perf_event_attr attr;
	memset(&attr, 0, sizeof(attr));
	attr.type = type;
	attr.size = sizeof(attr);
	attr.config = config;
	attr.disabled = leader ? 1 : 0;
	attr.exclude_kernel = include_kernel ? 0 : 1;
	attr.exclude_hv = 1;
	attr.read_format = PERF_FORMAT_TOTAL_TIME_ENABLED |
			   PERF_FORMAT_TOTAL_TIME_RUNNING;
	counter->fd = perf_open(&attr, group_fd);
	return counter->fd;
}

static int open_counters(struct counter counters[MAX_EVENTS])
{
	int nr = 0, leader;
	snprintf(counters[nr].name, NAME_LEN, "cycles");
	leader = open_one_counter(&counters[nr++], PERF_TYPE_HARDWARE,
				  PERF_COUNT_HW_CPU_CYCLES, -1, true);
	if (leader < 0)
		return -1;
	snprintf(counters[nr].name, NAME_LEN, "instructions");
	if (open_one_counter(&counters[nr++], PERF_TYPE_HARDWARE,
			     PERF_COUNT_HW_INSTRUCTIONS, leader, false) < 0)
		return -1;
	for (int i = 0; i < nr_raw; i++) {
		memcpy(counters[nr].name, raw_specs[i].name, NAME_LEN);
		counters[nr].name[NAME_LEN - 1] = '\0';
		if (open_one_counter(&counters[nr], PERF_TYPE_RAW,
				     raw_specs[i].config, leader, false) < 0)
			return -1;
		nr++;
	}
	return nr;
}

static void close_counters(struct counter *counters, int nr)
{
	for (int i = 0; i < nr; i++)
		if (counters[i].fd >= 0)
			close(counters[i].fd);
}

static void initialize_working_set(void)
{
	uint64_t state = seed ? seed : 1;
	uint32_t *permutation;
	item_count = working_bytes / sizeof(*next_index);
	word_count = working_bytes / sizeof(*data_words);
	if (item_count < 2 || word_count < 2) {
		fprintf(stderr, "working set must be at least 16 bytes\n");
		exit(2);
	}
	if (posix_memalign((void **)&next_index, CACHELINE,
			   item_count * sizeof(*next_index)) ||
	    posix_memalign((void **)&data_words, CACHELINE,
			   word_count * sizeof(*data_words)))
		die("posix_memalign");
	permutation = malloc(item_count * sizeof(*permutation));
	if (!permutation)
		die("malloc permutation");
	for (size_t i = 0; i < item_count; i++)
		permutation[i] = (uint32_t)i;
	for (size_t i = item_count - 1; i > 0; i--) {
		size_t j = rng_next(&state) % (i + 1);
		uint32_t tmp = permutation[i];
		permutation[i] = permutation[j];
		permutation[j] = tmp;
	}
	/* Convert the permutation into one dependent cycle. */
	uint32_t first = permutation[0], previous = first;
	for (size_t i = 1; i < item_count; i++) {
		uint32_t current = permutation[i];
		next_index[previous] = current;
		previous = current;
	}
	next_index[previous] = first;
	free(permutation);
	for (size_t i = 0; i < word_count; i++)
		data_words[i] = rng_next(&state);
}

static inline uint64_t private_operation(uint64_t state, uint32_t *cursor)
{
	switch (mode) {
	case MODE_COMPUTE:
		state = state * 2862933555777941757ULL + 3037000493ULL;
		state ^= state >> 23;
		break;
	case MODE_PRIVATE_READ:
		*cursor = next_index[*cursor];
		state += *cursor;
		break;
	case MODE_PRIVATE_WRITE:
		state = state * 6364136223846793005ULL + 1;
		data_words[(state >> 16) % word_count]++;
		break;
	case MODE_STREAM:
		data_words[(state++) % word_count]++;
		break;
	default:
		*cursor = next_index[*cursor];
		state += *cursor;
		break;
	}
	return state;
}

static inline uint64_t shared_operation(int id, uint64_t state, uint64_t op)
{
	bool shared = (op % 100) < (uint64_t)intensity;
	if (!shared) {
		state = state * 6364136223846793005ULL + 1;
		return state;
	}
	switch (mode) {
	case MODE_READ_READ:
		state += atomic_load_explicit(&shared_data.a, memory_order_relaxed);
		break;
	case MODE_READ_WRITE:
		if (id)
			state += atomic_load_explicit(&shared_data.a, memory_order_relaxed);
		else
			atomic_fetch_add_explicit(&shared_data.a, 1, memory_order_relaxed);
		break;
	case MODE_WRITE_WRITE:
		atomic_fetch_add_explicit(&shared_data.a, 1, memory_order_relaxed);
		break;
	case MODE_FALSE_SHARE:
		if (id)
			atomic_fetch_add_explicit(&shared_data.b, 1, memory_order_relaxed);
		else
			atomic_fetch_add_explicit(&shared_data.a, 1, memory_order_relaxed);
		break;
	case MODE_CACHE_MAINT:
#if defined(__aarch64__)
		__asm__ volatile("dc civac, %0\n\tdsb ish" :: "r"(&shared_data.a) : "memory");
#elif defined(__x86_64__) || defined(__i386__)
		__asm__ volatile("clflush (%0)\n\tmfence" :: "r"(&shared_data.a) : "memory");
#else
		atomic_thread_fence(memory_order_seq_cst);
#endif
		break;
	default:
		break;
	}
	return state;
}

static uint64_t run_for_ns(uint64_t duration_ns, uint64_t state)
{
	uint64_t end = now_ns() + duration_ns, op = 0;
	uint32_t cursor = next_index[0];
	while (now_ns() < end) {
		/* Amortize clock reads so the PMU window measures the workload. */
		for (unsigned batch = 0; batch < 1024; batch++, op++) {
			if (has_peer(mode))
				state = shared_operation(0, state, op);
			else
				state = private_operation(state, &cursor);
		}
	}
	return state ^ cursor;
}

static uint64_t run_fixed(uint64_t operations, uint64_t state)
{
	uint32_t cursor = next_index[0];
	for (uint64_t op = 0; op < operations; op++) {
		if (has_peer(mode))
			state = shared_operation(0, state, op);
		else
			state = private_operation(state, &cursor);
	}
	return state ^ cursor;
}

static void *peer_main(void *unused)
{
	uint64_t state = seed ^ 0x9e3779b97f4a7c15ULL, op = 0;
	(void)unused;
	pin_current(peer_cpu);
	while (!atomic_load_explicit(&peer_go, memory_order_acquire))
		;
	while (!atomic_load_explicit(&stop_all, memory_order_relaxed)) {
		state = shared_operation(1, state, op++);
		if (!(op & 0xffff))
			__asm__ volatile("" :: "r"(state) : "memory");
	}
	return (void *)(uintptr_t)(state != 0);
}

static void *load_worker_main(void *arg)
{
	uint64_t x = seed + (uintptr_t)arg + 17;
	pin_current(src_cpu);
	while (!atomic_load_explicit(&workers_go, memory_order_acquire))
		;
	while (!atomic_load_explicit(&stop_all, memory_order_relaxed)) {
		for (int i = 0; i < 256; i++)
			x = x * 2862933555777941757ULL + 3037000493ULL;
		__asm__ volatile("" :: "r"(x) : "memory");
	}
	return (void *)(uintptr_t)(x != 0);
}

static void usage(const char *program)
{
	fprintf(stderr,
		"usage: %s --src CPU --dst CPU --peer CPU --placement stay|move\n"
		"  --mode MODE --bytes N --warm-ms N --pre-ms N --post-ops N\n"
		"  --load-workers N --intensity 0..100 --seed N\n"
		"  --raw-events name:config[,name:config...] [--include-kernel|--no-pmu]\n",
		program);
}

int main(int argc, char **argv)
{
	struct counter counters[MAX_EVENTS];
	struct schedstat_value sched_before = {0}, sched_after = {0};
	pthread_t peer_thread, *worker_threads = NULL;
	bool peer_created = false, schedstat_valid;
	uint64_t state, pre_begin, pre_end, post_begin, post_end;
	uint64_t placement_begin, placement_end;
	int nr_counters = 0, actual_post_cpu;
	int src_llc_id, dst_llc_id, peer_llc_id;

	src_cpu = 0; dst_cpu = 2; peer_cpu = 4;
	memset(counters, 0xff, sizeof(counters));
	for (int i = 1; i < argc; i++) {
		if (!strcmp(argv[i], "--src") && ++i < argc) src_cpu = atoi(argv[i]);
		else if (!strcmp(argv[i], "--dst") && ++i < argc) dst_cpu = atoi(argv[i]);
		else if (!strcmp(argv[i], "--peer") && ++i < argc) peer_cpu = atoi(argv[i]);
		else if (!strcmp(argv[i], "--placement") && ++i < argc) placement = argv[i];
		else if (!strcmp(argv[i], "--mode") && ++i < argc) { mode_name = argv[i]; mode = parse_mode(mode_name); }
		else if (!strcmp(argv[i], "--bytes") && ++i < argc) working_bytes = strtoull(argv[i], NULL, 0);
		else if (!strcmp(argv[i], "--warm-ms") && ++i < argc) warm_ms = atoi(argv[i]);
		else if (!strcmp(argv[i], "--pre-ms") && ++i < argc) pre_ms = atoi(argv[i]);
		else if (!strcmp(argv[i], "--post-ops") && ++i < argc) post_ops = strtoull(argv[i], NULL, 0);
		else if (!strcmp(argv[i], "--load-workers") && ++i < argc) load_workers = atoi(argv[i]);
		else if (!strcmp(argv[i], "--intensity") && ++i < argc) intensity = atoi(argv[i]);
		else if (!strcmp(argv[i], "--seed") && ++i < argc) seed = strtoull(argv[i], NULL, 0);
		else if (!strcmp(argv[i], "--raw-events") && ++i < argc) parse_raw_events(argv[i]);
		else if (!strcmp(argv[i], "--include-kernel")) include_kernel = 1;
		else if (!strcmp(argv[i], "--no-pmu")) no_pmu = 1;
		else { usage(argv[0]); return 2; }
	}
	if (src_cpu == dst_cpu || src_cpu == peer_cpu || dst_cpu == peer_cpu ||
	    (strcmp(placement, "stay") && strcmp(placement, "move")) ||
	    intensity < 0 || intensity > 100 || warm_ms < 0 || pre_ms <= 0 ||
	    !post_ops || load_workers < 0) {
		usage(argv[0]);
		return 2;
	}

	pin_current(src_cpu);
	src_llc_id = read_llc_id(src_cpu);
	dst_llc_id = read_llc_id(dst_cpu);
	peer_llc_id = read_llc_id(peer_cpu);
	initialize_working_set();
	if (has_peer(mode)) {
		if (pthread_create(&peer_thread, NULL, peer_main, NULL))
			die("pthread_create peer");
		peer_created = true;
	}
	if (load_workers) {
		worker_threads = calloc((size_t)load_workers, sizeof(*worker_threads));
		if (!worker_threads)
			die("calloc workers");
		for (int i = 0; i < load_workers; i++)
			if (pthread_create(&worker_threads[i], NULL, load_worker_main,
					   (void *)(uintptr_t)i))
				die("pthread_create worker");
	}
	atomic_store_explicit(&peer_go, 1, memory_order_release);
	state = run_for_ns((uint64_t)warm_ms * 1000000ULL, seed ^ 0xd1b54a32d192ed03ULL);

	if (!no_pmu) {
		nr_counters = open_counters(counters);
		if (nr_counters < 0) {
			fprintf(stderr,
				"perf_event_open failed for grouped task counters: %s. "
				"Check perf_event_paranoid, event encodings, and available PMCs.\n",
				strerror(errno));
			return 3;
		}
		if (ioctl(counters[0].fd, PERF_EVENT_IOC_RESET, PERF_IOC_FLAG_GROUP) ||
		    ioctl(counters[0].fd, PERF_EVENT_IOC_ENABLE, PERF_IOC_FLAG_GROUP))
			die("enable perf group");
	}
	pre_begin = now_ns();
	state = run_for_ns((uint64_t)pre_ms * 1000000ULL, state);
	pre_end = now_ns();
	if (!no_pmu) {
		if (ioctl(counters[0].fd, PERF_EVENT_IOC_DISABLE, PERF_IOC_FLAG_GROUP))
			die("disable perf group");
		for (int i = 0; i < nr_counters; i++) {
			struct read_value rv;
			if (read(counters[i].fd, &rv, sizeof(rv)) != (ssize_t)sizeof(rv))
				die("read perf counter");
			counters[i].value = rv.value;
			counters[i].enabled = rv.enabled;
			counters[i].running = rv.running;
		}
	}

	atomic_store_explicit(&workers_go, 1, memory_order_release);
	schedstat_valid = read_schedstat(&sched_before);
	post_begin = now_ns();
	placement_begin = post_begin;
	pin_current(!strcmp(placement, "move") ? dst_cpu : src_cpu);
	placement_end = now_ns();
	actual_post_cpu = sched_getcpu();
	state = run_fixed(post_ops, state);
	post_end = now_ns();
	schedstat_valid = read_schedstat(&sched_after) && schedstat_valid;
	atomic_store_explicit(&stop_all, 1, memory_order_release);
	if (peer_created)
		pthread_join(peer_thread, NULL);
	for (int i = 0; i < load_workers; i++)
		pthread_join(worker_threads[i], NULL);

	printf("{\"mode\":\"%s\",\"placement\":\"%s\","
	       "\"src\":%d,\"dst\":%d,\"peer\":%d,\"actual_post_cpu\":%d,"
	       "\"src_llc_id\":%d,\"dst_llc_id\":%d,\"peer_llc_id\":%d,"
	       "\"same_llc\":%s,"
	       "\"bytes\":%zu,\"intensity\":%d,\"load_workers\":%d,"
	       "\"seed\":%" PRIu64 ",\"warm_ms\":%d,\"pre_ms\":%d,"
	       "\"pre_ns\":%" PRIu64 ",\"post_ops\":%" PRIu64 ","
	       "\"post_ns\":%" PRIu64 ",\"ns_per_op\":%.9f,"
	       "\"placement_call_ns\":%" PRIu64 ",\"schedstat_valid\":%s,"
	       "\"post_run_ns\":%" PRIu64 ",\"post_wait_ns\":%" PRIu64 ","
	       "\"post_slices\":%" PRIu64 ","
	       "\"include_kernel\":%s,\"sink\":%" PRIu64 ",\"events\":[",
	       mode_name, placement, src_cpu, dst_cpu, peer_cpu, actual_post_cpu,
	       src_llc_id, dst_llc_id, peer_llc_id,
	       src_llc_id >= 0 && src_llc_id == dst_llc_id ? "true" : "false",
	       working_bytes, intensity, load_workers, seed, warm_ms, pre_ms,
	       pre_end - pre_begin, post_ops, post_end - post_begin,
	       (double)(post_end - post_begin) / (double)post_ops,
	       placement_end - placement_begin,
	       schedstat_valid ? "true" : "false",
	       schedstat_valid ? sched_after.run_ns - sched_before.run_ns : 0,
	       schedstat_valid ? sched_after.wait_ns - sched_before.wait_ns : 0,
	       schedstat_valid ? sched_after.slices - sched_before.slices : 0,
	       include_kernel ? "true" : "false", state);
	for (int i = 0; i < nr_counters; i++) {
		if (i) putchar(',');
		printf("{\"name\":\"%s\",\"count\":%" PRIu64
		       ",\"time_enabled\":%" PRIu64 ",\"time_running\":%" PRIu64 "}",
		       counters[i].name, counters[i].value,
		       counters[i].enabled, counters[i].running);
	}
	puts("]}");

	close_counters(counters, nr_counters);
	free(worker_threads);
	free(next_index);
	free(data_words);
	return 0;
}
