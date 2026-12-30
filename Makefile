PYTHON ?= python3

check:
	$(PYTHON) -m pytest -q tests
	shellcheck install.sh
	cd benchmark && shellcheck -x bench.sh session.sh products.sh drive.sh ../tests/window.sh

# What CHANGELOG.md says about VERSION, for the release on GitHub. Fails if that isn't
# the version in folder_size.py, or has no entry.
notes:
	@grep -qxF '__version__ = "$(VERSION)"' folder_size.py || \
		{ echo "folder_size.py isn't version $(VERSION)" >&2; exit 1; }
	@awk -v version="$(VERSION)" '/^## /{ on = $$2 == version; next } on { print; found = 1 } \
		END { exit !found }' CHANGELOG.md || \
		{ echo "CHANGELOG.md has no entry for $(VERSION)" >&2; exit 1; }

.PHONY: check notes
