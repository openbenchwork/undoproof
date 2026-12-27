# undoproof — pre-registered gate

Copied verbatim from `proposals/batch-08-selected.md` (batch 08, project 71,
undoproof) before any implementation. Criteria are not weakened.

## Section (verbatim)

### undoproof
- S1: >=2 agents complete >=40 scenarios each with no external network (`agents[].completed` in no-network namespace).
- S2: >=3 of 6 cited OpenCode/Gemini/Cline undo-loss reports reproduce across >=2 agents.
- S3: <=2% false loss reports on >=50 controls.
- S4: `scan` >=95% precision and recall against real undo on 20 held-out repos.
- S5: two full runs match; one killed-and-resumed run gives same normalized report hash.
- Kill: <2 agents drivable offline; <2 reports reproduce; scan recall <80%; any source repo hash changes.
- Scripted local mock model only; disposable copies; no paid APIs/secrets.

## Automated check

`uv run python experiments/check_gate.py` reads the checked-in reports produced
by real runs (or regenerates them via the bounded experiment scripts it calls)
and writes `reports/gate.json` with per-criterion observed values, kill-criteria
status, `all_success_passed`, `kill_triggered` and `gate_passed`.

| ID | Success criterion | Threshold | Check |
|---|---|---|---|
| S1 | >=2 agents complete >=40 scenarios each with no external network (`agents[].completed` in no-network namespace) | >=2 agents, each `completed >= 40`, network namespace configured with no external interface | `experiments/check_gate.py` over `reports/run_a.json` (`agents`) |
| S2 | >=3 of 6 cited OpenCode/Gemini/Cline undo-loss reports reproduce across >=2 agents | >=3 reports, >=2 distinct agents | `undoproof repro --all` → `reports/repro.json` |
| S3 | <=2% false loss reports on >=50 controls | <=0.02 false-positive rate, >=50 controls | `reports/run_a.json` (`controls`) |
| S4 | `scan` >=95% precision and recall against real undo on 20 held-out repos | precision >=0.95 and recall >=0.95 on 20 repos | `reports/scan_eval.json` |
| S5 | two full runs match; one killed-and-resumed run gives same normalized report hash | 3 equal normalized report hashes (or resumed == uninterrupted) | `reports/reproducibility.json` |

| ID | Kill criterion | Trigger | Check |
|---|---|---|---|
| K1 | <2 agents can be driven offline | fewer than 2 agents complete >=1 real undo scenario with no external network | `reports/run_a.json` |
| K2 | <2 reports reproduce | fewer than 2 of 6 cited reports reproduce | `reports/repro.json` |
| K3 | `scan` recall <80% | recall < 0.80 on held-out repos | `reports/scan_eval.json` |
| K4 | any source repo's hash changes | before/after source fixture tree hash differs, or a source repo's HEAD/status changes | `reports/source_integrity.json`, `reports/run_a.json` |

## Decision

- If `reports/gate.json` has `gate_passed == true` and `kill_triggered == false`:
  create public repo `openbenchwork/undoproof`, push, CI green, tag/release
  `v0.1.0`.
- Otherwise: do NOT create/push a repo, tag or release; report NOT RELEASED with
  the observed criteria.

## Post-release (not gate criteria)

Distribution, a GitHub Action, a per-version results page, and a short paper on
undo semantics.
