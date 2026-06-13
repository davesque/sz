"""
Tests for sz.cli.
"""

from pathlib import Path

from typer.testing import CliRunner

from sz.cli import app

runner = CliRunner()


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


def test_name_filter(tmp_path):
    populate(tmp_path)
    result = runner.invoke(app, [str(tmp_path), "--name", r"\.py$"])
    assert result.exit_code == 0
    assert "main.py" in result.output
    # The .txt file is filtered out.
    assert "notes.txt" not in result.output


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
