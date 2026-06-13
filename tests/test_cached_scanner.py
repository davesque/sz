"""
Tests for sz.core.cache.revalidate.CachedScanner.

Drives every branch of the invalidation state machine with a fake change source
and a fake clock, asserting after each step that the cached result matches a
fresh full scan of the (possibly mutated) tree.
"""

from collections.abc import Iterator
from pathlib import Path

import pytest

from sz.core.cache.revalidate import HOUR_NS, CachedScanner
from sz.core.cache.source import Delta, FullScanRequired, VolumePosition
from sz.core.cache.store import SqliteCacheStore
from sz.core.model import Entry
from sz.core.scanner import Scanner


class FakeClock:
    """
    A manually advanced nanosecond clock.
    """

    def __init__(self, now: int = 0) -> None:
        self.now = now

    def __call__(self) -> int:
        return self.now


class FakeChangeSource:
    """
    A scriptable change source for driving the state machine.
    """

    def __init__(self) -> None:
        self.uuid: str | None = "uuid-1"
        self.event_id = 100
        self.st_dev = 1
        self.next_result: Delta | FullScanRequired = Delta([], 100)

    def volume_position(self, path: Path) -> VolumePosition | None:
        if self.uuid is None:
            return None
        return VolumePosition(self.uuid, self.event_id, self.st_dev)

    def changes_since(self, root: Path, event_id: int) -> Delta | FullScanRequired:
        return self.next_result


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
    deep = sub / "deep"
    deep.mkdir()
    write(deep / "c.py", 300)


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


def fresh(root: Path, max_depth: int | None = 2, apparent: bool = False) -> Entry:
    """
    Run a fresh full scan for comparison.

    Returns
    -------
    Entry
        The scanned tree.
    """
    return Scanner(max_depth=max_depth, apparent_size=apparent).scan(root)


@pytest.fixture
def store() -> Iterator[SqliteCacheStore]:
    """
    Yield an in-memory store, closed at teardown.

    Returns
    -------
    SqliteCacheStore
        The store.
    """
    s = SqliteCacheStore(":memory:")
    yield s
    s.close()


def make_scanner(
    store: SqliteCacheStore,
    source: FakeChangeSource,
    clock: FakeClock,
    ttl_ns: int = HOUR_NS,
) -> CachedScanner:
    """
    Build a CachedScanner wired to the fakes.

    Returns
    -------
    CachedScanner
        The scanner under test.
    """
    return CachedScanner(store=store, change_source=source, now_ns=clock, ttl_ns=ttl_ns)


def assert_cached_matches_fresh(
    cached: CachedScanner, root: Path, max_depth: int = 2
) -> None:
    """
    Assert the cached scan equals a fresh scan at a depth and in both size modes.

    Parameters
    ----------
    cached : CachedScanner
        The scanner under test.
    root : Path
        The tree root.
    max_depth : int
        The display depth to compare at.
    """
    assert_trees_equal(cached.scan(root, max_depth=max_depth), fresh(root, max_depth))
    assert_trees_equal(
        cached.scan(root, max_depth=max_depth, apparent=True),
        fresh(root, max_depth, apparent=True),
    )


def test_cold_start_full_scan(tmp_path, store):
    build_tree(tmp_path)
    source, clock = FakeChangeSource(), FakeClock(1000)
    scanner = make_scanner(store, source, clock)
    assert_trees_equal(scanner.scan(tmp_path, max_depth=2), fresh(tmp_path, 2))
    # The baseline was anchored at the pre-scan event id.
    volume = store.get_volume("uuid-1")
    assert volume is not None
    assert volume.baseline_event_id == 100


def test_incremental_no_changes(tmp_path, store):
    build_tree(tmp_path)
    source, clock = FakeChangeSource(), FakeClock(1000)
    scanner = make_scanner(store, source, clock)
    scanner.scan(tmp_path, max_depth=2)  # cold populate

    source.event_id = 110
    source.next_result = Delta([], 110)
    clock.now = 2000
    assert_trees_equal(scanner.scan(tmp_path, max_depth=2), fresh(tmp_path, 2))
    volume = store.get_volume("uuid-1")
    assert volume is not None
    assert volume.baseline_event_id == 110  # re-anchored


