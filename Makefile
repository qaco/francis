# `make` runs every check and goes on past a failure, so that each one reports.
MAKEFLAGS += -k
.PHONY: check test typecheck lint format-check size format lint-fix setup

# Pyright's version is pinned on purpose: silence its advice to upgrade.
export PYRIGHT_PYTHON_IGNORE_WARNINGS := 1

PYTHON_DIRECTORIES := src tests

check: test typecheck lint format-check size

test:
	uv run --locked pytest --cov

typecheck:
	uv run --locked pyright

lint:
	uv run --locked ruff check $(PYTHON_DIRECTORIES)

format-check:
	uv run --locked ruff format --check $(PYTHON_DIRECTORIES)

# In `check` so that each change shows how the code and the tests grow or shrink.
size:
	@for directory in $(PYTHON_DIRECTORIES); do \
		printf '%s: %s lines\n' $$directory "$$(find $$directory -name '*.py' -exec cat {} + | wc -l | tr -d ' ')"; \
	done

format:
	uv run --locked ruff format $(PYTHON_DIRECTORIES)

lint-fix:
	uv run --locked ruff check --fix $(PYTHON_DIRECTORIES)

setup:
	@for tool in uv git; do \
		command -v $$tool >/dev/null || { echo "setup needs $$tool on PATH"; exit 1; }; \
	done
	uv sync --locked
	uv run --locked pre-commit install
