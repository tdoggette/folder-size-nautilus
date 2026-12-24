PYTHON ?= python3
DATA_HOME ?= $(if $(XDG_DATA_HOME),$(XDG_DATA_HOME),$(HOME)/.local/share)
EXTENSIONS ?= $(DATA_HOME)/nautilus-python/extensions

.PHONY: install uninstall check

install:
	install -Dm644 folder_size.py "$(DESTDIR)$(EXTENSIONS)/folder_size.py"
	@echo "Installed. Run 'nautilus -q' to restart Nautilus (this closes its windows)."

uninstall:
	rm -f "$(DESTDIR)$(EXTENSIONS)/folder_size.py"
	@echo "Removed. Run 'nautilus -q' to restart Nautilus (this closes its windows)."

check:
	$(PYTHON) -m pytest -q tests
