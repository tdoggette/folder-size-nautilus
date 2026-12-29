PYTHON ?= python3

check:
	$(PYTHON) -m pytest -q tests
	shellcheck install.sh
	cd benchmark && shellcheck -x bench.sh session.sh products.sh drive.sh

.PHONY: check
