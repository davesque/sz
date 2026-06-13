"""
Command-line interface for sz.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Annotated

import typer

from sz.logging import configure_logging

logger = logging.getLogger(__name__)

app = typer.Typer(
    name="sz",
    help="A nicer, more powerful du: explore where disk space is being used.",
    no_args_is_help=True,
    add_completion=False,
)


@app.callback()
def main() -> None:
    """
    sz command-line entry point.
    """


@app.command(help="Scan a path and report where disk space is being used.")
def scan(
    path: Annotated[
        Path,
        typer.Argument(help="File or directory to scan."),
    ] = Path("."),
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
    verbose : bool
        Whether to enable debug logging.
    """
    configure_logging(verbose=verbose)
    raise NotImplementedError
