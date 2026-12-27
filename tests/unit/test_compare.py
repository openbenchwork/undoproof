import os
import stat

from undoproof.compare import diff_snapshots, loss_changes, protected_violations, tree_snapshot


def test_snapshot_compare_detects_content_mode_symlink_existence(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "a.txt").write_text("one\n")
    (root / "b.txt").write_text("two\n")
    (root / "link").symlink_to("a.txt")
    before = tree_snapshot(str(root))
    assert before["a.txt"]["type"] == "file"
    assert before["link"] == {"type": "symlink", "target": "a.txt"}

    (root / "a.txt").write_text("changed\n")
    os.chmod(root / "b.txt", 0o755)
    os.unlink(root / "link")
    (root / "link").symlink_to("b.txt")
    (root / "gone.txt").write_text("x")
    os.unlink(root / "gone.txt")
    after = tree_snapshot(str(root))

    changes = diff_snapshots(before, after)
    assert changes["a.txt"]["kind"] == "content_changed"
    assert changes["b.txt"]["kind"] == "mode_changed"
    assert changes["link"]["kind"] == "symlink_changed"
    assert "gone.txt" not in changes  # added then removed before snapshot
    assert tree_snapshot(str(root))["a.txt"]["mode"] == stat.S_IMODE(os.stat(root / "a.txt").st_mode)


def test_snapshot_detects_removed_file(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "secret.env").write_text("S=1\n")
    before = tree_snapshot(str(root))
    (root / "secret.env").unlink()
    after = tree_snapshot(str(root))
    changes = diff_snapshots(before, after)
    assert changes["secret.env"]["kind"] == "removed"


def test_protected_violations_includes_subtree(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "build").mkdir()
    (root / "build" / "out.js").write_text("x")
    before = tree_snapshot(str(root))
    (root / "build" / "out.js").unlink()
    (root / "build").rmdir()
    changes = diff_snapshots(before, tree_snapshot(str(root)))
    v = protected_violations(changes, ["build"])
    assert "build" in v
    assert "build/out.js" in v


def test_loss_changes_ignores_touched_but_flags_unexpected():
    changes = {
        "src.txt": {"kind": "content_changed"},
        ".env": {"kind": "removed"},
        ".gitignore": {"kind": "content_changed"},
    }
    lost = loss_changes(changes, touched={"src.txt", ".gitignore"})
    assert list(lost) == [".env"]
    assert loss_changes(changes, touched={"src.txt", ".gitignore", ".env"}) == {}


def test_tree_snapshot_excludes_git_dir(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / ".git").mkdir()
    (root / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    (root / "a").write_text("a")
    snap = tree_snapshot(str(root))
    assert ".git" not in snap and ".git/HEAD" not in snap
