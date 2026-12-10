CC ?= cc
CFLAGS ?= -O2 -g -Wall -Wextra -pthread

.PHONY: all clean
all: cache_worksteal cache_opportunity cache_migration_probe phase_change fairness_pair

cache_worksteal: cache_worksteal.c
	$(CC) $(CFLAGS) -o $@ $<

cache_opportunity: cache_opportunity.c
	$(CC) $(CFLAGS) -o $@ $<

cache_migration_probe: cache_migration_probe.c
	$(CC) $(CFLAGS) -o $@ $<

phase_change: phase_change.c
	$(CC) $(CFLAGS) -o $@ $<

fairness_pair: fairness_pair.c
	$(CC) $(CFLAGS) -o $@ $< -lm

clean:
	$(RM) cache_worksteal cache_opportunity cache_migration_probe phase_change fairness_pair
