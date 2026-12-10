SHELL := /bin/bash

LINUX_SRC ?=
JOBS ?= $(shell nproc)
LOCALVERSION ?= -tmas
OLD_CONFIG ?= /boot/config-$(shell uname -r)
EXPERIMENTS ?= $(abspath ../experiments/tmas-evaluation)
CALIBRATION_OUT ?= $(abspath ../results/cfixed-light)
SRC_CPU ?= 2
DST_CPU ?= 4
PEER_CPU ?= 6
CFIXED_FILE ?= $(CALIBRATION_OUT)/cfixed-ns.txt
BASE_PATCH := $(CURDIR)/0001-tmas-linux-7.3.6-eevdf-and-sched-ext.patch
RULE_PATCH := $(CURDIR)/0004-tmas-supported-rule-7.3.6.patch
PMU_PATCH := $(CURDIR)/0005-tmas-skylakex-private-read-and-tracing-7.3.6.patch
BROADWELL_PATCH := $(CURDIR)/0009-tmas-broadwell-x-private-read-7.3.6.patch
WAIT_PATCH := $(CURDIR)/0010-tmas-wait-reduction-7.3.6.patch
CACHE_NICE_PATCH := $(CURDIR)/0008-sched-cache-nice-tries-override-7.3.6.patch
MIGRATION_COST_PATCH := $(CURDIR)/0002-linux-7.3.6-stock-migration-cost-sysctl.patch

.PHONY: help require-src check apply config build bindeb-pkg calibrate-cfixed \
	show-cfixed set-cfixed

help:
	@echo 'Linux 7.3.6 TMAS targets:'
	@echo '  make LINUX_SRC=/path/to/linux check'
	@echo '  make LINUX_SRC=/path/to/linux apply config build'
	@echo '  make LINUX_SRC=/path/to/linux bindeb-pkg'
	@echo '  make calibrate-cfixed SRC_CPU=2 DST_CPU=4 PEER_CPU=6'
	@echo '  make show-cfixed'
	@echo '  sudo make set-cfixed'

require-src:
	@test -n "$(LINUX_SRC)" || { echo 'LINUX_SRC is required' >&2; exit 2; }
	@test -f "$(LINUX_SRC)/Makefile" || { echo 'not a kernel source tree: $(LINUX_SRC)' >&2; exit 2; }

check: require-src
	@test "$$($(MAKE) --no-print-directory -s -C "$(LINUX_SRC)" kernelversion)" = 7.3.6 || \
		{ echo 'kernel source must report version 7.3.6' >&2; exit 2; }
	@set -e; if [[ -d "$(LINUX_SRC)/.git" ]]; then \
		git -C "$(LINUX_SRC)" diff --quiet -- \
			include/linux/sched.h kernel/sched/core.c kernel/sched/fair.c \
			include/trace/events/sched.h kernel/sched/Makefile \
			kernel/sched/sched.h kernel/sched/ext/ext.c init/Kconfig || \
			{ echo 'TMAS target files have unstaged modifications' >&2; exit 2; }; \
		git -C "$(LINUX_SRC)" diff --cached --quiet -- \
			include/linux/sched.h kernel/sched/core.c kernel/sched/fair.c \
			include/trace/events/sched.h kernel/sched/Makefile \
			kernel/sched/sched.h kernel/sched/ext/ext.c init/Kconfig || \
			{ echo 'TMAS target files have staged modifications' >&2; exit 2; }; \
		tmp_index=$$(mktemp); rm -f "$$tmp_index"; \
		trap 'rm -f "$$tmp_index"' EXIT; \
		GIT_INDEX_FILE="$$tmp_index" git -C "$(LINUX_SRC)" read-tree HEAD; \
		echo 'checking 0001 base integration (Git source)'; \
		GIT_INDEX_FILE="$$tmp_index" git -C "$(LINUX_SRC)" apply --cached "$(BASE_PATCH)"; \
		echo 'checking 0004 supported/legacy rules'; \
		GIT_INDEX_FILE="$$tmp_index" git -C "$(LINUX_SRC)" apply --cached "$(RULE_PATCH)"; \
		echo 'checking 0005 Intel PMU and decision tracing'; \
		GIT_INDEX_FILE="$$tmp_index" git -C "$(LINUX_SRC)" apply --cached "$(PMU_PATCH)"; \
		echo 'checking 0009 Broadwell-X PMU profile'; \
		GIT_INDEX_FILE="$$tmp_index" git -C "$(LINUX_SRC)" apply --cached "$(BROADWELL_PATCH)"; \
		echo 'checking 0010 waiting-time reduction'; \
		GIT_INDEX_FILE="$$tmp_index" git -C "$(LINUX_SRC)" apply --cached "$(WAIT_PATCH)"; \
		echo 'checking 0008 cache_nice_tries research override'; \
		GIT_INDEX_FILE="$$tmp_index" git -C "$(LINUX_SRC)" apply --cached "$(CACHE_NICE_PATCH)"; \
		echo 'checking 0002 migration-recency research control'; \
		GIT_INDEX_FILE="$$tmp_index" git -C "$(LINUX_SRC)" apply --cached "$(MIGRATION_COST_PATCH)"; \
	else \
		command -v patch >/dev/null || { echo 'install the patch utility' >&2; exit 2; }; \
		tmp_tree=$$(mktemp -d); trap 'rm -rf "$$tmp_tree"' EXIT; \
		cd "$(LINUX_SRC)"; \
		for file in include/linux/sched.h kernel/sched/core.c kernel/sched/fair.c \
			include/trace/events/sched.h kernel/sched/Makefile \
			kernel/sched/sched.h kernel/sched/ext/ext.c init/Kconfig; do \
			mkdir -p "$$tmp_tree/$${file%/*}"; cp "$$file" "$$tmp_tree/$$file"; \
		done; \
		echo 'checking 0001 base integration (release tarball)'; \
		patch --directory="$$tmp_tree" --strip=1 --batch --forward <"$(BASE_PATCH)"; \
		echo 'checking 0004 supported/legacy rules'; \
		patch --directory="$$tmp_tree" --strip=1 --batch --forward <"$(RULE_PATCH)"; \
		echo 'checking 0005 Intel PMU and decision tracing'; \
		patch --directory="$$tmp_tree" --strip=1 --batch --forward <"$(PMU_PATCH)"; \
		echo 'checking 0009 Broadwell-X PMU profile'; \
		patch --directory="$$tmp_tree" --strip=1 --batch --forward <"$(BROADWELL_PATCH)"; \
		echo 'checking 0010 waiting-time reduction'; \
		patch --directory="$$tmp_tree" --strip=1 --batch --forward <"$(WAIT_PATCH)"; \
		echo 'checking 0008 cache_nice_tries research override'; \
		patch --directory="$$tmp_tree" --strip=1 --batch --forward <"$(CACHE_NICE_PATCH)"; \
		echo 'checking 0002 migration-recency research control'; \
		patch --directory="$$tmp_tree" --strip=1 --batch --forward <"$(MIGRATION_COST_PATCH)"; \
	fi; \
	echo 'patch series applies cleanly: 0001, 0004, 0005, 0009, 0010, 0008, then 0002'

