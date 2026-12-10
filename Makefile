SHELL := /bin/bash
ARCHIVE ?= ../tmas-osdi-artifact.tar.gz

.PHONY: check archive list

check:
	./scripts/check_artifact.sh

list:
	@find . -type f -not -path './.venv/*' -print | sort

archive: check
	@tar -C .. --exclude='tmas-osdi-artifact/.venv' \
		--exclude='tmas-osdi-artifact/results' \
		--exclude='tmas-osdi-artifact/tmas-osdi-artifact.tar.gz' \
		-czf "$(abspath $(ARCHIVE))" tmas-osdi-artifact
	@echo "created $(ARCHIVE)"
