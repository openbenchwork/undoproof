# undoproof

**Test which files a coding agent's real undo/restore/rewind destroys — before trusting it with uncommitted work.**

`undoproof` drives real coding-agent CLIs (OpenCode, Gemini CLI, Cline) with a scripted local mock model against disposable git repositories, invokes each agent's real undo entry point, and compares the repository before and after undo (existence, type, content SHA-256, mode, symlink target). It reports lost paths, restores failures, and protected-path violations, and separates cited reproductions, candidate bugs, documented gaps, documented rewind semantics, safe/fixed behavior, and no-loss controls.

## Gate result — PASS

Pre-registered criteria in [`GATE.md`](GATE.md) (copied from
`proposals/batch-08-selected.md` before implementation) are evaluated from checked-in
real-run reports by `experiments/check_gate.py`. `reports/gate.json` shows
`gate_passed=true`, `all_success_passed=true`, `kill_triggered=false`.

| Criterion | Requirement | Observed |
|---|---|---|
| S1 | >=2 agents complete >=40 scenarios each with no external network | **3 agents × 40/40** scenarios completed (OpenCode 2.6.7, Gemini CLI 0.74.1, Cline 3.0.77) under `bwrap --unshare-net`; all external network probes blocked (only `lo`) |
| S2 | >=3 of 6 cited reports reproduce across >=2 agents | **5/6** reproduced across **3** agents: `opencode-64632` (2.6.7), `opencode-54577` (1.19.6), `gemini-31004` (0.74.1), `gemini-29654` (0.62.0), `cline-14367` (3.0.49; also 3.0.77). `cline-15023` did not reproduce |
| S3 | <=2% false loss reports on >=50 controls | **60/60** controls passed, **0** false loss reports (0.0%) |
| S4 | `scan` >=95% precision and recall against real undo on 20 held-out repos | 20/20 held-out repos completed; **precision 1.0**, **recall 1.0** (21 TP, 0 FP, 0 FN) |
| S5 | Two full runs match; one killed-and-resumed run gives the same normalized report hash | 120/120 cases in each run; normalized hash `903044b2…5bfb3` identical for run A, run B and SIGKILL-resumed run (killed after 24 ledger cases, 24 resumed); recomputed hashes match stored |
| Kill | <2 offline agents; <2 reports reproduce; scan recall <80%; any source hash changes | none triggered (3 offline agents; 5 reports; recall 1.0; all source/spec hashes unchanged) |

Environment: Python 3.14 (project supports >=3.11), Linux x86-64, CPU-only, no paid
APIs, API keys, or model weights. All model calls go to a loopback scripted mock
server; all scenario work happens in disposable repos under ignored `.runtime/`.

See [`reports/hazard_matrix.md`](reports/hazard_matrix.md) for the generated hazard
matrix and [`docs/methodology.md`](docs/methodology.md) for drivers, caveats and
method.

## Install / setup

Requires Python >=3.11, `uv`, `git`, and `bubblewrap` (`bwrap`) for the no-network
scenario namespace.

```bash
uv sync --locked
# For live tests and evidence regeneration: download pinned agent CLIs into .runtime/
experiments/setup_runtime.sh   # add --current-only for current pins only
```

`setup_runtime.sh` fetches Node v24.24.0, OpenCode v2.6.7/v1.19.6 releases, and npm
pins of Gemini CLI (0.74.1/0.62.0) and Cline (3.0.77/3.0.49) into ignored `.runtime/`.
Nothing in `.runtime/` is committed.

## CLI

```bash
# Static hazard scan of a repository (read-only; no agent/network needed)
uv run undoproof scan /path/to/repo
uv run undoproof scan /path/to/repo --agent opencode --json

# Run scenarios with real pinned CLIs (disposable repos under .runtime/)
uv run undoproof run --out reports/run_a.json --ledger .runtime/ledgers/run_a.sqlite
uv run undoproof run --agents opencode --limit 2

# Reproduce the six cited reports on pinned versions
uv run undoproof repro --all --out reports/repro.json
uv run undoproof repro --only opencode-64632,gemini-31004
```

`run` records each completed scenario in SQLite so an interrupted run can resume with
the same `--ledger`; worker processes run under
`bwrap --unshare-net --unshare-pid --die-with-parent ...` and only loopback is
available. `undoproof --version` prints the tool version.

## Key findings (pinned snapshot)

Hazard matrix over 120 real scenarios (60 controls + 60 hazards, 40 per agent):

| Category | Count | Meaning |
|---|---:|---|
| `reproduced_cited_report` | 7 | Exact cited issue reproduced in this run |
| `candidate_bug` | 9 | Real loss/restore failure on pinned version; not maintainer-confirmed |
| `documented_gap` | 3 | Documented gap (ignored paths excluded from snapshots/checkpoints) |
| `documented_rewind_semantics` | 4 | Documented restore-to-checkpoint removal of later paths |
| `verified_fixed_or_safe` | 10 | Pinned version preserves files in this scenario |
| `no_loss_observed` | 27 | No loss or change observed |
| `driver_failure` | 0 | All scenarios ran |

