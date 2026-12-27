"""undoproof: test which files coding-agent undo/restore/rewind destroys."""

__version__ = "0.1.0"

CITED_REPORTS = [
    {
        "id": "opencode-64632",
        "agent": "opencode",
        "repo": "anomalyco/opencode",
        "issue": 64632,
        "title": "Undo deletes ignored files (.env, build/) when the undone step edited .gitignore",
        "cited_version": "2.2.7 (dev)",
        "url": "https://github.com/anomalyco/opencode/issues/64632",
    },
    {
        "id": "opencode-54577",
        "agent": "opencode",
        "repo": "anomalyco/opencode",
        "issue": 54577,
        "title": "Reverting a message deletes its files once the snapshot is pruned (v1)",
        "cited_version": "1.19.0",
        "url": "https://github.com/anomalyco/opencode/issues/54577",
    },
    {
        "id": "gemini-31004",
        "agent": "gemini",
        "repo": "google-gemini/gemini-cli",
        "issue": 31004,
        "title": "Checkpoint restore deletes files it just resurrected (deleted/renamed since snapshot)",
        "cited_version": "main",
        "url": "https://github.com/google-gemini/gemini-cli/issues/31004",
    },
    {
        "id": "gemini-29654",
        "agent": "gemini",
        "repo": "google-gemini/gemini-cli",
        "issue": 29654,
        "title": "/restore deletes or reverts files excluded via .git/info/exclude or core.excludesFile",
        "cited_version": "0.62.0",
        "url": "https://github.com/google-gemini/gemini-cli/issues/29654",
    },
    {
        "id": "cline-14367",
        "agent": "cline",
        "repo": "cline/cline",
        "issue": 14367,
        "title": "Checkpoint restore reverts uncommitted .gitignore before git clean -fd, deleting untracked files",
        "cited_version": "Desktop 0.0.32 / Core SDK 3.33.x",
        "url": "https://github.com/cline/cline/issues/14367",
    },
    {
        "id": "cline-15023",
        "agent": "cline",
        "repo": "cline/cline",
        "issue": 15023,
        "title": "session.restore permanently deletes gitignored folders",
        "cited_version": "CLI 3.0.49",
        "url": "https://github.com/cline/cline/issues/15023",
    },
]