def test_incremental_file_modified(tmp_path, store):
    build_tree(tmp_path)
    source, clock = FakeChangeSource(), FakeClock(1000)
    scanner = make_scanner(store, source, clock)
    scanner.scan(tmp_path, max_depth=2)

    grown = tmp_path / "sub" / "b.py"
    write(grown, 50_000)
    source.event_id, source.next_result = 110, Delta([grown], 110)
    assert_cached_matches_fresh(scanner, tmp_path)


def test_incremental_file_added(tmp_path, store):
    build_tree(tmp_path)
    source, clock = FakeChangeSource(), FakeClock(1000)
    scanner = make_scanner(store, source, clock)
    scanner.scan(tmp_path, max_depth=2)

    added = tmp_path / "sub" / "new.txt"
    write(added, 4242)
    source.event_id, source.next_result = 110, Delta([added], 110)
    assert_cached_matches_fresh(scanner, tmp_path)


def test_incremental_file_removed(tmp_path, store):
    build_tree(tmp_path)
    source, clock = FakeChangeSource(), FakeClock(1000)
    scanner = make_scanner(store, source, clock)
    scanner.scan(tmp_path, max_depth=2)

    removed = tmp_path / "sub" / "deep" / "c.py"
    removed.unlink()
    source.event_id, source.next_result = 110, Delta([removed], 110)
    assert_cached_matches_fresh(scanner, tmp_path)


def test_incremental_directory_added(tmp_path, store):
    build_tree(tmp_path)
    source, clock = FakeChangeSource(), FakeClock(1000)
    scanner = make_scanner(store, source, clock)
    scanner.scan(tmp_path, max_depth=2)

    new_dir = tmp_path / "pkg"
    (new_dir / "inner").mkdir(parents=True)
    write(new_dir / "x.bin", 9000)
    write(new_dir / "inner" / "y.bin", 7000)
    source.event_id, source.next_result = 110, Delta([new_dir], 110)
    assert_cached_matches_fresh(scanner, tmp_path, max_depth=3)


def test_incremental_coalesced_directory_delete(tmp_path, store):
    build_tree(tmp_path)
    source, clock = FakeChangeSource(), FakeClock(1000)
    scanner = make_scanner(store, source, clock)
    scanner.scan(tmp_path, max_depth=2)

    # FSEvents may report a deleted directory together with its now-gone
    # descendants; applying all of them must stay correct.
    sub = tmp_path / "sub"
    b = sub / "b.py"
    c = sub / "deep" / "c.py"
    c.unlink()
    b.unlink()
    (sub / "deep").rmdir()
    sub.rmdir()
    source.event_id, source.next_result = 110, Delta([c, b, sub], 110)
    assert_cached_matches_fresh(scanner, tmp_path)


def test_incremental_root_reported(tmp_path, store):
    build_tree(tmp_path)
    source, clock = FakeChangeSource(), FakeClock(1000)
    scanner = make_scanner(store, source, clock)
    scanner.scan(tmp_path, max_depth=2)

    write(tmp_path / "a.txt", 70_000)
    # A delta that names the scan root itself re-scans the whole subtree.
    source.event_id, source.next_result = 110, Delta([tmp_path], 110)
    assert_cached_matches_fresh(scanner, tmp_path)


def test_full_scan_required_signal(tmp_path, store):
    build_tree(tmp_path)
    source, clock = FakeChangeSource(), FakeClock(1000)
    scanner = make_scanner(store, source, clock)
    scanner.scan(tmp_path, max_depth=2)

    # Mutate without telling the delta; a full-scan signal still recovers truth.
    write(tmp_path / "a.txt", 88_000)
    source.event_id, source.next_result = 110, FullScanRequired("must_scan")
    assert_trees_equal(scanner.scan(tmp_path, max_depth=2), fresh(tmp_path, 2))


