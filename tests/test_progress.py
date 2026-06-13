"""
Tests for sz.render.progress.
"""

from io import StringIO
from pathlib import Path

from rich.console import Console

from sz.render.progress import RichScanProgress


def make_console() -> Console:
    """
    Build a non-terminal console writing to an in-memory buffer.

    Returns
    -------
    Console
        A console suitable for driving the progress display in tests.
    """
    return Console(file=StringIO(), force_terminal=False, width=80)


def test_counts_files_dirs_and_bytes():
    progress = RichScanProgress(make_console())
    with progress:
        progress.entry_scanned(Path("/a/file1"), is_dir=False, size=100)
        progress.entry_scanned(Path("/a/file2"), is_dir=False, size=200)
        progress.entry_scanned(Path("/a/sub"), is_dir=True, size=300)

    assert progress.files == 2
    assert progress.dirs == 1
    # Directory sizes are excluded from the byte total to avoid double counting.
    assert progress.total == 300


def test_description_summarizes_progress():
    progress = RichScanProgress(make_console())
    progress.entry_scanned(Path("/a/file1"), is_dir=False, size=2048)
    description = progress._description()
    assert "1 files" in description
    assert "2.0 KiB" in description
