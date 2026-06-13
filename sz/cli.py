"""
Command-line interface for sz.
"""

from __future__ import annotations

import logging
import os
import time
from contextlib import nullcontext
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console

from sz.core import (
    EntryKind,
    RegexNameFilter,
    Scanner,
    ScanStats,
    collect_matches,
    filter_tree_by_kind,
)
from sz.core.cache import (
    CachedScanner,
    FseventsChangeSource,
    SqliteCacheStore,
    fsevents_available,
)
from sz.core.model import Entry
from sz.logging import configure_logging
from sz.render import (
    FlatTableRenderer,
    MatchesRenderer,
    RichScanProgress,
    TreeRenderer,
)

logger = logging.getLogger(__name__)

app = typer.Typer(add_completion=False)


def default_cache_path() -> Path:
    """
    Return the path to the on-disk cache database, creating its directory.

    Honors the ``SZ_CACHE_DB`` environment variable as an override; otherwise
    uses ``~/.cache/sz/cache.db``.

    Returns
    -------
    Path
        The cache database path.
    """
    override = os.environ.get("SZ_CACHE_DB")
    db_path = Path(override) if override else Path.home() / ".cache" / "sz" / "cache.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return db_path


@app.command(help="A nicer, more powerful du: explore where disk space is being used.")
def scan(
    path: Annotated[
        Path,
        typer.Argument(help="File or directory to scan."),
    ] = Path("."),
    depth: Annotated[
        int | None,
        typer.Option(
            "--depth",
            "-d",
            min=0,
            help="Levels to traverse (0 shows only the total). Bounds a --name search.",
        ),
    ] = None,
    name: Annotated[
        str | None,
        typer.Option(
            "--name",
            "-n",
            help="Search: list entries whose name matches this regex, with sizes.",
        ),
    ] = None,
    kind: Annotated[
        EntryKind,
        typer.Option(
            "--type",
            "-t",
            help="Restrict the listing to files or directories.",
        ),
    ] = EntryKind.ALL,
    apparent: Annotated[
        bool,
        typer.Option(
            "--apparent", help="Use apparent size (st_size) instead of disk blocks."
        ),
    ] = False,
    cache: Annotated[
        bool,
        typer.Option(
            "--cache/--no-cache",
            help="Use the incremental scan cache (macOS FSEvents) when available.",
        ),
    ] = True,
    rescan: Annotated[
        bool,
        typer.Option("--rescan", help="Force a full rescan, ignoring the cache."),
    ] = False,
    cache_ttl: Annotated[
        int,
        typer.Option(
            "--cache-ttl",
            min=0,
            help="Seconds before the cache is fully rescanned as a backstop.",
        ),
    ] = 3600,
    verbose: Annotated[
        bool,
        typer.Option("--verbose", "-v", help="Enable debug logging."),
    ] = False,
) -> None:
    """
    Scan a path and report where disk space is being used.

    Sizes are always full recursive directory sizes. ``--name`` and ``--type``
    select what is listed, never what counts toward a size.

    Parameters
    ----------
    path : Path
        The file or directory to scan.
    depth : int or None
        Search/traversal depth. ``0`` shows only the root total. Bounds a
        ``--name`` search; without ``--name`` a value switches the plain listing
        from a flat table to a tree.
    name : str or None
        Optional regex matched against entry basenames. Triggers search mode.
    kind : EntryKind
        Which kinds of entry to list (all, files only, or directories only).
    apparent : bool
        Whether to report apparent size rather than allocated blocks.
    cache : bool
        Whether to use the incremental cache when a change feed is available.
    rescan : bool
        Whether to force a full rescan, ignoring any cached state.
    cache_ttl : int
        Backstop TTL in seconds before a full rescan is forced.
    verbose : bool
        Whether to enable debug logging.
    """
    configure_logging(verbose=verbose)
    console = Console()
    err_console = Console(stderr=True)
    show_progress = err_console.is_terminal and not verbose

    searching = name is not None
    # A name search spans the whole tree by default; --depth bounds it. A plain
    # listing defaults to immediate children (a flat table).
    max_depth = depth if (depth is not None or searching) else 1

    root = scan_tree(
        path=path,
        max_depth=max_depth,
        apparent=apparent,
        use_cache=cache,
        rescan=rescan,
        cache_ttl=cache_ttl,
        err_console=err_console,
        show_progress=show_progress,
    )

    if searching:
        matches = collect_matches(root, RegexNameFilter(name), kind)
        MatchesRenderer(console).render(root, matches)
    else:
        view = filter_tree_by_kind(root, kind)
        if depth is None:
            FlatTableRenderer(console).render(view)
        else:
            TreeRenderer(console).render(view)


def scan_tree(
    path: Path,
    max_depth: int | None,
    apparent: bool,
    use_cache: bool,
    rescan: bool,
    cache_ttl: int,
    err_console: Console,
    show_progress: bool,
) -> Entry:
    """
    Scan a path with the cache when possible, otherwise a plain scan.

    Parameters
    ----------
    path : Path
        The path to scan.
    max_depth : int or None
        Display depth for the returned tree.
    apparent : bool
        Whether to report apparent sizes.
    use_cache : bool
        Whether caching was requested.
    rescan : bool
        Whether to force a full rescan.
    cache_ttl : int
        Backstop TTL in seconds.
    err_console : Console
        The stderr console for progress.
    show_progress : bool
        Whether to display a progress spinner.

    Returns
    -------
    Entry
        The scanned tree.
    """
    progress_factory = (
        (lambda: RichScanProgress(err_console)) if show_progress else None
    )
    stats = ScanStats()

    if use_cache and fsevents_available():
        logger.debug("scanning %s with cache", path)
        store = SqliteCacheStore(default_cache_path())
        try:
            cached = CachedScanner(
                store=store,
                change_source=FseventsChangeSource(),
                now_ns=time.time_ns,
                ttl_ns=cache_ttl * 1_000_000_000,
                progress_factory=progress_factory,
                stats=stats,
            )
            result = cached.scan(
                path, max_depth=max_depth, apparent=apparent, force=rescan
            )
        finally:
            store.close()
    else:
        logger.debug("scanning %s without cache", path)
        progress = progress_factory() if progress_factory is not None else None
        scanner = Scanner(
            max_depth=max_depth,
            apparent_size=apparent,
            observer=progress,
            stats=stats,
        )
        with progress if progress is not None else nullcontext():
            result = scanner.scan(path)

    report_skipped(stats, err_console)
    return result


def report_skipped(stats: ScanStats, err_console: Console) -> None:
    """
    Print a one-line summary of skipped entries, if any, to stderr.

    Printed after the scan completes so it never interleaves with the live
    progress display. Per-entry detail is available at debug level (``-v``).

    Parameters
    ----------
    stats : ScanStats
        The tally collected during the scan.
    err_console : Console
        The stderr console to print to.
    """
    if stats.total:
        err_console.print(
            f"[dim]{stats.summary()}; re-run with -v for details.[/dim]"
        )
