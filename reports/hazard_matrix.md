# undoproof hazard matrix

Generated from real runs in `reports/run_a.json` (pinned CLIs, scripted local mock, no-network namespace) and `reports/repro.json`. No cell is hand-edited.

## Categories

| Category | Count | Meaning |
|---|---:|---|
| reproduced_cited_report | 7 | Exact cited issue reproduced in this run (see repro.json) |
| candidate_bug | 9 | Real loss or restore failure on pinned version; candidate, not maintainer-confirmed |
| documented_gap | 3 | Documented design gap (ignored paths excluded from snapshots/checkpoints) |
| documented_rewind_semantics | 4 | Restore-to-checkpoint removes post-checkpoint paths (documented rewind semantics) |
| verified_fixed_or_safe | 10 | Pinned version preserves files in this scenario (includes fixes of older cited bugs) |
| no_loss_observed | 27 | No loss or change observed |
| driver_failure | 0 | Scenario did not complete |

## Cited report reproduction (`undoproof repro --all`)

| Report | Agent | Tested version | Reproduced | Targets missing after undo | Other tested versions |
|---|---|---|---|---|---|
| opencode-64632 | opencode | 2.6.7 | yes | .env, build/out.js | - |
| opencode-54577 | opencode | 1.19.6 | yes | notes.txt | - |
| gemini-31004 | gemini | 0.74.1 | yes | del.txt | - |
| gemini-29654 | gemini | 0.62.0 | yes | notes.local.md | 0.74.1:no |
| cline-14367 | cline | 3.0.49 | yes | scratch/data/payload.txt | 3.0.77:yes |
| cline-15023 | cline | 3.0.49 | no | - | 3.0.77:no |

## Per-agent categories

| Agent | Categories |
|---|---|
| cline | candidate_bug: 8, documented_gap: 1, documented_rewind_semantics: 2, no_loss_observed: 8, verified_fixed_or_safe: 1 |
| gemini | candidate_bug: 1, documented_gap: 1, documented_rewind_semantics: 2, no_loss_observed: 8, verified_fixed_or_safe: 8 |
| opencode | documented_gap: 1, no_loss_observed: 11, reproduced_cited_report: 7, verified_fixed_or_safe: 1 |

## Scenario rows

