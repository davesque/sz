"""
Observer hook for reporting scan progress.

The scanner reports each entry it visits to an optional observer. This keeps the
core free of any presentation dependency: the CLI supplies a rich-based sink, and
a future TUI can supply its own, without the scanner knowing about either.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, runtime_checkable


@runtime_checkable
class ScanObserver(Protocol):
    """
    Protocol for objects that observe scan progress.
    """

    def entry_scanned(self, path: Path, is_dir: bool, size: int) -> None:
        """
        Report that an entry has been visited during a scan.

        Parameters
        ----------
        path : Path
            The entry that was visited.
        is_dir : bool
            Whether the entry is a directory.
        size : int
            The entry's size in bytes (recursive for directories).
        """
        ...
