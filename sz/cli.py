"""
Command-line interface for sz.
"""

from __future__ import annotations

import logging
from contextlib import nullcontext
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console

from sz.core import (
    EntryKind,
    RegexNameFilter,
    Scanner,
    collect_matches,
    filter_tree_by_kind,
)
from sz.logging import configure_logging
from sz.render import (
    FlatTableRenderer,
    MatchesRenderer,
    RichScanProgress,
    TreeRenderer,
)

logger = logging.getLogger(__name__)

app = typer.Typer(add_completion=False)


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
    verbose : bool
        Whether to enable debug logging.
    """
    configure_logging(verbose=verbose)
    console = Console()

    # Draw progress on stderr so piped stdout stays clean, and only when it is a
    # live terminal. In verbose mode the debug logs provide visibility instead,
    # and a live display would clash with them on the same stream.
    err_console = Console(stderr=True)
    progress = (
        RichScanProgress(err_console)
        if err_console.is_terminal and not verbose
        else None
    )

    searching = name is not None
    # A name search spans the whole tree by default; --depth bounds it. A plain
    # listing defaults to immediate children (a flat table).
    max_depth = depth if (depth is not None or searching) else 1
    scanner = Scanner(
        max_depth=max_depth,
        apparent_size=apparent,
        observer=progress,
    )

    logger.debug("scanning %s", path)
    with progress if progress is not None else nullcontext():
        root = scanner.scan(path)

    if searching:
        matches = collect_matches(root, RegexNameFilter(name), kind)
        MatchesRenderer(console).render(root, matches)
    else:
        view = filter_tree_by_kind(root, kind)
        if depth is None:
            FlatTableRenderer(console).render(view)
        else:
            TreeRenderer(console).render(view)
