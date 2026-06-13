"""
Tests for sz.core.scanner.
"""

from pathlib import Path

from sz.core.filters import RegexNameFilter
from sz.core.model import EntryKind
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


def test_filter_restricts_sizes_and_prunes_empty_dirs(tmp_path):
    build_tree(tmp_path)
    (tmp_path / "only_text").mkdir()
    write(tmp_path / "only_text" / "note.txt", 999)

    scanner = make_scanner(max_depth=1, file_filter=RegexNameFilter(r"\.py$"))
    root = scanner.scan(tmp_path)

    # Only the two .py files count toward the total.
    assert root.size == 500
    names = {child.name for child in root.children}
    # The text-only directory is pruned; non-.py files are excluded.
    assert "only_text" not in names
    assert "a.txt" not in names
    assert "sub" in names


def test_kind_dir_lists_only_directories_with_full_sizes(tmp_path):
    build_tree(tmp_path)
    root = make_scanner(max_depth=1, kind=EntryKind.DIR).scan(tmp_path)
    names = {child.name for child in root.children}
    # Only the directory is listed, but the root total still counts every file.
    assert names == {"sub"}
    assert root.size == 650


def test_kind_file_lists_only_files(tmp_path):
    build_tree(tmp_path)
    root = make_scanner(max_depth=1, kind=EntryKind.FILE).scan(tmp_path)
    names = {child.name for child in root.children}
    assert names == {"a.txt", ".hidden"}


class RecordingObserver:
    """
    A scan observer that records every entry it is told about.
    """

    def __init__(self) -> None:
        self.files = 0
        self.dirs = 0
        self.total = 0

    def entry_scanned(self, path, is_dir, size):
        if is_dir:
            self.dirs += 1
        else:
            self.files += 1
            self.total += size


def test_observer_is_notified_of_every_entry(tmp_path):
    build_tree(tmp_path)
    observer = RecordingObserver()
    # Even at depth 1, the walk visits everything, so the observer sees all
    # files and directories regardless of how much is materialized.
    make_scanner(max_depth=1, observer=observer).scan(tmp_path)
    assert observer.files == 4
    assert observer.dirs == 2
    assert observer.total == 650


def test_scanning_a_single_file(tmp_path):
    target = tmp_path / "solo.bin"
    write(target, 123)
    root = make_scanner().scan(target)
    assert root.is_dir is False
    assert root.size == 123
