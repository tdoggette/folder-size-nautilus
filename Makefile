PYTHON ?= python3

check:
	$(PYTHON) -m pytest -q tests
	shellcheck install.sh

.PHONY: check
