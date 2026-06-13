"""
Tests for sz.render.progress.
"""

from io import StringIO
from pathlib import Path

from rich.console import Console

from sz.core.observer import ScanRecord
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


def record(path: str, is_dir: bool, size: int) -> ScanRecord:
    """
    Build a minimal ScanRecord for progress tests.

    Parameters
    ----------
    path : str
        The entry path.
    is_dir : bool
        Whether the entry is a directory.
    size : int
        The block size to record.

    Returns
    -------
    ScanRecord
        A record with the given block size.
    """
    return ScanRecord(
        path=Path(path),
        is_dir=is_dir,
        st_dev=0,
        st_ino=0,
        mtime_ns=0,
        block_size=size,
        apparent_size=size,
        agg_block_size=size,
        agg_apparent_size=size,
    )


def test_counts_files_dirs_and_bytes():
    progress = RichScanProgress(make_console())
    with progress:
        progress.entry_scanned(record("/a/file1", False, 100))
        progress.entry_scanned(record("/a/file2", False, 200))
        progress.entry_scanned(record("/a/sub", True, 300))

    assert progress.files == 2
    assert progress.dirs == 1
    # Directory sizes are excluded from the byte total to avoid double counting.
    assert progress.total == 300


def test_description_summarizes_progress():
    progress = RichScanProgress(make_console())
    progress.entry_scanned(record("/a/file1", False, 2048))
    description = progress._description()
    assert "1 files" in description
    assert "2.0 KiB" in description
