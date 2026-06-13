"""
File filters used to scope a scan.

Filters decide whether an individual file contributes to the scan. They apply to
files only; directories are always traversed so their recursive sizes stay
accurate, and a directory is surfaced in the output only when it contains
matching files (see the scanner's pruning behavior).
"""

from __future__ import annotations

import re
from typing import Protocol, runtime_checkable


@runtime_checkable
class EntryFilter(Protocol):
    """
    Protocol for objects that decide whether a file is included in a scan.
    """

    def matches_file(self, name: str) -> bool:
        """
        Decide whether a file with the given name is included.

        Parameters
        ----------
        name : str
            The file's basename.

        Returns
        -------
        bool
            True if the file should contribute to the scan.
        """
        ...


class RegexNameFilter:
    """
    Match files whose basename matches a regular expression.

    Parameters
    ----------
    pattern : str
        A regular expression, applied with :func:`re.search` against the
        basename (so it matches anywhere unless anchored).
    flags : int
        Optional flags passed through to :func:`re.compile`.
    """

    def __init__(self, pattern: str, flags: int = 0) -> None:
        self.pattern = re.compile(pattern, flags)

    def matches_file(self, name: str) -> bool:
        """
        Return whether the name matches the configured pattern.

        Parameters
        ----------
        name : str
            The file's basename.

        Returns
        -------
        bool
            True if the pattern is found in the name.
        """
        return self.pattern.search(name) is not None


class CompositeFilter:
    """
    Combine several filters with logical AND.

    Parameters
    ----------
    filters : list of EntryFilter
        Sub-filters that must all match. An empty list matches everything.
    """

    def __init__(self, filters: list[EntryFilter]) -> None:
        self.filters = list(filters)

    def matches_file(self, name: str) -> bool:
        """
        Return whether the name satisfies every sub-filter.

        Parameters
        ----------
        name : str
            The file's basename.

        Returns
        -------
        bool
            True if all sub-filters match (or there are none).
        """
        return all(f.matches_file(name) for f in self.filters)
