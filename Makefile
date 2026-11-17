VENV ?= .venv
PY := $(VENV)/bin/python
PIP := $(VENV)/bin/pip

.PHONY: setup lint format type test test-all mock run-once clean

setup:
	python3.12 -m venv $(VENV)
	$(PIP) install -r requirements-dev.txt
	$(PIP) install -e .

lint:
	$(VENV)/bin/ruff check .

format:
	$(VENV)/bin/black .

type:
	$(VENV)/bin/mypy

test:
	$(PY) -m pytest -q -m "not integration"

test-all:
	$(PY) -m pytest -q

mock:
	$(PY) -m http.server 8765 --bind 127.0.0.1 --directory mocksite

run-once:
	$(PY) -m pagerunner --job-file examples/job_mock_success.json

clean:
	rm -rf .mypy_cache .pytest_cache .ruff_cache .coverage artifacts data
