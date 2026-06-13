"""
Logging configuration for sz.
"""

import logging

from rich.logging import RichHandler


def configure_logging(verbose: bool = False) -> None:
    """
    Configure root logging with a Rich handler.

    Parameters
    ----------
    verbose : bool
        If True, set the level to DEBUG; otherwise INFO.
    """
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(message)s",
        datefmt="[%X]",
        handlers=[RichHandler(rich_tracebacks=True, show_path=verbose)],
    )
