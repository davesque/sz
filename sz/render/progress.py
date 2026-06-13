"""
Live scan-progress display backed by rich.
"""

from __future__ import annotations

from pathlib import Path
from types import TracebackType

from rich.console import Console
from rich.progress import (
    Progress,
    SpinnerColumn,
    TaskID,
    TextColumn,
    TimeElapsedColumn,
)

from sz.render.format import human_size

# Rebuild the description at most every Nth entry to keep the per-entry cost
# negligible on very large trees; the live display still updates many times a
# second, which is all a human perceives.
UPDATE_EVERY = 64


class RichScanProgress:
    """
    Show a live spinner with running counts while a scan is in progress.

    Implements :class:`sz.core.observer.ScanObserver`. The total work is unknown
    until the walk completes, so this shows an indeterminate spinner plus live
    counts (files, directories, bytes) rather than a percentage bar. Used as a
    context manager around the scan; the display is transient and clears itself
    on exit, leaving only the final output.

    Parameters
    ----------
    console : Console
        The console to draw on (typically a stderr console so the progress does
        not pollute piped stdout).
    """

    def __init__(self, console: Console) -> None:
        self.files = 0
        self.dirs = 0
        self.total = 0
        self._since_update = 0
        self._progress = Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            TimeElapsedColumn(),
            console=console,
            transient=True,
        )
        self._task_id: TaskID | None = None

    def __enter__(self) -> RichScanProgress:
        """
        Start the live display.

        Returns
        -------
        RichScanProgress
            This observer, ready to receive scan events.
        """
        self._progress.start()
        self._task_id = self._progress.add_task(self._description(), total=None)
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """
        Stop and clear the live display.

        Parameters
        ----------
        exc_type : type of BaseException or None
            Exception type, if one is propagating.
        exc : BaseException or None
            Exception instance, if any.
        tb : TracebackType or None
            Traceback, if any.
        """
        self._progress.stop()

    def entry_scanned(self, path: Path, is_dir: bool, size: int) -> None:
        """
        Update the running counts for a visited entry.

        Parameters
        ----------
        path : Path
            The entry that was visited (unused; present for the protocol).
        is_dir : bool
            Whether the entry is a directory.
        size : int
            The entry's size in bytes; only files contribute to the byte total
            (directory sizes are sums of their files and would double-count).
        """
        if is_dir:
            self.dirs += 1
        else:
            self.files += 1
            self.total += size

        self._since_update += 1
        if self._task_id is not None and self._since_update >= UPDATE_EVERY:
            self._since_update = 0
            self._progress.update(self._task_id, description=self._description())

    def _description(self) -> str:
        """
        Build the progress description string from the current counts.

        Returns
        -------
        str
            A human-readable summary of scan progress so far.
        """
        return (
            f"Scanning... {self.files} files, {self.dirs} dirs, "
            f"{human_size(self.total)}"
        )
