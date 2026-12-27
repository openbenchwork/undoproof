.PHONY: test unit live gate reports build lint

unit:
	uv run pytest tests/unit

live:
	uv run pytest tests/live -m live

lint:
	uv run ruff check .

gate:
	uv run python experiments/check_gate.py

reports:
	uv run python experiments/run_experiments.py

build:
	uv build

test: lint unit