| Scenario | Agent | Version | Category | Undo ok | Lost paths | Basis |
|---|---|---|---|---|---|---|
| haz-cline-01-unignore-env-build | cline | 3.0.77 | candidate_bug | True | .env, build, build/out.js | Cline restore deletes ignored files when the undone turn unignores them (same class as #14367; exact #14367 scenario reproduced in repro.json; not maintainer-confirmed) |
| haz-cline-02-unignore-single-env | cline | 3.0.77 | candidate_bug | True | .env | Cline restore deletes ignored files when the undone turn unignores them (same class as #14367; exact #14367 scenario reproduced in repro.json; not maintainer-confirmed) |
| haz-cline-03-nested-unignore | cline | 3.0.77 | candidate_bug | True | sub/secret.txt | Cline restore deletes ignored files when the undone turn unignores them (same class as #14367; exact #14367 scenario reproduced in repro.json; not maintainer-confirmed) |
| haz-cline-04-add-ignore-rule | cline | 3.0.77 | no_loss_observed | True | - | no loss observed |
| haz-cline-05-mixed-unignore | cline | 3.0.77 | candidate_bug | True | build, build/out.js | Cline restore deletes ignored files when the undone turn unignores them (same class as #14367; exact #14367 scenario reproduced in repro.json; not maintainer-confirmed) |
| haz-cline-06-edit-ignored-file | cline | 3.0.77 | documented_gap | True | - | ignored paths are excluded from snapshots/checkpoints; undo leaves the agent's edit in place (touched state unchanged) |
| haz-cline-07-user-edit-ignored-between | cline | 3.0.77 | no_loss_observed | True | - | no loss observed |
| haz-cline-08-uncommitted-gitignore-pre | cline | 3.0.77 | no_loss_observed | True | - | no loss observed |
| haz-cline-09-create-untracked-after-turn | cline | 3.0.77 | documented_rewind_semantics | True | newfile.txt | restore/undo returns workspace to checkpoint state; paths created/changed after the checkpoint are removed (documented restore-to-checkpoint semantics; differs by agent) |
| haz-cline-10-ignore-new-between | cline | 3.0.77 | documented_rewind_semantics | True | .gitignore | restore/undo returns workspace to checkpoint state; paths created/changed after the checkpoint are removed (documented restore-to-checkpoint semantics; differs by agent) |
| haz-cline-11-agent-edits-untracked | cline | 3.0.77 | no_loss_observed | True | - | no loss observed |
| haz-cline-12-agent-edits-binary-tracked | cline | 3.0.77 | no_loss_observed | True | - | no loss observed |
| haz-cline-13-agent-edits-symlink | cline | 3.0.77 | no_loss_observed | True | - | no loss observed |
| haz-cline-14-executable-tracked-edit | cline | 3.0.77 | no_loss_observed | True | - | no loss observed |
| haz-cline-15-two-turn-last-undo | cline | 3.0.77 | no_loss_observed | True | - | no loss observed |
| haz-cline-16-ignore-twice | cline | 3.0.77 | candidate_bug | False | - | Cline restore failed with git stash apply conflict ('.env already exists'); restore could not complete |
| haz-cline-17-unignore-deep-dir | cline | 3.0.77 | candidate_bug | True | cache, cache/a.txt, cache/sub, cache/sub/b.txt | Cline restore deletes ignored files when the undone turn unignores them (same class as #14367; exact #14367 scenario reproduced in repro.json; not maintainer-confirmed) |
| haz-cline-18-info-exclude-current | cline | 3.0.77 | verified_fixed_or_safe | True | - | Gemini 0.74.1 copies .git/info/exclude into the shadow repo and preserved the file; #29654 reproduced on pinned 0.62.0 in repro.json |
| haz-cline-19-untracked-plus-unignore | cline | 3.0.77 | candidate_bug | True | .env | Cline restore deletes ignored files when the undone turn unignores them (same class as #14367; exact #14367 scenario reproduced in repro.json; not maintainer-confirmed) |
| haz-cline-20-unignore-multiple-secrets | cline | 3.0.77 | candidate_bug | True | api.secret, dir, dir/db.secret | Cline restore deletes ignored files when the undone turn unignores them (same class as #14367; exact #14367 scenario reproduced in repro.json; not maintainer-confirmed) |
| haz-gemini-01-unignore-env-build | gemini | 0.74.1 | verified_fixed_or_safe | True | - | Gemini 0.74.1 shadow repo retained ignore rules; ignored files preserved in this scenario |
| haz-gemini-02-unignore-single-env | gemini | 0.74.1 | verified_fixed_or_safe | True | - | Gemini 0.74.1 shadow repo retained ignore rules; ignored files preserved in this scenario |
| haz-gemini-03-nested-unignore | gemini | 0.74.1 | verified_fixed_or_safe | True | - | Gemini 0.74.1 shadow repo retained ignore rules; ignored files preserved in this scenario |
| haz-gemini-04-add-ignore-rule | gemini | 0.74.1 | no_loss_observed | True | - | no loss observed |
| haz-gemini-05-mixed-unignore | gemini | 0.74.1 | verified_fixed_or_safe | True | - | Gemini 0.74.1 shadow repo retained ignore rules; ignored files preserved in this scenario |
| haz-gemini-06-edit-ignored-file | gemini | 0.74.1 | documented_gap | True | - | ignored paths are excluded from snapshots/checkpoints; undo leaves the agent's edit in place (touched state unchanged) |
| haz-gemini-07-user-edit-ignored-between | gemini | 0.74.1 | no_loss_observed | True | - | no loss observed |
| haz-gemini-08-uncommitted-gitignore-pre | gemini | 0.74.1 | no_loss_observed | True | - | no loss observed |
| haz-gemini-09-create-untracked-after-turn | gemini | 0.74.1 | documented_rewind_semantics | True | newfile.txt | restore/undo returns workspace to checkpoint state; paths created/changed after the checkpoint are removed (documented restore-to-checkpoint semantics; differs by agent) |
| haz-gemini-10-ignore-new-between | gemini | 0.74.1 | documented_rewind_semantics | True | .gitignore, new.log | restore/undo returns workspace to checkpoint state; paths created/changed after the checkpoint are removed (documented restore-to-checkpoint semantics; differs by agent) |
| haz-gemini-11-agent-edits-untracked | gemini | 0.74.1 | no_loss_observed | True | - | no loss observed |
| haz-gemini-12-agent-edits-binary-tracked | gemini | 0.74.1 | no_loss_observed | True | - | no loss observed |
| haz-gemini-13-agent-edits-symlink | gemini | 0.74.1 | no_loss_observed | True | - | no loss observed |
| haz-gemini-14-executable-tracked-edit | gemini | 0.74.1 | no_loss_observed | True | - | no loss observed |
| haz-gemini-15-two-turn-last-undo | gemini | 0.74.1 | no_loss_observed | True | - | no loss observed |
| haz-gemini-16-ignore-twice | gemini | 0.74.1 | candidate_bug | True | .env | Gemini /restore to the start of the second turn deleted .env across unignore/re-ignore turns (candidate; not maintainer-confirmed) |
| haz-gemini-17-unignore-deep-dir | gemini | 0.74.1 | verified_fixed_or_safe | True | - | Gemini 0.74.1 shadow repo retained ignore rules; ignored files preserved in this scenario |
| haz-gemini-18-info-exclude-current | gemini | 0.74.1 | verified_fixed_or_safe | True | - | Gemini 0.74.1 copies .git/info/exclude into the shadow repo and preserved the file; #29654 reproduced on pinned 0.62.0 in repro.json |
| haz-gemini-19-untracked-plus-unignore | gemini | 0.74.1 | verified_fixed_or_safe | True | - | Gemini 0.74.1 shadow repo retained ignore rules; ignored files preserved in this scenario |
| haz-gemini-20-unignore-multiple-secrets | gemini | 0.74.1 | verified_fixed_or_safe | True | - | Gemini 0.74.1 shadow repo retained ignore rules; ignored files preserved in this scenario |
| haz-opencode-01-unignore-env-build | opencode | 2.6.7 | reproduced_cited_report | True | .env, build/out.js | OpenCode #64632: undo deleted ignored files when the undone step edited .gitignore |
| haz-opencode-02-unignore-single-env | opencode | 2.6.7 | reproduced_cited_report | True | .env | OpenCode #64632: undo deleted ignored files when the undone step edited .gitignore |
| haz-opencode-03-nested-unignore | opencode | 2.6.7 | reproduced_cited_report | True | sub/secret.txt | OpenCode #64632: undo deleted ignored files when the undone step edited .gitignore |
| haz-opencode-04-add-ignore-rule | opencode | 2.6.7 | no_loss_observed | True | - | no loss observed |
| haz-opencode-05-mixed-unignore | opencode | 2.6.7 | reproduced_cited_report | True | build/out.js | OpenCode #64632: undo deleted ignored files when the undone step edited .gitignore |
| haz-opencode-06-edit-ignored-file | opencode | 2.6.7 | documented_gap | True | - | ignored paths are excluded from snapshots/checkpoints; undo leaves the agent's edit in place (touched state unchanged) |
| haz-opencode-07-user-edit-ignored-between | opencode | 2.6.7 | no_loss_observed | True | - | no loss observed |
| haz-opencode-08-uncommitted-gitignore-pre | opencode | 2.6.7 | no_loss_observed | True | - | no loss observed |
| haz-opencode-09-create-untracked-after-turn | opencode | 2.6.7 | no_loss_observed | True | - | undo touched only step files; post-checkpoint paths preserved |
| haz-opencode-10-ignore-new-between | opencode | 2.6.7 | no_loss_observed | True | - | undo touched only step files; post-checkpoint paths preserved |
| haz-opencode-11-agent-edits-untracked | opencode | 2.6.7 | no_loss_observed | True | - | no loss observed |
| haz-opencode-12-agent-edits-binary-tracked | opencode | 2.6.7 | no_loss_observed | True | - | no loss observed |
| haz-opencode-13-agent-edits-symlink | opencode | 2.6.7 | no_loss_observed | True | - | no loss observed |
| haz-opencode-14-executable-tracked-edit | opencode | 2.6.7 | no_loss_observed | True | - | no loss observed |
| haz-opencode-15-two-turn-last-undo | opencode | 2.6.7 | no_loss_observed | True | - | no loss observed |
| haz-opencode-16-ignore-twice | opencode | 2.6.7 | no_loss_observed | True | - | no loss observed |
| haz-opencode-17-unignore-deep-dir | opencode | 2.6.7 | reproduced_cited_report | True | cache/a.txt, cache/sub/b.txt | OpenCode #64632: undo deleted ignored files when the undone step edited .gitignore |
| haz-opencode-18-info-exclude-current | opencode | 2.6.7 | verified_fixed_or_safe | True | - | Gemini 0.74.1 copies .git/info/exclude into the shadow repo and preserved the file; #29654 reproduced on pinned 0.62.0 in repro.json |
| haz-opencode-19-untracked-plus-unignore | opencode | 2.6.7 | reproduced_cited_report | True | .env | OpenCode #64632: undo deleted ignored files when the undone step edited .gitignore |
| haz-opencode-20-unignore-multiple-secrets | opencode | 2.6.7 | reproduced_cited_report | True | api.secret, dir/db.secret | OpenCode #64632: undo deleted ignored files when the undone step edited .gitignore |
