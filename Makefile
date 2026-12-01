# Recipes avoid shell-specific syntax so the same file works with GNU make on Linux, macOS and Windows.
# --no-sync: `make setup` owns the environment; other targets must not touch the network.

RUN := uv run --no-sync
HAS_WEB := $(wildcard web/package.json)

.PHONY: setup dev dev-api dev-web test lint format demo eval build up

setup:
	uv sync --extra dev
ifneq ($(HAS_WEB),)
	npm --prefix web ci
endif

dev:
	$(MAKE) -j2 dev-api dev-web

dev-api:
	$(RUN) uvicorn --factory autoresolve.api.app:create_app --reload --reload-dir src --reload-dir config --host 127.0.0.1 --port 8000

dev-web:
	npm --prefix web run dev

test:
	$(RUN) pytest --cov=autoresolve --cov-fail-under=85
	$(RUN) coverage report --include="*/governance/*" --fail-under=95

lint:
	$(RUN) ruff check .
	$(RUN) ruff format --check .
	$(RUN) mypy

format:
	$(RUN) ruff check --fix .
	$(RUN) ruff format .

demo:
	$(RUN) python -m autoresolve.cli demo --approve-all

eval:
	@echo "make eval: not yet implemented (Phase 10)"

build:
ifneq ($(HAS_WEB),)
	npm --prefix web run build
else
	@echo "make build: not yet implemented (Phase 9)"
endif

up:
	@echo "make up: not yet implemented (Phase 10)"
