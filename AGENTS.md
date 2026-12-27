# AGENTS.md — undoproof

- Package: `src/undoproof`, stdlib-only runtime Python >=3.11, console script `undoproof`.
- Commands: `uv run pytest tests/unit` (offline, fast), `uv run pytest tests/live -m live` (real pinned CLIs under bwrap no-network namespace), `uv run ruff check .`, `uv run python experiments/check_gate.py --check`.
- Regenerate evidence: `experiments/setup_runtime.sh` then `uv run python experiments/run_experiments.py` (writes `reports/`; long, disposable repos under `.runtime/`).
- Everything runtime-related (Node, pinned CLIs, reference clones, ledgers, temp repos) lives in ignored `.runtime/`. Never commit binaries, caches, or secrets.
- Agent model calls go only to a scripted local mock model on 127.0.0.1 inside `bwrap --unshare-net`; never use paid APIs, keys, or model weights.
- Gate criteria are frozen in `GATE.md`; do not weaken them. `reports/gate.json` must come from `experiments/check_gate.py` over real checked-in reports (`--check` verifies freshness).
- Keep modifications inside this project; do not touch workspace-level files, sibling projects, services, ports, or secrets.
