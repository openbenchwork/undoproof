# Changelog

## v0.1.0

- Initial release: real offline drivers for OpenCode v2 (HTTP API), Gemini CLI (PTY terminal automation), Cline CLI (headless CLI + core session.restore), and OpenCode v1 (HTTP API) for historical repro.
- `undoproof run`: SQLite-ledgered, restart-safe scenario runner in a `bwrap --unshare-net` no-network namespace with scripted local mock model; 120 scenarios (40 per agent; 60 controls + 60 hazards); content/mode/symlink/existence comparison around real undo.
- `undoproof scan <repo>`: static hazard prediction for ignore-exposure and untracked clean/stash rewind hazards, evaluated on 20 held-out repos.
- `undoproof repro --all`: six cited OpenCode/Gemini/Cline undo-loss reports on pinned real versions.
- Checked-in reports: normalized-hash reproducibility (two full runs + SIGKILL/resume), source integrity hashes, hazard matrix, and automated pre-registered gate (`experiments/check_gate.py`).
- Tests: offline unit tests + live pinned-CLI tests; CI offline and live no-network jobs.
