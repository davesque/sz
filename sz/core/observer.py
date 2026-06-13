"""
Observer hook for reporting scan progress and streaming entry facts.

The scanner reports each entry it visits to an optional observer. This keeps the
core free of any presentation or storage dependency: the CLI supplies a
rich-based progress sink, the cache supplies a record-writing sink, and a future
TUI can supply its own, without the scanner knowing about any of them.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable


@dataclass
class ScanRecord:
    """
    The facts gathered for a single entry during a scan.

    Carries both size modes and identity metadata so a single walk can feed both
    display (which uses one size) and the cache (which stores everything).

    Parameters
    ----------
    path : Path
        The entry's absolute path.
    is_dir : bool
        Whether the entry is a directory.
    st_dev : int
        Device id.
    st_ino : int
        Inode number.
    mtime_ns : int
        Modification time in nanoseconds.
    block_size : int
        The entry's own block-allocated size (0 for directories).
    apparent_size : int
        The entry's own apparent size (0 for directories).
    agg_block_size : int
        Recursive block-allocated size (equals block_size for files).
    agg_apparent_size : int
        Recursive apparent size (equals apparent_size for files).
    """

    path: Path
    is_dir: bool
    st_dev: int
    st_ino: int
    mtime_ns: int
    block_size: int
    apparent_size: int
    agg_block_size: int
    agg_apparent_size: int


@runtime_checkable
class ScanObserver(Protocol):
    """
    Protocol for objects that observe scan progress.
    """

    def entry_scanned(self, record: ScanRecord) -> None:
        """
        Report that an entry has been visited during a scan.

        Parameters
        ----------
        record : ScanRecord
            The facts gathered for the visited entry.
        """
        ...


class CompositeObserver:
    """
    Fan an entry stream out to several observers.

    Parameters
    ----------
    observers : list of ScanObserver
        The observers to notify, in order.
    """

    def __init__(self, observers: list[ScanObserver]) -> None:
        self.observers = list(observers)

    def entry_scanned(self, record: ScanRecord) -> None:
        """
        Forward the record to every wrapped observer.

        Parameters
        ----------
        record : ScanRecord
            The record to forward.
        """
        for observer in self.observers:
            observer.entry_scanned(record)
