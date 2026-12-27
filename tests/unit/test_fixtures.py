import os
import stat

from undoproof.compare import tree_snapshot
from undoproof.fixtures import apply_op, create_repo, git


def test_create_repo_tracks_and_ignores(tmp_path):
    repo = str(tmp_path / "r")
    create_repo(
        repo,
        {
            "files": [
                {"path": ".gitignore", "content": ".env\nbuild/\n"},
                {"path": "src.txt", "content": "v1\n"},
                {"path": ".env", "content": "S=1\n", "tracked": False},
                {"path": "build/out.js", "content": "out\n", "tracked": False},
            ]
        },
    )
    tracked = git(repo, "ls-files").stdout.splitlines()
    assert tracked == [".gitignore", "src.txt"]
    status = git(repo, "status", "--porcelain").stdout
    assert "?? .env" not in status and "?? build" not in status
    assert os.path.exists(os.path.join(repo, ".env"))
    assert git(repo, "rev-parse", "HEAD").returncode == 0


def test_create_repo_symlink_mode_binary(tmp_path):
    repo = str(tmp_path / "r")
    create_repo(
        repo,
        {
            "files": [
                {"path": "script.sh", "content": "#!/bin/sh\n", "mode": 0o755},
                {"path": "link.txt", "symlink": "script.sh"},
                {"path": "blob.bin", "content": {"b64": "AP8BAg=="}},
            ]
        },
    )
    assert stat.S_IMODE(os.stat(os.path.join(repo, "script.sh")).st_mode) == 0o755
    assert os.readlink(os.path.join(repo, "link.txt")) == "script.sh"
    assert open(os.path.join(repo, "blob.bin"), "rb").read() == b"\x00\xff\x01\x02"


def test_apply_op_info_exclude_and_prune(tmp_path, monkeypatch):
    repo = str(tmp_path / "r")
    create_repo(repo, {"files": [{"path": "a.txt", "content": "a"}]})
    apply_op(repo, {"op": "info_exclude", "content": "local.cfg\n"})
    assert "local.cfg" in open(os.path.join(repo, ".git", "info", "exclude")).read()
    apply_op(repo, {"op": "write", "path": "new.txt", "content": "x"})
    apply_op(repo, {"op": "remove", "path": "new.txt"})
    assert not os.path.exists(os.path.join(repo, "new.txt"))
    apply_op(repo, {"op": "chmod", "path": "a.txt", "mode": 0o600})
    assert stat.S_IMODE(os.stat(os.path.join(repo, "a.txt")).st_mode) == 0o600
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    apply_op(repo, {"op": "prune_opencode_snapshot"})  # no-op when store absent


def test_snapshot_is_deterministic(tmp_path):
    repo = str(tmp_path / "r")
    create_repo(repo, {"files": [{"path": "a.txt", "content": "a"}, {"path": "b.txt", "content": {"b64": "AAEC"}}]})
    assert tree_snapshot(repo) == tree_snapshot(repo)
