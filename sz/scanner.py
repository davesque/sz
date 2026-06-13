"""
Filesystem scanning core for sz.

Holds the disk-usage traversal logic, kept separate from the CLI so it can be
exercised directly in tests without invoking the command-line layer.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)


@dataclass
class Entry:
    """
    A single scanned filesystem node and its aggregate size.

    Parameters
    ----------
    path : Path
        Absolute path of this entry.
    size : int
        Total size in bytes (the file's own size, or the recursive sum for a
        directory).
    is_dir : bool
        Whether this entry is a directory.
    children : list of Entry
        Immediate children, populated only for directories.
    """

    path: Path
    size: int
    is_dir: bool
    children: list[Entry] = field(default_factory=list)


@dataclass
class Scanner:
    """
    Recursive disk-usage scanner.

    Parameters
    ----------
    follow_symlinks : bool
        Whether to follow symlinked directories during traversal.
    apparent_size : bool
        If True, report file sizes as reported by ``stat`` rather than the
        number of allocated blocks.
    """

    follow_symlinks: bool = False
    apparent_size: bool = False

    def scan(self, root: Path) -> Entry:
        """
        Scan a path and return its usage tree.

        Parameters
        ----------
        root : Path
            The file or directory to scan.

        Returns
        -------
        Entry
            The root entry, with children populated for directories.
        """
        raise NotImplementedError
