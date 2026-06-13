"""
Populate the cache from a scan.

A full or subtree scan streams every entry through a :class:`CacheWritingObserver`
(via the scanner's existing observer hook), so the cache is filled in a single
walk without materializing a large in-memory tree.
"""

from __future__ import annotations

from pathlib import Path

from sz.core.cache.store import CacheRecord
from sz.core.observer import CompositeObserver, ScanObserver, ScanRecord
from sz.core.scanner import Scanner
from sz.core.stats import ScanStats


class CacheWritingObserver:
    """
    Collect scanned entries as cache records.

    Stores the parent of every entry (including each scan root) so re-scanning a
    subtree reconnects it to the rest of the cached tree.
    """

    def __init__(self) -> None:
        self.records: list[CacheRecord] = []

    def entry_scanned(self, record: ScanRecord) -> None:
        """
        Convert a scan record into a cache record and buffer it.

        Parameters
        ----------
        record : ScanRecord
            The entry reported by the scanner.
        """
        self.records.append(
            CacheRecord(
                path=str(record.path),
                parent_path=str(record.path.parent),
                name=record.path.name,
                is_dir=record.is_dir,
                st_dev=record.st_dev,
                st_ino=record.st_ino,
                mtime_ns=record.mtime_ns,
                block_size=record.block_size,
                apparent_size=record.apparent_size,
                agg_block_size=record.agg_block_size,
                agg_apparent_size=record.agg_apparent_size,
            )
        )


def scan_to_records(
    root: Path,
    follow_symlinks: bool = False,
    extra_observer: ScanObserver | None = None,
    stats: ScanStats | None = None,
) -> list[CacheRecord]:
    """
    Walk a path and return cache records for everything under it.

    Uses ``max_depth=0`` so the scan walks (and reports) the whole subtree
    without building a large materialized tree; the records carry the full
    structure.

    Parameters
    ----------
    root : Path
        The path to scan (a file or directory).
    follow_symlinks : bool
        Whether the scan should follow symlinked directories.
    extra_observer : ScanObserver or None
        An additional observer to receive the stream (e.g. a progress sink).
    stats : ScanStats or None
        Optional tally for unreadable entries, shared so repeated subtree scans
        accumulate into one total.

    Returns
    -------
    list of CacheRecord
        Records for every entry under root, including root itself.
    """
    writer = CacheWritingObserver()
    observer: ScanObserver = writer
    if extra_observer is not None:
        observer = CompositeObserver([writer, extra_observer])
    Scanner(
        max_depth=0,
        follow_symlinks=follow_symlinks,
        observer=observer,
        stats=stats,
    ).scan(root)
    return writer.records
