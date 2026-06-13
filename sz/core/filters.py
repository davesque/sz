"""
Name filters used to select which entries appear in output.

Filters decide whether an entry's name matches; they never affect sizes. They
apply to any entry, file or directory, since they match against the basename.
"""

from __future__ import annotations

import re
from typing import Protocol, runtime_checkable


@runtime_checkable
class EntryFilter(Protocol):
    """
    Protocol for objects that decide whether an entry name matches.
    """

    def matches(self, name: str) -> bool:
        """
        Decide whether an entry with the given name is included.

        Parameters
        ----------
        name : str
            The entry's basename.

        Returns
        -------
        bool
            True if the entry should be shown.
        """
        ...


class RegexNameFilter:
    """
    Match entries whose basename matches a regular expression.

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

    def matches(self, name: str) -> bool:
        """
        Return whether the name matches the configured pattern.

        Parameters
        ----------
        name : str
            The entry's basename.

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

    def matches(self, name: str) -> bool:
        """
        Return whether the name satisfies every sub-filter.

        Parameters
        ----------
        name : str
            The entry's basename.

        Returns
        -------
        bool
            True if all sub-filters match (or there are none).
        """
        return all(f.matches(name) for f in self.filters)
