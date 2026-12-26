PYTHON ?= python3

.PHONY: test install-dev

test:
	$(PYTHON) -m pytest

install-dev:
	$(PYTHON) -m pip install -e ".[dev]"
