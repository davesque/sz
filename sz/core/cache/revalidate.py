"""
CachedScanner: serve scans from cache, revalidating against a change feed.

Implements the invalidation state machine from the cache design: a full scan on
cold start or when history cannot be trusted (unknown volume, event-id
regression, a full-scan signal from the change source, or the TTL backstop), and
an incremental delta apply otherwise. The full scanner is always the ground-truth
fallback, and the cache is advisory.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from contextlib import nullcontext
from pathlib import Path
from types import TracebackType
from typing import Protocol

from sz.core.cache.population import scan_to_records
from sz.core.cache.source import ChangeSource, Delta, FullScanRequired, VolumePosition
from sz.core.cache.store import SqliteCacheStore, VolumeBaseline
from sz.core.model import Entry
from sz.core.observer import ScanRecord
from sz.core.scanner import Scanner
from sz.core.stats import ScanStats

logger = logging.getLogger(__name__)

HOUR_NS = 3600 * 1_000_000_000


class ProgressContext(Protocol):
    """
    A scan observer usable as a context manager (e.g. a progress display).
    """

    def entry_scanned(self, record: ScanRecord) -> None:
        """
        Receive a scanned entry.

        Parameters
        ----------
        record : ScanRecord
            The scanned entry.
        """
        ...

    def __enter__(self) -> ProgressContext:
        """
        Start the display.

        Returns
        -------
        ProgressContext
            This context.
        """
        ...

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """
        Stop the display.

        Parameters
        ----------
        exc_type : type of BaseException or None
            Exception type, if any.
        exc : BaseException or None
            Exception instance, if any.
        tb : TracebackType or None
            Traceback, if any.
        """
        ...


class CachedScanner:
    """
    Scan a path using the cache, falling back to a full scan when needed.

    Parameters
    ----------
    store : SqliteCacheStore
        The persistent cache.
    change_source : ChangeSource
        Source of volume positions and change deltas.
    now_ns : Callable[[], int]
        Injected wall-clock source (nanoseconds) for the TTL, for testability.
    ttl_ns : int
        Maximum age of a baseline before a full scan is forced. Defaults to one
        hour.
    follow_symlinks : bool
        Whether scans follow symlinked directories.
    progress_factory : Callable[[], ProgressContext] or None
        Optional factory producing a context-manager progress observer used
        during full scans.
    stats : ScanStats or None
        Optional tally for unreadable entries, shared across the full scan and
        any incremental subtree re-scans. A fresh tally is created when none is
        given; read it after :meth:`scan` to report what was skipped.
    """

    def __init__(
        self,
        store: SqliteCacheStore,
        change_source: ChangeSource,
        now_ns: Callable[[], int],
        ttl_ns: int = HOUR_NS,
        follow_symlinks: bool = False,
        progress_factory: Callable[[], ProgressContext] | None = None,
        stats: ScanStats | None = None,
    ) -> None:
        self.store = store
        self.change_source = change_source
        self.now_ns = now_ns
        self.ttl_ns = ttl_ns
        self.follow_symlinks = follow_symlinks
        self.progress_factory = progress_factory
        self.stats = stats if stats is not None else ScanStats()

    def scan(
        self,
        root: Path,
        max_depth: int | None = 1,
        apparent: bool = False,
        force: bool = False,
    ) -> Entry:
        """
        Return a sized Entry tree for root, using the cache when possible.

        Parameters
        ----------
        root : Path
            The directory to scan.
        max_depth : int or None
            Display depth for the returned tree.
        apparent : bool
            Whether to report apparent sizes rather than disk blocks.
        force : bool
            If True, skip the incremental path and run a full scan, re-anchoring
            the baseline (the ``--rescan`` override).

        Returns
        -------
        Entry
            The reconstructed (or freshly scanned) tree.
        """
        root = Path(root).resolve()
        root_str = str(root)
        position = self.change_source.volume_position(root)
        baseline = (
            self.store.get_volume(position.device_uuid)
            if position is not None
            else None
        )

        if force or self._needs_full_scan(root_str, position, baseline):
            return self._full_scan(root, position, max_depth, apparent)

        assert baseline is not None and position is not None  # narrowed by the check
        result = self.change_source.changes_since(root, baseline.baseline_event_id)
        if isinstance(result, FullScanRequired):
            logger.info("full scan required: %s", result.reason)
            return self._full_scan(root, position, max_depth, apparent)

        logger.debug("applying %d change(s) to cache", len(result.changed_paths))
        self._apply_delta(root, result)
        self.store.set_volume(
            VolumeBaseline(
                device_uuid=position.device_uuid,
                st_dev=position.st_dev,
                baseline_event_id=result.new_event_id,
                baseline_time_ns=self.now_ns(),
            )
        )
        loaded = self.store.load_tree(root_str, max_depth, apparent)
        if loaded is None:  # pragma: no cover - defensive: root vanished mid-update
            return self._full_scan(root, position, max_depth, apparent)
        return loaded

    def _needs_full_scan(
        self,
        root_str: str,
        position: VolumePosition | None,
        baseline: VolumeBaseline | None,
    ) -> bool:
        """
        Decide whether the deterministic triggers or TTL force a full scan.

        Parameters
        ----------
        root_str : str
            The resolved root path.
        position : VolumePosition or None
            The current change-feed position, or None if unavailable.
        baseline : VolumeBaseline or None
            The stored baseline for the volume, or None if unknown.

        Returns
        -------
        bool
            True if a full scan is required.
        """
        if position is None:
            logger.debug("no change feed; full scan")
            return True
        if baseline is None:
            logger.debug("no baseline for volume; full scan")
            return True
        if self.store.get_entry(root_str) is None:
            logger.debug("root not cached; full scan")
            return True
        if position.event_id < baseline.baseline_event_id:
            logger.info("event id regressed; full scan")
            return True
        if self.now_ns() - baseline.baseline_time_ns > self.ttl_ns:
            logger.info("cache older than TTL; full scan")
            return True
        return False

    def _full_scan(
        self,
        root: Path,
        position: VolumePosition | None,
        max_depth: int | None,
        apparent: bool,
    ) -> Entry:
        """
        Run a full scan, repopulate the cache, and re-anchor the baseline.

        Parameters
        ----------
        root : Path
            The directory to scan.
        position : VolumePosition or None
            The change-feed position captured before scanning, used as the new
            baseline. None when no change feed is available.
        max_depth : int or None
            Display depth for the returned tree.
        apparent : bool
            Whether to report apparent sizes.

        Returns
        -------
        Entry
            The freshly scanned tree.
        """
        root_str = str(root)
        progress = (
            self.progress_factory() if self.progress_factory is not None else None
        )
        with progress if progress is not None else nullcontext():
            records = scan_to_records(
                root,
                follow_symlinks=self.follow_symlinks,
                extra_observer=progress,
                stats=self.stats,
            )
        self.store.replace_subtree(root_str, records)
        if position is not None:
            self.store.set_volume(
                VolumeBaseline(
                    device_uuid=position.device_uuid,
                    st_dev=position.st_dev,
                    baseline_event_id=position.event_id,
                    baseline_time_ns=self.now_ns(),
                )
            )
        loaded = self.store.load_tree(root_str, max_depth, apparent)
        if loaded is not None:
            return loaded
        # The path is not a directory (or vanished): fall back to a direct scan.
        return Scanner(  # pragma: no cover - defensive: root vanished mid-scan
            max_depth=max_depth,
            apparent_size=apparent,
            follow_symlinks=self.follow_symlinks,
            stats=self.stats,
        ).scan(root)

    def _apply_delta(self, root: Path, delta: Delta) -> None:
        """
        Apply a change delta to the cache and recompute affected aggregates.

        Parameters
        ----------
        root : Path
            The scan root the delta is scoped to.
        delta : Delta
            The changed paths and the new baseline event id.
        """
        within = {
            str(Path(os.path.realpath(changed)))
            for changed in delta.changed_paths
            if self._is_within(Path(os.path.realpath(changed)), root)
        }

        dirty: set[str] = set()
        for path_str in self._topmost(within):
            path = Path(path_str)
            if not path.exists():
                self.store.delete_subtree(path_str)
            else:
                records = scan_to_records(
                    path, follow_symlinks=self.follow_symlinks, stats=self.stats
                )
                self.store.replace_subtree(path_str, records)
            dirty.add(str(path.parent))

        if dirty:
            self.store.recompute_aggregates(self._ancestor_chain(dirty, root))

    @staticmethod
    def _topmost(paths: set[str]) -> list[str]:
        """
        Drop any path that lies beneath another path in the set.

        Re-scanning a directory already refreshes its whole subtree, so a changed
        descendant of another changed path is redundant work (often the bulk of a
        large delta). A path is kept only when none of its ancestors are also in
        the set.

        Parameters
        ----------
        paths : set of str
            Candidate changed paths (absolute, canonical).

        Returns
        -------
        list of str
            The subset with no path that is a descendant of another.
        """
        kept: list[str] = []
        for path_str in paths:
            ancestor = Path(path_str).parent
            covered = False
            while True:
                if str(ancestor) in paths:
                    covered = True
                    break
                if ancestor == ancestor.parent:
                    break
                ancestor = ancestor.parent
            if not covered:
                kept.append(path_str)
        return kept

    def _is_within(self, path: Path, root: Path) -> bool:
        """
        Return whether path is root or lies beneath it.

        Parameters
        ----------
        path : Path
            The path to test.
        root : Path
            The scan root.

        Returns
        -------
        bool
            True if path == root or root is an ancestor of path.
        """
        return path == root or root in path.parents

    def _ancestor_chain(self, dirty: set[str], root: Path) -> list[str]:
        """
        Build the deepest-first list of directories to recompute.

        Parameters
        ----------
        dirty : set of str
            Directories directly affected by the delta.
        root : Path
            The scan root (always included as the final recompute).

        Returns
        -------
        list of str
            Paths from the dirty set up to the root, deepest-first.
        """
        chain: set[str] = {str(root)}
        for entry in dirty:
            path = Path(entry)
            while self._is_within(path, root):
                chain.add(str(path))
                if path == root:
                    break
                path = path.parent
        return sorted(chain, key=lambda p: len(Path(p).parts), reverse=True)
