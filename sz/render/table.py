"""
Flat table renderer for a single directory level.
"""

from __future__ import annotations

from rich.console import Console
from rich.table import Table

from sz.core.model import Entry
from sz.render.format import human_size


class FlatTableRenderer:
    """
    Render a directory's immediate children as a size-sorted table.

    Parameters
    ----------
    console : Console
        The rich console to print to. Injected so tests and a future TUI can
        supply their own.
    """

    def __init__(self, console: Console) -> None:
        self.console = console

    def build(self, root: Entry) -> Table:
        """
        Build a table of ``root``'s immediate children.

        Parameters
        ----------
        root : Entry
            The scanned root whose children are listed.

        Returns
        -------
        Table
            A rich table with size and name columns.
        """
        table = Table(box=None, pad_edge=False, header_style="bold")
        table.add_column("Size", justify="right", style="dim", no_wrap=True)
        table.add_column("Name")

        for child in root.children:
            table.add_row(human_size(child.size), self._name(child))

        if not root.children:
            table.add_row("0 B", "[dim](empty)[/dim]")
        return table

    def render(self, root: Entry) -> None:
        """
        Build and print the table for ``root``.

        Parameters
        ----------
        root : Entry
            The scanned root to render.
        """
        header = f"[bold]{root.path}[/bold]  [dim]{human_size(root.size)}[/dim]"
        self.console.print(header)
        self.console.print(self.build(root))

    def _name(self, entry: Entry) -> str:
        """
        Format an entry's name, styling directories.

        Parameters
        ----------
        entry : Entry
            The entry to label.

        Returns
        -------
        str
            Rich markup for the entry name.
        """
        if entry.is_dir:
            return f"[bold blue]{entry.name}/[/bold blue]"
        return entry.name