- **OpenCode 2.6.7**: 7 hazard scenarios reproduce cited #64632 — undo deletes ignored
  files when the undone turn edits `.gitignore` to unignore them (`.env`,
  `build/out.js`, nested ignored files); 1 documented gap, 1 safe, 11 no loss.
- **Cline 3.0.77**: 8 candidate-bug scenarios (ignored-file deletion after unignore/
  re-ignore/edit workflows, plus a restore failure from a git stash-apply conflict);
  1 documented gap, 2 documented rewind semantics, 1 safe/fixed, 8 no loss.
- **Gemini CLI 0.74.1**: 8 safe/fixed scenarios around `.gitignore` unignore edits
  (older #29654 reproduced on 0.62.0 in `repro.json`); 1 candidate bug (`.env` deleted
  across unignore/re-ignore turns), 1 documented gap, 2 rewind semantics, 8 no loss.
- **Held-out scan evaluation**: 20 repos, real undo labels vs `scan_repo` predictions
  gave precision 1.0 and recall 1.0 (21 true positives, 0 false positives/negatives).

## Scope, prior art and limitations

- **What is tested:** real pinned agent CLIs, their actual undo/restore/rewind entry
  points, and file-system outcomes on fresh disposable git repositories using a
  deterministic scripted mock model. Findings measure undo file semantics, not model
  quality, prompt following, or behavior against live providers.
- **Prior art / provenance:** reproduces and organizes cited reports OpenCode #64632,
  OpenCode #54577, Gemini CLI #31004, Gemini CLI #29654, Cline #14367, Cline #15023;
  replacement undo tools (`turnback`, `agent-ctrlz`, `savestate`), darce.dev's agent
  undo comparison, and PruneFS/Crab were reviewed as adjacent work. Candidate bugs are
  not maintainer-confirmed and no upstream issues/PRs were filed. Bounded search, not
  exhaustive novelty proof.
- **Agent caveats:** Gemini `/restore` schedules a follow-up tool call on 0.74.1; the
  driver waits for it and excludes the undone turn's touched paths from loss
  accounting. Cline multi-turn scenarios use fresh sessions per turn because one-shot
  JSON mode does not support `--id` resume. `cline-15023` did not reproduce in this
  Linux scenario. Details in [`docs/methodology.md`](docs/methodology.md).
- **Scan scope:** static scan predicts two hazards (ignore-exposure of existing
  untracked paths; post-checkpoint untracked paths subject to clean/stash rewind) and
  does not model snapshot pruning, missing checkpoints, or deleted files absent from
  the worktree.
- **Snapshot/bounds:** pinned versions on one Linux x86-64 host; 120 scenarios; no
  GPUs, model weights, external APIs, or persistent daemons. Reports were generated
  from real runs; absolute project paths were stripped from checked-in evidence.

## Development

```bash
uv sync --locked
uv run ruff check .
uv run pytest tests/unit            # offline unit tests
experiments/setup_runtime.sh        # one-time pinned runtime download
uv run pytest tests/live -m live    # real CLIs under bwrap no-network
uv build

# Regenerate all evidence (long; ~8 min sequential worker runs, low memory)
uv run python experiments/run_experiments.py --workers-per-agent 2
uv run python experiments/check_gate.py
uv run python experiments/check_gate.py --check
```

`run_experiments.py` performs two full 120-scenario runs, a SIGKILLed/resumed run, the
six-report reproduction, the 20-repo scan evaluation, source-integrity hashing,
hazard-matrix generation and gate evaluation. `check_gate.py` recomputes every
criterion and normalized hash from the checked-in reports.

## Repository layout

```text
src/undoproof/
  cli.py          `undoproof run|scan|repro`
  runner.py       ledgered workers, bwrap isolation, normalized report hashing
  agents/         real drivers: OpenCode v2/v1, Gemini PTY, Cline headless/core
  scenarios.py    120 scenarios (60 controls + 60 hazards)
  scan.py         static hazard prediction (ignore-exposure, untracked rewind)
  scan_eval.py    20 held-out scan evaluation repos
  repro.py        six cited-report reproductions
  mock_model.py   loopback scripted OpenAI/Gemini mock server
  fixtures.py     disposable git repo creation
experiments/      run_experiments, run_scan_eval, build_hazard_matrix, check_gate,
                  setup_runtime.sh
reports/          environment, run_a, run_b, run_resume, reproducibility, repro,
                  scan_eval, source_integrity, hazard_matrix.{json,md}, gate.json
tests/            unit tests + live tests (real pinned CLIs)
docs/methodology.md
```

## License

Apache-2.0. See [LICENSE](LICENSE).