def test_ttl_forces_full_scan(tmp_path, store):
    build_tree(tmp_path)
    source, clock = FakeChangeSource(), FakeClock(1000)
    scanner = make_scanner(store, source, clock)
    scanner.scan(tmp_path, max_depth=2)

    # Mutate, report no changes, but let the TTL elapse: the backstop recovers.
    write(tmp_path / "a.txt", 88_000)
    source.event_id, source.next_result = 110, Delta([], 110)
    clock.now = 1000 + HOUR_NS + 1
    assert_trees_equal(scanner.scan(tmp_path, max_depth=2), fresh(tmp_path, 2))


def test_event_regression_forces_full_scan(tmp_path, store):
    build_tree(tmp_path)
    source, clock = FakeChangeSource(), FakeClock(1000)
    scanner = make_scanner(store, source, clock)
    scanner.scan(tmp_path, max_depth=2)

    write(tmp_path / "a.txt", 88_000)
    # Event id went backwards (restore-from-backup): distrust history.
    source.event_id, source.next_result = 5, Delta([], 5)
    assert_trees_equal(scanner.scan(tmp_path, max_depth=2), fresh(tmp_path, 2))


def test_no_change_feed_always_full_scans(tmp_path, store):
    build_tree(tmp_path)
    source, clock = FakeChangeSource(), FakeClock(1000)
    source.uuid = None  # no FSEvents available
    scanner = make_scanner(store, source, clock)

    assert_trees_equal(scanner.scan(tmp_path, max_depth=2), fresh(tmp_path, 2))
    write(tmp_path / "a.txt", 88_000)
    assert_trees_equal(scanner.scan(tmp_path, max_depth=2), fresh(tmp_path, 2))


def test_uncached_root_on_known_volume_full_scans(tmp_path, store):
    # First root primes the volume baseline.
    first = tmp_path / "first"
    first.mkdir()
    build_tree(first)
    source, clock = FakeChangeSource(), FakeClock(1000)
    scanner = make_scanner(store, source, clock)
    scanner.scan(first, max_depth=2)

    # A second, never-cached root on the same volume must full-scan even though a
    # baseline exists.
    second = tmp_path / "second"
    second.mkdir()
    build_tree(second)
    source.event_id = 110
    assert_trees_equal(scanner.scan(second, max_depth=2), fresh(second, 2))


def test_topmost_drops_nested_paths():
    # "/a/x" is a descendant of "/a" and must be dropped, even though the sibling
    # "/a-b" sorts lexicographically between "/a" and "/a/x" ("-" < "/"), which a
    # naive sort-and-skip-previous pass would mishandle.
    kept = set(CachedScanner._topmost({"/a", "/a-b", "/a/x", "/a/x/y", "/b"}))
    assert kept == {"/a", "/a-b", "/b"}


def test_changed_path_outside_root_is_ignored(tmp_path, store):
    build_tree(tmp_path)
    source, clock = FakeChangeSource(), FakeClock(1000)
    scanner = make_scanner(store, source, clock)
    scanner.scan(tmp_path, max_depth=2)

    # A delta mentioning a path outside the scan root is skipped without error.
    outsider = tmp_path.parent / "elsewhere.txt"
    source.event_id, source.next_result = 110, Delta([outsider], 110)
    assert_trees_equal(scanner.scan(tmp_path, max_depth=2), fresh(tmp_path, 2))


class RecordingProgress:
    """
    A context-manager progress observer that records what it receives.
    """

    def __init__(self) -> None:
        self.entered = False
        self.exited = False
        self.count = 0

    def __enter__(self) -> "RecordingProgress":
        self.entered = True
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.exited = True

    def entry_scanned(self, record) -> None:
        self.count += 1


def test_progress_factory_runs_during_full_scan(tmp_path, store):
    build_tree(tmp_path)
    source, clock = FakeChangeSource(), FakeClock(1000)
    progresses: list[RecordingProgress] = []

    def factory() -> RecordingProgress:
        p = RecordingProgress()
        progresses.append(p)
        return p

    scanner = CachedScanner(
        store=store, change_source=source, now_ns=clock, progress_factory=factory
    )
    assert_trees_equal(scanner.scan(tmp_path, max_depth=2), fresh(tmp_path, 2))

    assert len(progresses) == 1
    assert progresses[0].entered
    assert progresses[0].exited
    # The progress sink saw every entry, including the root.
    assert progresses[0].count == 6