apply: check
	@if [[ -d "$(LINUX_SRC)/.git" ]]; then \
		git -C "$(LINUX_SRC)" apply "$(BASE_PATCH)"; \
		git -C "$(LINUX_SRC)" apply "$(RULE_PATCH)"; \
		git -C "$(LINUX_SRC)" apply "$(PMU_PATCH)"; \
		git -C "$(LINUX_SRC)" apply "$(BROADWELL_PATCH)"; \
		git -C "$(LINUX_SRC)" apply "$(WAIT_PATCH)"; \
		git -C "$(LINUX_SRC)" apply "$(CACHE_NICE_PATCH)"; \
		git -C "$(LINUX_SRC)" apply "$(MIGRATION_COST_PATCH)"; \
	else \
		patch --directory="$(LINUX_SRC)" --strip=1 --batch --forward <"$(BASE_PATCH)"; \
		patch --directory="$(LINUX_SRC)" --strip=1 --batch --forward <"$(RULE_PATCH)"; \
		patch --directory="$(LINUX_SRC)" --strip=1 --batch --forward <"$(PMU_PATCH)"; \
		patch --directory="$(LINUX_SRC)" --strip=1 --batch --forward <"$(BROADWELL_PATCH)"; \
		patch --directory="$(LINUX_SRC)" --strip=1 --batch --forward <"$(WAIT_PATCH)"; \
		patch --directory="$(LINUX_SRC)" --strip=1 --batch --forward <"$(CACHE_NICE_PATCH)"; \
		patch --directory="$(LINUX_SRC)" --strip=1 --batch --forward <"$(MIGRATION_COST_PATCH)"; \
	fi

config: require-src
	@if [[ ! -f "$(LINUX_SRC)/.config" ]]; then \
		test -r "$(OLD_CONFIG)" || { echo 'OLD_CONFIG is not readable' >&2; exit 2; }; \
		cp "$(OLD_CONFIG)" "$(LINUX_SRC)/.config"; \
	fi
	"$(LINUX_SRC)/scripts/config" --file "$(LINUX_SRC)/.config" --enable SCHED_TMAS
	"$(LINUX_SRC)/scripts/config" --file "$(LINUX_SRC)/.config" --enable SCHED_TMAS_PMU_SKYLAKEX
	$(MAKE) -C "$(LINUX_SRC)" olddefconfig

build: require-src
	$(MAKE) -C "$(LINUX_SRC)" -j"$(JOBS)" LOCALVERSION="$(LOCALVERSION)"

bindeb-pkg: require-src
	$(MAKE) -C "$(LINUX_SRC)" -j"$(JOBS)" LOCALVERSION="$(LOCALVERSION)" bindeb-pkg

calibrate-cfixed:
	sudo "$(EXPERIMENTS)/calibrate_cfixed.sh" --src "$(SRC_CPU)" \
		--dst "$(DST_CPU)" --peer "$(PEER_CPU)" --output "$(CALIBRATION_OUT)"

show-cfixed:
	@test -r "$(CFIXED_FILE)" || { echo 'missing calibration: $(CFIXED_FILE)' >&2; exit 2; }
	@printf 'calibrated C_fixed: '; cat "$(CFIXED_FILE)"
	@if [[ -r /proc/sys/kernel/sched_tmas_fixed_cost_ns ]]; then \
		printf 'running kernel C_fixed: '; cat /proc/sys/kernel/sched_tmas_fixed_cost_ns; \
	fi

set-cfixed:
	@test "$$(id -u)" = 0 || { echo 'set-cfixed must run as root' >&2; exit 2; }
	@test -r "$(CFIXED_FILE)" || { echo 'missing calibration: $(CFIXED_FILE)' >&2; exit 2; }
	@test -w /proc/sys/kernel/sched_tmas_fixed_cost_ns || \
		{ echo 'boot a supported-rule TMAS kernel first' >&2; exit 2; }
	value=$$(tr -d '[:space:]' <"$(CFIXED_FILE)"); \
		sysctl -w kernel.sched_tmas_fixed_cost_ns="$$value"
