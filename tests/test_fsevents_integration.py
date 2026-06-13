"""
Integration tests for the real FSEvents change source.

These exercise the macOS FSEvents framework against a real temporary tree, so
they are skipped where FSEvents is unavailable. The CachedScanner test asserts
correctness regardless of whether the incremental path or the full-scan fallback
was taken, so it does not depend on FSEvents timing.
"""

import os
import time
from pathlib import Path

import pytest

from sz.core.cache.fsevents import FseventsChangeSource, fsevents_available
from sz.core.cache.revalidate import CachedScanner
from sz.core.cache.source import Delta
from sz.core.cache.store import SqliteCacheStore
from sz.core.model import Entry
from sz.core.scanner import Scanner

pytestmark = pytest.mark.skipif(
    not fsevents_available(), reason="FSEvents is only available on macOS with pyobjc"
)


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
    Create a small nested fixture tree.

    Parameters
    ----------
    root : Path
        Directory to populate.
    """
    write(root / "a.txt", 100)
    sub = root / "sub"
    sub.mkdir()
    write(sub / "b.py", 200)


def assert_trees_equal(a: Entry | None, b: Entry | None) -> None:
    """
    Assert two Entry trees match in path, size, kind, and children.

    Parameters
    ----------
    a : Entry or None
        First tree.
    b : Entry or None
        Second tree.
    """
    assert a is not None
    assert b is not None
    assert a.path == b.path
    assert a.size == b.size
    assert a.is_dir == b.is_dir
    assert len(a.children) == len(b.children)
    for ca, cb in zip(a.children, b.children, strict=True):
        assert_trees_equal(ca, cb)


def test_volume_position_reports_identity(tmp_path):
    source = FseventsChangeSource()
    position = source.volume_position(tmp_path)
    assert position is not None
    assert position.device_uuid
    assert position.event_id > 0
    assert position.st_dev == os.stat(tmp_path).st_dev


def test_changes_since_detects_modification(tmp_path):
    build_tree(tmp_path)
    source = FseventsChangeSource(timeout=5.0, grace=0.6)
    root = tmp_path.resolve()
    position = source.volume_position(root)
    assert position is not None

    write(root / "a.txt", 5000)
    time.sleep(2.0)  # let the change settle into the journal

    result = source.changes_since(root, position.event_id)
    assert isinstance(result, Delta)
    assert "a.txt" in {p.name for p in result.changed_paths}


def test_cached_scanner_with_real_fsevents(tmp_path):
    build_tree(tmp_path)
    store = SqliteCacheStore(":memory:")
    source = FseventsChangeSource(timeout=5.0, grace=0.6)
    scanner = CachedScanner(store=store, change_source=source, now_ns=time.monotonic_ns)

    # Cold scan populates the cache.
    assert_trees_equal(
        scanner.scan(tmp_path, max_depth=2),
        Scanner(max_depth=2).scan(tmp_path),
    )

    # After a real change, the result stays correct whether served incrementally
    # or via the full-scan fallback (so a short settle time is fine here).
    write(tmp_path / "sub" / "b.py", 40_000)
    time.sleep(0.5)
    assert_trees_equal(
        scanner.scan(tmp_path, max_depth=2),
        Scanner(max_depth=2).scan(tmp_path),
    )
    store.close()
