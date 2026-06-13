"""
Tests for sz.cli.
"""

import os
from pathlib import Path

import pytest
from typer.testing import CliRunner

from sz.cli import app

runner = CliRunner()


@pytest.fixture(autouse=True)
def isolate_cache(tmp_path_factory, monkeypatch):
    """
    Point the cache database at a throwaway location outside any scanned tree.

    Parameters
    ----------
    tmp_path_factory : pytest.TempPathFactory
        Factory for a temp dir separate from the per-test ``tmp_path``.
    monkeypatch : pytest.MonkeyPatch
        Used to set the cache-path environment override.
    """
    db = tmp_path_factory.mktemp("sz-cache") / "cache.db"
    monkeypatch.setenv("SZ_CACHE_DB", str(db))


def write(path: Path, size: int) -> None:
    """
    Write a file of exactly ``size`` bytes.

    Parameters
    ----------
    path : Path
        File to create.
    size : int
        Number of bytes to write.
    """
    path.write_bytes(b"x" * size)


def populate(root: Path) -> None:
    """
    Create a small fixture tree for CLI tests.

    Parameters
    ----------
    root : Path
        Directory to populate.
    """
    write(root / "main.py", 100)
    write(root / "notes.txt", 200)
    sub = root / "pkg"
    sub.mkdir()
    write(sub / "mod.py", 300)


def build_venvs(root: Path) -> None:
    """
    Create two projects, each with a populated .venv directory.

    Parameters
    ----------
    root : Path
        Directory to populate.
    """
    for project in ("alpha", "beta"):
        venv = root / project / ".venv"
        venv.mkdir(parents=True)
        write(venv / "big.bin", 1_000_000)


def test_help_exits_cleanly():
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "explore where disk space" in result.output


def test_flat_listing(tmp_path):
    populate(tmp_path)
    result = runner.invoke(app, [str(tmp_path)])
    assert result.exit_code == 0
    assert "main.py" in result.output
    assert "pkg" in result.output


def test_name_search_lists_matching_dirs_with_full_size(tmp_path):
    build_venvs(tmp_path)
    result = runner.invoke(app, [str(tmp_path), "--type", "dir", "--name", r"^\.venv$"])
    assert result.exit_code == 0
    # Both .venv directories are found, shown by path.
    assert "alpha/.venv" in result.output
    assert "beta/.venv" in result.output
    # Regression: the size reflects the full .venv contents (~1 MB), not a single
    # 4 KiB block. The byte total formats to a MiB-scale figure.
    assert "MiB" in result.output
    assert "4.0 KiB" not in result.output


def test_type_dir_lists_only_directories(tmp_path):
    populate(tmp_path)
    result = runner.invoke(app, [str(tmp_path), "--type", "dir"])
    assert result.exit_code == 0
    assert "pkg" in result.output
    # Files are not listed in directory-only mode.
    assert "main.py" not in result.output


def test_depth_renders_tree(tmp_path):
    populate(tmp_path)
    result = runner.invoke(app, [str(tmp_path), "--depth", "2"])
    assert result.exit_code == 0
    # Nested file is only visible when traversing into pkg/.
    assert "mod.py" in result.output


def test_no_cache_flag(tmp_path):
    populate(tmp_path)
    result = runner.invoke(app, [str(tmp_path), "--no-cache"])
    assert result.exit_code == 0
    assert "main.py" in result.output


def test_rescan_flag(tmp_path):
    populate(tmp_path)
    # Prime the cache, then force a rescan.
    runner.invoke(app, [str(tmp_path)])
    result = runner.invoke(app, [str(tmp_path), "--rescan"])
    assert result.exit_code == 0
    assert "main.py" in result.output


def test_cache_creates_database(tmp_path):
    populate(tmp_path)
    result = runner.invoke(app, [str(tmp_path)])
    assert result.exit_code == 0
    # The default (cached) path writes a database at the configured location.
    db = Path(os.environ["SZ_CACHE_DB"])
    assert db.exists()


@pytest.mark.skipif(
    hasattr(os, "geteuid") and os.geteuid() == 0,
    reason="root bypasses permission checks, so nothing is skipped",
)
def test_skipped_entries_are_summarized_not_spewed(tmp_path):
    populate(tmp_path)
    locked = tmp_path / "locked"
    locked.mkdir()
    write(locked / "secret.txt", 999)
    locked.chmod(0o000)
    try:
        result = runner.invoke(app, [str(tmp_path)])
        assert result.exit_code == 0
        # A single tally line replaces per-entry warnings.
        assert "Skipped 1 entry" in result.output
        assert "permission denied" in result.output
        # The noisy per-path warning is not printed at the default level.
        assert "cannot read directory" not in result.output
    finally:
        locked.chmod(0o755)
