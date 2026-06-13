"""
Recursive disk-usage scanner built on :func:`os.scandir`.

``os.scandir`` is the C-accelerated primitive that :func:`os.walk` is built on.
Its ``DirEntry`` objects cache the data from a single ``readdir`` and reuse it
for ``is_dir``/``stat``, avoiding the extra stat call that
``pathlib.Path.iterdir()`` + ``Path.stat()`` would incur per entry.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from sz.core.filters import EntryFilter
from sz.core.model import Entry, EntryKind
from sz.core.observer import ScanObserver

logger = logging.getLogger(__name__)


class Scanner:
    """
    Recursive disk-usage scanner.

    Directory sizes are always computed from a full recursive walk so they match
    real disk usage, regardless of ``max_depth``. ``max_depth`` only bounds how
    deep the returned :class:`Entry` tree is *materialized* for display; deeper
    levels still contribute to their ancestors' sizes.

    Parameters
    ----------
    max_depth : int or None
        How many levels of children to materialize. ``1`` keeps the root's
        immediate children (a flat listing); ``None`` materializes the whole
        tree.
    file_filter : EntryFilter or None
        If given, only matching files contribute to sizes, and directories with
        no matching content are pruned from the output. Use this to scope by
        filename, including by extension via a suitable regex.
    kind : EntryKind
        Which kinds of entry to show in the output. Directory sizes are always
        computed from their files; this only controls which entries are listed,
        so ``EntryKind.DIR`` yields a directory-only view with accurate sizes.
    follow_symlinks : bool
        Whether to follow symlinked directories during traversal. Off by default
        to avoid cycles; a symlink is then counted as its own (link) size.
    apparent_size : bool
        If True, use the file's ``st_size`` (apparent size) rather than the
        number of allocated 512-byte blocks (actual disk usage, like ``du``).
    observer : ScanObserver or None
        Optional sink notified of each entry as it is visited, for progress
        reporting. Kept abstract so the core stays presentation-free.
    """

    def __init__(
        self,
        max_depth: int | None = 1,
        file_filter: EntryFilter | None = None,
        kind: EntryKind = EntryKind.ALL,
        follow_symlinks: bool = False,
        apparent_size: bool = False,
        observer: ScanObserver | None = None,
    ) -> None:
        self.max_depth = max_depth
        self.file_filter = file_filter
        self.kind = kind
        self.follow_symlinks = follow_symlinks
        self.apparent_size = apparent_size
        self.observer = observer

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
            The root entry, with children populated for directories down to
            ``max_depth``.
        """
        root = Path(root).resolve()
        logger.debug("scanning %s (max_depth=%s)", root, self.max_depth)

        if not root.is_dir() or root.is_symlink():
            size = self._path_size(root)
            return Entry(path=root, size=size, is_dir=False)

        total, children = self._walk(root, depth=0)
        logger.debug(
            "scan complete: %d bytes across %d top-level entries", total, len(children)
        )
        return Entry(path=root, size=total, is_dir=True, children=children)

    def _walk(self, path: Path, depth: int) -> tuple[int, list[Entry]]:
        """
        Recursively walk a directory, summing sizes and materializing children.

        Parameters
        ----------
        path : Path
            Directory to walk.
        depth : int
            Depth of ``path`` relative to the scan root (root is 0).

        Returns
        -------
        tuple of (int, list of Entry)
            The directory's recursive size and its materialized children (empty
            once ``depth`` reaches ``max_depth``).
        """
        materialize = self.max_depth is None or depth < self.max_depth
        total = 0
        children: list[Entry] = []

        try:
            scandir_it = os.scandir(path)
        except OSError as exc:
            logger.warning("cannot read directory %s: %s", path, exc)
            return total, children

        with scandir_it:
            for dir_entry in scandir_it:
                try:
                    is_dir = dir_entry.is_dir(follow_symlinks=self.follow_symlinks)
                except OSError as exc:
                    logger.warning("cannot stat %s: %s", dir_entry.path, exc)
                    continue

                if is_dir:
                    sub_total, sub_children = self._walk(
                        Path(dir_entry.path), depth + 1
                    )
                    total += sub_total
                    if self.observer is not None:
                        self.observer.entry_scanned(
                            Path(dir_entry.path), is_dir=True, size=sub_total
                        )
                    show = self.kind in (EntryKind.ALL, EntryKind.DIR)
                    if materialize and show and not self._prune(sub_total):
                        children.append(
                            Entry(
                                path=Path(dir_entry.path),
                                size=sub_total,
                                is_dir=True,
                                children=sub_children,
                            )
                        )
                else:
                    if (
                        self.file_filter is not None
                        and not self.file_filter.matches_file(dir_entry.name)
                    ):
                        continue
                    size = self._entry_size(dir_entry)
                    total += size
                    if self.observer is not None:
                        self.observer.entry_scanned(
                            Path(dir_entry.path), is_dir=False, size=size
                        )
                    show = self.kind in (EntryKind.ALL, EntryKind.FILE)
                    if materialize and show:
                        children.append(
                            Entry(path=Path(dir_entry.path), size=size, is_dir=False)
                        )

        children.sort(key=lambda e: e.size, reverse=True)
        return total, children

    def _prune(self, size: int) -> bool:
        """
        Decide whether a directory should be omitted from the output.

        Empty directories are kept during a normal scan but hidden when a filter
        is active, so filtered results show only paths with matching content.

        Parameters
        ----------
        size : int
            The directory's recursive matching size.

        Returns
        -------
        bool
            True if the directory should be pruned.
        """
        return self.file_filter is not None and size == 0

    def _entry_size(self, dir_entry: os.DirEntry[str]) -> int:
        """
        Compute a file's size according to the configured mode.

        Parameters
        ----------
        dir_entry : os.DirEntry
            The scandir entry for the file.

        Returns
        -------
        int
            Size in bytes (apparent, or block-allocated).
        """
        try:
            stat = dir_entry.stat(follow_symlinks=self.follow_symlinks)
        except OSError as exc:
            logger.warning("cannot stat %s: %s", dir_entry.path, exc)
            return 0
        return self._stat_size(stat)

    def _path_size(self, path: Path) -> int:
        """
        Compute the size of a single path (used for non-directory roots).

        Parameters
        ----------
        path : Path
            The path to size.

        Returns
        -------
        int
            Size in bytes, or 0 if the path cannot be stat-ed.
        """
        try:
            stat = path.stat(follow_symlinks=self.follow_symlinks)
        except OSError as exc:
            logger.warning("cannot stat %s: %s", path, exc)
            return 0
        return self._stat_size(stat)

    def _stat_size(self, stat: os.stat_result) -> int:
        """
        Derive a size from a stat result per the configured mode.

        Parameters
        ----------
        stat : os.stat_result
            The stat result.

        Returns
        -------
        int
            Apparent size, or block-allocated size when available.
        """
        if self.apparent_size:
            return stat.st_size
        blocks = getattr(stat, "st_blocks", None)
        if blocks is None:
            return stat.st_size
        return blocks * 512
