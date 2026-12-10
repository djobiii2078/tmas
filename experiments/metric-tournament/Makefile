CC ?= cc
CFLAGS ?= -O2 -g -Wall -Wextra -Werror -pthread

.PHONY: all clean

all: migration_metric_probe

migration_metric_probe: migration_metric_probe.c
	$(CC) $(CFLAGS) -o $@ $<

clean:
	$(RM) migration_metric_probe
