"""
Counters for entries a scan could not read.

Unreadable entries (permission-protected directories, cloud-only placeholders
that time out) are common when scanning a home directory. Logging each one
floods the output and disrupts the live progress display, so the scanner tallies
them here by reason and the caller reports a single summary line instead.
"""

from __future__ import annotations

import errno
from dataclasses import dataclass


@dataclass
class ScanStats:
    """
    Running tally of entries skipped during a scan, grouped by reason.

    Parameters
    ----------
    permission_denied : int
        Entries skipped because access was denied (``EACCES``/``EPERM``).
    timed_out : int
        Entries skipped because the operation timed out (``ETIMEDOUT``), e.g. a
        non-downloaded iCloud placeholder.
    other : int
        Entries skipped for any other reason.
    """

    permission_denied: int = 0
    timed_out: int = 0
    other: int = 0

    @property
    def total(self) -> int:
        """
        Return the total number of skipped entries.

        Returns
        -------
        int
            The sum across all reasons.
        """
        return self.permission_denied + self.timed_out + self.other

    def record(self, exc: OSError) -> None:
        """
        Tally an ``OSError`` by its kind.

        Parameters
        ----------
        exc : OSError
            The error raised while reading or statting an entry.
        """
        if isinstance(exc, PermissionError) or exc.errno in (errno.EACCES, errno.EPERM):
            self.permission_denied += 1
        elif isinstance(exc, TimeoutError) or exc.errno == errno.ETIMEDOUT:
            self.timed_out += 1
        else:
            self.other += 1

    def summary(self) -> str:
        """
        Return a one-line human summary, or the empty string if nothing skipped.

        Returns
        -------
        str
            A message like ``"Skipped 139 entries (137 permission denied, 2
            timed out)"``, or ``""`` when no entries were skipped.
        """
        if not self.total:
            return ""
        parts: list[str] = []
        if self.permission_denied:
            parts.append(f"{self.permission_denied} permission denied")
        if self.timed_out:
            parts.append(f"{self.timed_out} timed out")
        if self.other:
            parts.append(f"{self.other} unreadable")
        noun = "entry" if self.total == 1 else "entries"
        return f"Skipped {self.total} {noun} ({', '.join(parts)})"
