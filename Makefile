.PHONY: bootstrap test check

# Create the environment and install the package with its development tools.
bootstrap:
	python3.12 -m venv .venv
	.venv/bin/python -m pip install -q --upgrade pip
	.venv/bin/python -m pip install -q -e ".[dev]"

test:
	.venv/bin/python -m pytest

# Lint, formatting and the public-tree check.
check:
	.venv/bin/ruff check .
	.venv/bin/ruff format --check .
	.venv/bin/python scripts/check_public_tree.py .
