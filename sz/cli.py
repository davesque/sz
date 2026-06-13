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

from sz.core import EntryFilter, EntryKind, RegexNameFilter, Scanner
from sz.logging import configure_logging
from sz.render import FlatTableRenderer, RichScanProgress, TreeRenderer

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
            min=1,
            help="Traverse this many levels and render a tree (omit for a flat list).",
        ),
    ] = None,
    name: Annotated[
        str | None,
        typer.Option(
            "--name", "-n", help="Only include files whose name matches this regex."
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

    Parameters
    ----------
    path : Path
        The file or directory to scan.
    depth : int or None
        Tree traversal depth; ``None`` yields a flat table.
    name : str or None
        Optional regex matched against file basenames.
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

    file_filter = build_filter(name=name)
    scanner = Scanner(
        max_depth=depth if depth is not None else 1,
        file_filter=file_filter,
        kind=kind,
        apparent_size=apparent,
        observer=progress,
    )

    logger.debug("scanning %s", path)
    with progress if progress is not None else nullcontext():
        root = scanner.scan(path)

    if depth is None:
        FlatTableRenderer(console).render(root)
    else:
        TreeRenderer(console).render(root)


def build_filter(name: str | None) -> EntryFilter | None:
    """
    Build a file filter from CLI options.

    Parameters
    ----------
    name : str or None
        Optional regex for the filename.

    Returns
    -------
    EntryFilter or None
        A name filter, or ``None`` when no filtering was requested (so that
        empty directories are still shown).
    """
    if name is None:
        return None
    return RegexNameFilter(name)
