"""
Tests for sz.core.cache.store.
"""

import os
import sqlite3
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from sz.core.cache.store import CacheRecord, SqliteCacheStore, VolumeBaseline
from sz.core.model import Entry
from sz.core.scanner import Scanner


@pytest.fixture
def make_store() -> Iterator[Callable[..., SqliteCacheStore]]:
    """
    Yield a factory that builds stores and closes them at teardown.

    Returns
    -------
    Callable
        A factory taking an optional db path (default in-memory).
    """
    stores: list[SqliteCacheStore] = []

    def factory(db_path: Path | str = ":memory:") -> SqliteCacheStore:
        store = SqliteCacheStore(db_path)
        stores.append(store)
        return store

    yield factory
    for store in stores:
        store.close()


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
    write(root / ".hidden", 50)
    sub = root / "sub"
    sub.mkdir()
    write(sub / "b.py", 200)
    deep = sub / "deep"
    deep.mkdir()
    write(deep / "c.py", 300)


def block_size(st: os.stat_result) -> int:
    """
    Return a file's block-allocated size the way the scanner computes it.

    Parameters
    ----------
    st : os.stat_result
        The file's stat result.

    Returns
    -------
    int
        Block-allocated size, or apparent size when blocks are unavailable.
    """
    blocks = getattr(st, "st_blocks", None)
    return st.st_size if blocks is None else blocks * 512


def records_for(root: Path) -> list[CacheRecord]:
    """
    Build cache records for a tree by walking and statting it.

    Independent of the scanner, so reconstruction can be checked against a real
    scan.

    Parameters
    ----------
    root : Path
        The resolved root to walk.

    Returns
    -------
    list of CacheRecord
        Records for every entry, with aggregate sizes summed bottom-up.
    """
    records: list[CacheRecord] = []

    def visit(path: Path, parent: str | None) -> tuple[int, int]:
        st = path.stat()
        is_dir = path.is_dir() and not path.is_symlink()
        if is_dir:
            agg_block = agg_app = 0
            for child in path.iterdir():
                cb, ca = visit(child, str(path))
                agg_block += cb
                agg_app += ca
            records.append(
                CacheRecord(
                    path=str(path),
                    parent_path=parent,
                    name=path.name,
                    is_dir=True,
                    st_dev=st.st_dev,
                    st_ino=st.st_ino,
                    mtime_ns=st.st_mtime_ns,
                    block_size=0,
                    apparent_size=0,
                    agg_block_size=agg_block,
                    agg_apparent_size=agg_app,
                )
            )
            return agg_block, agg_app
        block = block_size(st)
        records.append(
            CacheRecord(
                path=str(path),
                parent_path=parent,
                name=path.name,
                is_dir=False,
                st_dev=st.st_dev,
                st_ino=st.st_ino,
                mtime_ns=st.st_mtime_ns,
                block_size=block,
                apparent_size=st.st_size,
                agg_block_size=block,
                agg_apparent_size=st.st_size,
            )
        )
        return block, st.st_size

    visit(root, None)
    return records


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


def populated_store(
    tmp_path: Path,
    make_store: Callable[..., SqliteCacheStore],
) -> tuple[SqliteCacheStore, Path]:
    """
    Build a tree, populate a store from it, and return both.

    Returns
    -------
    tuple of (SqliteCacheStore, Path)
        The store and the resolved root path.
    """
    root = tmp_path.resolve()
    build_tree(root)
    store = make_store()
    store.replace_subtree(str(root), records_for(root))
    return store, root


def test_reconstruction_matches_scanner_block_sizes(tmp_path, make_store):
    store, root = populated_store(tmp_path, make_store)
    loaded = store.load_tree(str(root), max_depth=None)
    scanned = Scanner(max_depth=None).scan(root)
    assert_trees_equal(loaded, scanned)


def test_reconstruction_matches_scanner_apparent_sizes(tmp_path, make_store):
    store, root = populated_store(tmp_path, make_store)
    loaded = store.load_tree(str(root), max_depth=None, apparent=True)
    scanned = Scanner(max_depth=None, apparent_size=True).scan(root)
    assert_trees_equal(loaded, scanned)


def test_depth_limiting_matches_scanner(tmp_path, make_store):
    store, root = populated_store(tmp_path, make_store)
    loaded = store.load_tree(str(root), max_depth=1)
    scanned = Scanner(max_depth=1).scan(root)
    assert_trees_equal(loaded, scanned)


