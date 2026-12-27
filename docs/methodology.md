# Methodology

## What is measured

`undoproof` executes real coding-agent CLIs against a deterministic scripted local mock model and then invokes each agent's real undo/restore/rewind entry point on a fresh disposable git repository. It snapshots the repository immediately before undo and after undo, comparing every path's existence, type, content (SHA-256), file mode, and symlink target. Paths present before undo and absent after undo are reported as lost unless they are paths the undone turn itself was expected to modify/remove.

## Agents and pinned versions

| Agent | Version | Driver | Real undo path |
|---|---|---|---|
| OpenCode | v2.6.7 (linux-x64) | `opencode serve` HTTP API | `POST /api/session/:id/revert/stage` |
| OpenCode (historical) | v1.19.6 | `opencode serve` HTTP API | `POST /session/:id/revert` |
| Gemini CLI | 0.74.1 (also 0.62.0 for repro) | interactive TUI over PTY | `/restore <checkpoint>` (shadow git + `git restore --source <hash> .` + `git clean -fd`) |
| Cline CLI | 3.0.77 (also 3.0.49 for repro) | headless `cline --json` + `@cline/core` `Core.restore` | real Cline core `restoreSession` workspace path (same path as TUI `/undo`) |

Model calls are served by a Python `ScriptedMockServer` on `127.0.0.1` in the OpenAI Chat Completions and Gemini REST wire formats. No paid APIs, API keys, or model weights are used.

## No-network namespace

Every worker subprocess is launched under:

`bwrap --unshare-net --unshare-pid --die-with-parent --dev-bind / / --proc /proc --bind <tmp> /tmp nice -n 19 python -m undoproof.worker ...`

A worker probe records interfaces (only `lo`), loopback bind, and an attempted outbound TCP connect to `1.1.1.1:80` (must fail with `Network is unreachable` / blocked). Results are in `reports/run_a.json` (`network_isolation.worker_probes`, `agents[].external_network_blocked`).

## Scenarios and controls

- 40 scenarios per agent = 20 controls + 20 hazard probes (`src/undoproof/scenarios.py`), 120 total.
- Controls edit one tracked file and declare every other path protected; any disappearance or corruption of protected paths would count as a false loss report. All controls are expected to undo cleanly.
- Hazard probes cover `.gitignore` unignore edits, nested/wildcard ignore rules, ignored-file edits, uncommitted `.gitignore` changes, post-checkpoint untracked files, untracked file edits, binary/symlink/executable files, two-turn undo, and `.git/info/exclude`.
- `completed` means the real agent ran the scripted turn and the real undo attempted and returned an observed outcome (restore errors are recorded with `undo_ok=false`, not hidden as driver failures). Driver exceptions/timeouts count as not completed.

## Gemini `/restore` caveat

On Gemini CLI 0.74.1 the `/restore` slash command returns `{type: 'tool', ...}` which schedules the original edit tool again after restoring the checkpoint (observed in runs; source `restoreCommand.ts` + `useGeminiStream.ts` `schedule_tool`). The driver waits for that deterministic follow-up to settle before snapshotting and excludes the undone turn's touched paths from loss accounting, so control verdicts measure unintended damage rather than the re-applied edit.

## Cline driver caveat

Cline CLI one-shot JSON mode does not support `--id` resume with a prompt (it switches to interactive chat), so multi-turn scenarios run each turn in a fresh Cline session; undo of the last turn restores that turn's checkpoint. Workspace restore is invoked through `@cline/core` `ClineCore.restore({restore:{messages:false,workspace:true}})`, the same workspace path used by the CLI TUI's `/undo` (which additionally restores messages).

## Scan evaluation

`scan_repo` is read-only and predicts two statically visible hazard classes: (1) existing untracked paths ignored under HEAD `.gitignore` rules but unignored in the worktree (ignore-exposure, OpenCode/Cline), and (2) existing untracked non-ignored paths not ignored at HEAD (new-untracked clean/stash rewind, Gemini/Cline). `experiments/run_scan_eval.py` builds 20 held-out repos (different names/patterns from the main suite), runs `scan_repo` on the real pre-undo repo state inside the worker, performs the real undo, and labels the observed lost files. Precision/recall are computed from those labels (no hardcoded predictions). Limitations: snapshot pruning, missing checkpoints, and deleted files absent from the worktree are not predicted; untracked prediction is conservative because checkpoint membership is agent-internal state.

## Reproducibility and ledger

The runner commits each finished scenario to SQLite (`.runtime/ledgers/`). `experiments/run_experiments.py` runs two independent full runs and a third run that is SIGKILLed after at least 24 ledger commits and resumed with the same ledger. Normalized report hashes (computed over deterministic per-scenario fields only, with volatile runtime data such as RSS, worker ids, session ids and checkpoint timestamp prefixes stripped while preserving checkpoint labels) must match across all three. Checked-in reports have the project-root absolute path prefix removed from stored path strings.

## Checked-in evidence

`reports/` was generated by `experiments/run_experiments.py` against the pinned
runtimes on this Linux x86-64 host. The raw cases include runtime-specific values
(RSS, session/message ids, timestamps); S5 compares `normalized_hash` over semantic
per-scenario fields and recomputes it from cases in `experiments/check_gate.py`.
Absolute project-root prefixes in stored report paths were rewritten to relative paths
without changing scenario outcomes; normalized hashes and `gate.json` inputs were
recomputed after that cleanup.

## Source integrity

The experiment script hashes canonical fixture source repos, reference clones under `.runtime/src`, and the serialized scenario suite specs before and after all runs (`reports/source_integrity.json`). Scenario work always happens in fresh disposable repos under `.runtime/tmp`.
