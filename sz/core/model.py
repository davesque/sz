"""
Data model for scanned filesystem entries.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path


class EntryKind(str, Enum):
    """
    Which kinds of entry to include in output.

    Values
    ------
    ALL
        Show both files and directories.
    FILE
        Show only files.
    DIR
        Show only directories.
    """

    ALL = "all"
    FILE = "file"
    DIR = "dir"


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
        Immediate children, populated only for directories and only down to the
        scanner's configured depth.
    """

    path: Path
    size: int
    is_dir: bool
    children: list[Entry] = field(default_factory=list)

    @property
    def name(self) -> str:
        """
        Display name of this entry (its final path component).

        Returns
        -------
        str
            The basename, or the full path for filesystem roots that have no
            final component (e.g. ``/``).
        """
        return self.path.name or str(self.path)
