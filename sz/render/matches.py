"""
Renderer for a flat list of search matches.
"""

from __future__ import annotations

from rich.console import Console
from rich.table import Table

from sz.core.model import Entry
from sz.render.format import human_size


class MatchesRenderer:
    """
    Render matched entries as a size-sorted list with their paths.

    Used when a name filter is active: instead of a tree, the result is a flat
    list of matches (each with its full recursive size and path relative to the
    scan root), which answers "where are all the X, and how big are they".

    Parameters
    ----------
    console : Console
        The rich console to print to. Injected for testability and reuse.
    """

    def __init__(self, console: Console) -> None:
        self.console = console

    def build(self, root: Entry, matches: list[Entry]) -> Table:
        """
        Build a table of matches.

        Parameters
        ----------
        root : Entry
            The scanned root, used to show paths relative to it.
        matches : list of Entry
            The matching entries, already sorted largest first.

        Returns
        -------
        Table
            A rich table with size and path columns.
        """
        table = Table(box=None, pad_edge=False, header_style="bold")
        table.add_column("Size", justify="right", style="dim", no_wrap=True)
        table.add_column("Path")

        for entry in matches:
            table.add_row(human_size(entry.size), self._path(root, entry))

        if not matches:
            table.add_row("", "[dim](no matches)[/dim]")
        return table

    def render(self, root: Entry, matches: list[Entry]) -> None:
        """
        Build and print the matches table.

        Parameters
        ----------
        root : Entry
            The scanned root.
        matches : list of Entry
            The matching entries.
        """
        header = f"[bold]{root.path}[/bold]  [dim]{human_size(root.size)}[/dim]"
        self.console.print(header)
        self.console.print(self.build(root, matches))

    def _path(self, root: Entry, entry: Entry) -> str:
        """
        Format an entry's path relative to the scan root.

        Parameters
        ----------
        root : Entry
            The scanned root.
        entry : Entry
            The matched entry.

        Returns
        -------
        str
            Rich markup for the relative path, with directories styled.
        """
        try:
            rel = entry.path.relative_to(root.path).as_posix()
        except ValueError:
            rel = str(entry.path)
        if entry.is_dir:
            return f"[bold blue]{rel}/[/bold blue]"
        return rel
