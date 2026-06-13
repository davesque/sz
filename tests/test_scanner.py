"""
Tests for sz.core.scanner.
"""

import os
from pathlib import Path

from sz.core.scanner import Scanner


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


def build_tree(root: Path) -> None:
    """
    Create a fixture tree with a hidden file and nested directories.

    Parameters
    ----------
    root : Path
        Directory to populate.
    """
    write(root / "a.txt", 100)
    write(root / ".hidden", 50)
    sub = root / "sub"
    sub.mkdir()
    write(sub / "b.py", 200)
    deep = sub / "deep"
    deep.mkdir()
    write(deep / "c.py", 300)


def make_scanner(**kwargs) -> Scanner:
    """
    Build a Scanner in apparent-size mode for deterministic byte counts.

    Returns
    -------
    Scanner
        A scanner whose sizes equal the bytes written, independent of the
        filesystem block size.
    """
    kwargs.setdefault("apparent_size", True)
    return Scanner(**kwargs)


def test_recursive_size_aggregation(tmp_path):
    build_tree(tmp_path)
    root = make_scanner(max_depth=None).scan(tmp_path)
    assert root.size == 650


def test_hidden_files_are_counted(tmp_path):
    build_tree(tmp_path)
    root = make_scanner(max_depth=1).scan(tmp_path)
    names = {child.name for child in root.children}
    assert ".hidden" in names


def test_max_depth_limits_materialization_but_not_sizes(tmp_path):
    build_tree(tmp_path)
    root = make_scanner(max_depth=1).scan(tmp_path)

    sub = next(child for child in root.children if child.name == "sub")
    # sub's recursive size still includes the deep file...
    assert sub.size == 500
    # ...but its children are not materialized at depth 1.
    assert sub.children == []


def test_depth_two_materializes_nested_children(tmp_path):
    build_tree(tmp_path)
    root = make_scanner(max_depth=2).scan(tmp_path)
    sub = next(child for child in root.children if child.name == "sub")
    nested = {child.name for child in sub.children}
    assert nested == {"b.py", "deep"}


def test_children_sorted_by_size_descending(tmp_path):
    build_tree(tmp_path)
    root = make_scanner(max_depth=1).scan(tmp_path)
    sizes = [child.size for child in root.children]
    assert sizes == sorted(sizes, reverse=True)


class RecordingObserver:
    """
    A scan observer that records every entry it is told about.
    """

    def __init__(self) -> None:
        self.files = 0
        self.dirs = 0
        self.total = 0

    def entry_scanned(self, record):
        if record.is_dir:
            self.dirs += 1
        else:
            self.files += 1
            self.total += record.apparent_size


def test_observer_is_notified_of_every_entry(tmp_path):
    build_tree(tmp_path)
    observer = RecordingObserver()
    # Even at depth 1, the walk visits everything, so the observer sees all
    # files and directories regardless of how much is materialized. The root is
    # reported too, so the three directories are root, sub, and sub/deep.
    make_scanner(max_depth=1, observer=observer).scan(tmp_path)
    assert observer.files == 4
    assert observer.dirs == 3
    assert observer.total == 650


def test_scanning_a_single_file(tmp_path):
    target = tmp_path / "solo.bin"
    write(target, 123)
    root = make_scanner().scan(target)
    assert root.is_dir is False
    assert root.size == 123


def test_scan_survives_oserror_during_iteration(tmp_path, monkeypatch):
    build_tree(tmp_path)
    real_scandir = os.scandir

    class FlakyScandir:
        """
        Wrap ``os.scandir`` but raise ``TimeoutError`` while listing ``sub``.

        This reproduces a non-downloaded iCloud placeholder, where advancing the
        directory iterator itself (not the per-entry stat) raises ``ETIMEDOUT``.
        """

        def __init__(self, path):
            self._it = real_scandir(path)
            self._fail = Path(path).name == "sub"

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self._it.close()

        def __iter__(self):
            return self

        def __next__(self):
            if self._fail:
                raise TimeoutError(60, "Operation timed out")
            return next(self._it)

    monkeypatch.setattr(os, "scandir", FlakyScandir)

    # The scan completes instead of crashing; the timed-out directory simply
    # contributes nothing, while its siblings are still counted.
    scanner = make_scanner(max_depth=1)
    root = scanner.scan(tmp_path)
    assert root.size == 150  # a.txt (100) + .hidden (50); sub timed out to 0
    sub = next(child for child in root.children if child.name == "sub")
    assert sub.size == 0
    # The skip is tallied (as a timeout) rather than raised.
    assert scanner.stats.timed_out == 1
    assert scanner.stats.total == 1


def test_unreadable_directory_is_tallied(tmp_path):
    build_tree(tmp_path)
    locked = tmp_path / "locked"
    locked.mkdir()
    write(locked / "secret.txt", 999)
    locked.chmod(0o000)
    try:
        scanner = make_scanner(max_depth=1)
        root = scanner.scan(tmp_path)
        # The unreadable directory contributes nothing and is counted, not raised.
        assert scanner.stats.permission_denied == 1
        locked_entry = next(c for c in root.children if c.name == "locked")
        assert locked_entry.size == 0
    finally:
        locked.chmod(0o755)  # restore so tmp_path teardown can remove it
