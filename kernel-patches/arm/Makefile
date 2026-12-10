SHELL := /bin/bash

LINUX_SRC ?=
JOBS ?= $(shell nproc)
ARCH ?= arm64
CROSS_COMPILE ?= aarch64-linux-gnu-
LOCALVERSION ?= -tmas-arm
BASE_COMMIT := 7bc8e3ebb16d7287ad155d8d33c01c04dda1ee3d
PATCH := $(CURDIR)/0001-sched-add-SCAM-migration-admission-for-arm64.patch

.PHONY: help require-src check apply config build

help:
	@echo 'Raspberry Pi Linux 6.18.58 ARM64 TMAS/SCAM prototype:'
	@echo '  make LINUX_SRC=/path/to/raspberrypi-linux check'
	@echo '  make LINUX_SRC=/path/to/raspberrypi-linux apply config build'

require-src:
	@test -n "$(LINUX_SRC)" || { echo 'LINUX_SRC is required' >&2; exit 2; }
	@test -f "$(LINUX_SRC)/Makefile" || { echo 'not a kernel source tree: $(LINUX_SRC)' >&2; exit 2; }

check: require-src
	@test "$$($(MAKE) --no-print-directory -s -C "$(LINUX_SRC)" kernelversion)" = 6.18.58 || \
		{ echo 'ARM patch requires Raspberry Pi Linux 6.18.58' >&2; exit 2; }
	@if [[ -e "$(LINUX_SRC)/.git" ]]; then \
		test "$$(git -C "$(LINUX_SRC)" rev-parse HEAD)" = "$(BASE_COMMIT)" || \
			{ echo 'checkout the documented Raspberry Pi base $(BASE_COMMIT)' >&2; exit 2; }; \
		git -C "$(LINUX_SRC)" diff --quiet && \
		git -C "$(LINUX_SRC)" diff --cached --quiet || \
			{ echo 'kernel worktree has local modifications' >&2; exit 2; }; \
		git -C "$(LINUX_SRC)" apply --check "$(PATCH)"; \
	else \
		echo 'the ARM artifact requires a Git checkout of the exact Raspberry Pi base' >&2; \
		exit 2; \
	fi
	@echo 'ARM patch applies cleanly to $(BASE_COMMIT)'

apply: check
	git -C "$(LINUX_SRC)" am "$(PATCH)"

config: require-src
	@if [[ ! -f "$(LINUX_SRC)/.config" ]]; then \
		$(MAKE) -C "$(LINUX_SRC)" ARCH="$(ARCH)" \
			CROSS_COMPILE="$(CROSS_COMPILE)" bcm2712_defconfig; \
	fi
	"$(LINUX_SRC)/scripts/config" --file "$(LINUX_SRC)/.config" --enable SCHED_PMC_LLC
	$(MAKE) -C "$(LINUX_SRC)" ARCH="$(ARCH)" \
		CROSS_COMPILE="$(CROSS_COMPILE)" olddefconfig

build: require-src
	$(MAKE) -C "$(LINUX_SRC)" ARCH="$(ARCH)" \
		CROSS_COMPILE="$(CROSS_COMPILE)" -j"$(JOBS)" \
		LOCALVERSION="$(LOCALVERSION)" Image.gz modules dtbs