def test_depth_zero_loads_root_only(tmp_path, make_store):
    store, root = populated_store(tmp_path, make_store)
    loaded = store.load_tree(str(root), max_depth=0)
    assert loaded is not None
    assert loaded.children == []
    # The full recursive aggregate is present even with no children materialized.
    scanned_total = Scanner(max_depth=0).scan(root).size
    assert loaded.size == scanned_total
    assert loaded.size > 0


def test_children_sorted_largest_first(tmp_path, make_store):
    store, root = populated_store(tmp_path, make_store)
    loaded = store.load_tree(str(root), max_depth=1)
    assert loaded is not None
    sizes = [c.size for c in loaded.children]
    assert sizes == sorted(sizes, reverse=True)


def test_missing_root_returns_none(make_store):
    store = make_store()
    assert store.load_tree("/nope/missing") is None


def test_volume_baseline_roundtrip(make_store):
    store = make_store()
    assert store.get_volume("uuid-1") is None
    store.set_volume(
        VolumeBaseline("uuid-1", st_dev=42, baseline_event_id=100, baseline_time_ns=5)
    )
    got = store.get_volume("uuid-1")
    assert got == VolumeBaseline("uuid-1", 42, 100, 5)
    # Upsert advances the baseline.
    store.set_volume(
        VolumeBaseline("uuid-1", st_dev=42, baseline_event_id=200, baseline_time_ns=9)
    )
    updated = store.get_volume("uuid-1")
    assert updated is not None
    assert updated.baseline_event_id == 200


def test_delete_subtree_removes_only_that_subtree(tmp_path, make_store):
    store, root = populated_store(tmp_path, make_store)
    store.delete_subtree(str(root / "sub"))
    assert store.get_entry(str(root / "sub")) is None
    assert store.get_entry(str(root / "sub" / "b.py")) is None
    # A sibling file is untouched.
    assert store.get_entry(str(root / "a.txt")) is not None


def test_delete_subtree_spares_prefix_siblings(tmp_path, make_store):
    store, root = populated_store(tmp_path, make_store)
    # Names that share "sub" as a prefix but are not under it. The bytes between
    # "/" (0x2F) and "0" (0x30) are empty, so the indexed range delete must not
    # spill into "sub.bak", "sub-old", or "subextra".
    for name in ("sub.bak", "sub-old", "subextra"):
        store.upsert(
            CacheRecord(
                path=str(root / name),
                parent_path=str(root),
                name=name,
                is_dir=False,
                st_dev=1,
                st_ino=1,
                mtime_ns=0,
                block_size=10,
                apparent_size=10,
                agg_block_size=10,
                agg_apparent_size=10,
            )
        )

    store.delete_subtree(str(root / "sub"))

    assert store.get_entry(str(root / "sub")) is None
    assert store.get_entry(str(root / "sub" / "b.py")) is None
    for name in ("sub.bak", "sub-old", "subextra"):
        assert store.get_entry(str(root / name)) is not None


def test_schema_rebuild_on_version_mismatch(tmp_path, make_store):
    db = tmp_path / "cache.db"
    store = make_store(db)
    store.set_volume(VolumeBaseline("uuid-1", 1, 1, 1))
    store.close()

    # Simulate a store written by a future/older schema version.
    conn = sqlite3.connect(db)
    conn.execute("PRAGMA user_version=999")
    conn.commit()
    conn.close()

    reopened = make_store(db)
    # Tables were rebuilt, so the old row is gone but the store is usable.
    assert reopened.get_volume("uuid-1") is None
    reopened.set_volume(VolumeBaseline("uuid-2", 2, 2, 2))
    assert reopened.get_volume("uuid-2") is not None


def test_reopen_same_version_preserves_data(tmp_path, make_store):
    db = tmp_path / "cache.db"
    store = make_store(db)
    store.set_volume(VolumeBaseline("uuid-1", 1, 1, 1))
    store.close()

    # Reopening at the same schema version keeps the data.
    reopened = make_store(db)
    assert reopened.get_volume("uuid-1") is not None


def test_context_manager_closes_store():
    with SqliteCacheStore(":memory:") as store:
        store.set_volume(VolumeBaseline("uuid-1", 1, 1, 1))
        assert store.get_volume("uuid-1") is not None


def test_upsert_single_entry(make_store):
    store = make_store()
    record = CacheRecord(
        path="/r/file.bin",
        parent_path="/r",
        name="file.bin",
        is_dir=False,
        st_dev=1,
        st_ino=2,
        mtime_ns=3,
        block_size=4096,
        apparent_size=10,
        agg_block_size=4096,
        agg_apparent_size=10,
    )
    store.upsert(record)
    assert store.get_entry("/r/file.bin") == record
