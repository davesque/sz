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

from sz.core.model import Entry
from sz.core.observer import ScanObserver, ScanRecord
from sz.core.stats import ScanStats

logger = logging.getLogger(__name__)


class Scanner:
    """
    Recursive disk-usage scanner.

    Builds a tree of entries with full recursive directory sizes. Display
    concerns (which entries to show, name and type filtering) live in the
    selection layer, not here: a scan always sums every file, so reported sizes
    are never affected by how the results are later filtered.

    Every entry visited is reported to the optional observer as a
    :class:`ScanRecord` carrying both size modes and identity metadata, so a
    single walk can feed both the display and the cache. ``max_depth`` only
    bounds how deep the returned :class:`Entry` tree is materialized; the walk
    visits (and reports) everything regardless.

    Parameters
    ----------
    max_depth : int or None
        How many levels of children to materialize. ``1`` keeps the root's
        immediate children (a flat listing); ``0`` keeps none (just the root);
        ``None`` materializes the whole tree.
    follow_symlinks : bool
        Whether to follow symlinked directories during traversal. Off by default
        to avoid cycles; a symlink is then counted as its own (link) size.
    apparent_size : bool
        If True, use apparent sizes (``st_size``) for the returned tree rather
        than allocated blocks (actual disk usage, like ``du``). Both sizes are
        always reported to the observer regardless of this flag.
    observer : ScanObserver or None
        Optional sink notified of each entry as it is visited.
    stats : ScanStats or None
        Optional tally for unreadable entries. Skips are counted here (and logged
        only at debug level) rather than warned about individually, so a noisy
        tree does not flood output. A fresh tally is created when none is given.
    """

    def __init__(
        self,
        max_depth: int | None = 1,
        follow_symlinks: bool = False,
        apparent_size: bool = False,
        observer: ScanObserver | None = None,
        stats: ScanStats | None = None,
    ) -> None:
        self.max_depth = max_depth
        self.follow_symlinks = follow_symlinks
        self.apparent_size = apparent_size
        self.observer = observer
        self.stats = stats if stats is not None else ScanStats()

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

        stat = self._stat_path(root)

        if not root.is_dir() or root.is_symlink():
            block, apparent = self._sizes(stat)
            self._report(root, False, stat, block, apparent, block, apparent)
            return Entry(path=root, size=self._pick(block, apparent), is_dir=False)

        agg_block, agg_apparent, children = self._walk(root, depth=0)
        self._report(root, True, stat, 0, 0, agg_block, agg_apparent)
        logger.debug(
            "scan complete: %d bytes across %d top-level entries",
            agg_block,
            len(children),
        )
        return Entry(
            path=root,
            size=self._pick(agg_block, agg_apparent),
            is_dir=True,
            children=children,
        )

    def _walk(self, path: Path, depth: int) -> tuple[int, int, list[Entry]]:
        """
        Recursively walk a directory, summing both size modes.

        Parameters
        ----------
        path : Path
            Directory to walk.
        depth : int
            Depth of ``path`` relative to the scan root (root is 0).

        Returns
        -------
        tuple of (int, int, list of Entry)
            The directory's recursive block and apparent sizes, and its
            materialized children (empty once ``depth`` reaches ``max_depth``).
        """
        materialize = self.max_depth is None or depth < self.max_depth
        agg_block = 0
        agg_apparent = 0
        children: list[Entry] = []

        try:
            scandir_it = os.scandir(path)
        except OSError as exc:
            logger.debug("cannot read directory %s: %s", path, exc)
            self.stats.record(exc)
            return agg_block, agg_apparent, children

        with scandir_it:
            while True:
                # Advancing the iterator issues the lazy readdir, which can itself
                # raise (e.g. ETIMEDOUT on a non-downloaded iCloud placeholder).
                # That error would escape the per-entry guard below, so catch it
                # here and stop reading this directory rather than aborting the
                # whole scan.
                try:
                    dir_entry = next(scandir_it)
                except StopIteration:
                    break
                except OSError as exc:
                    logger.debug("cannot read directory %s: %s", path, exc)
                    self.stats.record(exc)
                    break

                try:
                    is_dir = dir_entry.is_dir(follow_symlinks=self.follow_symlinks)
                    stat = dir_entry.stat(follow_symlinks=self.follow_symlinks)
                except OSError as exc:
                    logger.debug("cannot stat %s: %s", dir_entry.path, exc)
                    self.stats.record(exc)
                    continue

                child_path = Path(dir_entry.path)
                if is_dir:
                    sub_block, sub_apparent, sub_children = self._walk(
                        child_path, depth + 1
                    )
                    own_block = own_apparent = 0
                    rec_block, rec_apparent = sub_block, sub_apparent
                else:
                    own_block, own_apparent = self._sizes(stat)
                    rec_block, rec_apparent = own_block, own_apparent
                    sub_children = []

                agg_block += rec_block
                agg_apparent += rec_apparent
                self._report(
                    child_path,
                    is_dir,
                    stat,
                    own_block,
                    own_apparent,
                    rec_block,
                    rec_apparent,
                )
                if materialize:
                    children.append(
                        Entry(
                            path=child_path,
                            size=self._pick(rec_block, rec_apparent),
                            is_dir=is_dir,
                            children=sub_children,
                        )
                    )

        children.sort(key=lambda e: e.size, reverse=True)
        return agg_block, agg_apparent, children

    def _report(
        self,
        path: Path,
        is_dir: bool,
        stat: os.stat_result | None,
        block: int,
        apparent: int,
        agg_block: int,
        agg_apparent: int,
    ) -> None:
        """
        Emit a :class:`ScanRecord` to the observer, if one is attached.

        Parameters
        ----------
        path : Path
            The entry's path.
        is_dir : bool
            Whether the entry is a directory.
        stat : os.stat_result or None
            The entry's stat result, or None if it could not be stat-ed.
        block : int
            The entry's own block size.
        apparent : int
            The entry's own apparent size.
        agg_block : int
            The entry's recursive block size.
        agg_apparent : int
            The entry's recursive apparent size.
        """
        if self.observer is None:
            return
        self.observer.entry_scanned(
            ScanRecord(
                path=path,
                is_dir=is_dir,
                st_dev=stat.st_dev if stat is not None else 0,
                st_ino=stat.st_ino if stat is not None else 0,
                mtime_ns=stat.st_mtime_ns if stat is not None else 0,
                block_size=block,
                apparent_size=apparent,
                agg_block_size=agg_block,
                agg_apparent_size=agg_apparent,
            )
        )

    def _stat_path(self, path: Path) -> os.stat_result | None:
        """
        Stat a path, returning None on error.

        Parameters
        ----------
        path : Path
            The path to stat.

        Returns
        -------
        os.stat_result or None
            The stat result, or None if it could not be read.
        """
        try:
            return path.stat(follow_symlinks=self.follow_symlinks)
        except OSError as exc:
            logger.debug("cannot stat %s: %s", path, exc)
            self.stats.record(exc)
            return None

    def _sizes(self, stat: os.stat_result | None) -> tuple[int, int]:
        """
        Return (block_size, apparent_size) for a stat result.

        Parameters
        ----------
        stat : os.stat_result or None
            The stat result, or None.

        Returns
        -------
        tuple of (int, int)
            Block-allocated size and apparent size (both 0 if stat is None).
        """
        if stat is None:
            return 0, 0
        apparent = stat.st_size
        blocks = getattr(stat, "st_blocks", None)
        block = apparent if blocks is None else blocks * 512
        return block, apparent

    def _pick(self, block: int, apparent: int) -> int:
        """
        Choose the size for the returned tree per the configured mode.

        Parameters
        ----------
        block : int
            Block-allocated size.
        apparent : int
            Apparent size.

        Returns
        -------
        int
            ``apparent`` when in apparent-size mode, otherwise ``block``.
        """
        return apparent if self.apparent_size else block
