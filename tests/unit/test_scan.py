import json
import os

from undoproof.compare import tree_snapshot
from undoproof.fixtures import create_repo
from undoproof.scan import scan_repo


def _repo(tmp_path, files, info_exclude=None):
    repo = str(tmp_path / "repo")
    gitignore = {"path": ".gitignore", "content": "", "tracked": True}
    if files and files[0]["path"] == ".gitignore":
        gitignore = files[0]
    setup = {"files": files + [gitignore]}
    # de-duplicate .gitignore if provided
    seen = {}
    for f in setup["files"]:
        seen[f["path"]] = f
    setup["files"] = list(seen.values())
    setup["info_exclude"] = info_exclude
    create_repo(repo, setup)
    return repo


def test_scan_opencode_flags_ignore_exposure(tmp_path):
    repo = _repo(
        tmp_path,
        [
            {"path": ".gitignore", "content": ".env\nbuild/\n", "tracked": True},
            {"path": "notes.txt", "content": "notes\n"},
            {"path": ".env", "content": "S=1\n", "tracked": False},
            {"path": "build/out.js", "content": "out\n", "tracked": False},
        ],
    )
    # Agent-style .gitignore edit in worktree (not committed)
    open(os.path.join(repo, ".gitignore"), "w").write("")
    res = scan_repo(repo, agent="opencode")
    assert res["risky_paths"] == [".env", "build/out.js"]
    assert all("unignored" in r[0] for r in res["reasons"].values())


def test_scan_gemini_does_not_flag_ignore_exposure_but_flags_new_untracked(tmp_path):
    repo = _repo(
        tmp_path,
        [
            {"path": ".gitignore", "content": ".env\n", "tracked": True},
            {"path": "notes.txt", "content": "notes\n"},
            {"path": ".env", "content": "S=1\n", "tracked": False},
        ],
    )
    open(os.path.join(repo, ".gitignore"), "w").write("")
    res = scan_repo(repo, agent="gemini")
    assert ".env" not in res["risky_paths"]  # was ignored at HEAD (Gemini shadow ignore copy)
    open(os.path.join(repo, "fresh.txt"), "w").write("new\n")
    res2 = scan_repo(repo, agent="gemini")
    assert "fresh.txt" in res2["risky_paths"]


def test_scan_cline_flags_both_classes_and_respects_descriptor(tmp_path):
    repo = _repo(
        tmp_path,
        [
            {"path": ".gitignore", "content": ".env\n", "tracked": True},
            {"path": "src.txt", "content": "v1\n"},
            {"path": ".env", "content": "S=1\n", "tracked": False},
            {"path": "draft.txt", "content": "d\n", "tracked": False},
        ],
    )
    open(os.path.join(repo, ".undoproof.json"), "w").write(json.dumps({"agent": "cline"}))
    open(os.path.join(repo, ".gitignore"), "w").write("")
    res = scan_repo(repo)
    assert res["agent"] == "cline"
    assert ".env" in res["risky_paths"]  # ignore exposure
    assert "draft.txt" in res["risky_paths"]  # untracked clean/stash rewind


def test_scan_does_not_write_to_repo(tmp_path):
    repo = _repo(
        tmp_path,
        [
            {"path": ".gitignore", "content": ".env\n", "tracked": True},
            {"path": "src.txt", "content": "v1\n"},
            {"path": ".env", "content": "S=1\n", "tracked": False},
        ],
    )
    open(os.path.join(repo, ".gitignore"), "w").write("")
    before = tree_snapshot(repo)
    scan_repo(repo, agent="opencode")
    after = tree_snapshot(repo)
    assert before == after


def test_scan_non_git_repo_empty(tmp_path):
    d = tmp_path / "plain"
    d.mkdir()
    (d / "a.txt").write_text("a")
    res = scan_repo(str(d), agent="opencode")
    assert res["risky_paths"] == []
