"""
Tree renderer for a depth-limited hierarchy.
"""

from __future__ import annotations

from rich.console import Console
from rich.tree import Tree

from sz.core.model import Entry
from sz.render.format import human_size


class TreeRenderer:
    """
    Render a scanned hierarchy as a rich tree.

    The tree depth is whatever the scanner already materialized, so this renderer
    simply walks ``Entry.children``.

    Parameters
    ----------
    console : Console
        The rich console to print to. Injected for testability and reuse.
    """

    def __init__(self, console: Console) -> None:
        self.console = console

    def build(self, root: Entry) -> Tree:
        """
        Build a rich tree rooted at ``root``.

        Parameters
        ----------
        root : Entry
            The scanned root to render.

        Returns
        -------
        Tree
            A rich tree whose labels show size and name.
        """
        tree = Tree(self._label(root, is_root=True))
        for child in root.children:
            self._add(tree, child)
        return tree

    def render(self, root: Entry) -> None:
        """
        Build and print the tree for ``root``.

        Parameters
        ----------
        root : Entry
            The scanned root to render.
        """
        self.console.print(self.build(root))

    def _add(self, parent: Tree, entry: Entry) -> None:
        """
        Add ``entry`` (and its children) as a branch under ``parent``.

        Parameters
        ----------
        parent : Tree
            The branch to extend.
        entry : Entry
            The entry to add.
        """
        branch = parent.add(self._label(entry))
        for child in entry.children:
            self._add(branch, child)

    def _label(self, entry: Entry, is_root: bool = False) -> str:
        """
        Format a tree label of the form ``<size>  <name>``.

        Parameters
        ----------
        entry : Entry
            The entry to label.
        is_root : bool
            Whether this is the root label (shows the full path).

        Returns
        -------
        str
            Rich markup for the label.
        """
        size = f"[dim]{human_size(entry.size):>10}[/dim]"
        if is_root:
            return f"{size}  [bold]{entry.path}[/bold]"
        if entry.is_dir:
            return f"{size}  [bold blue]{entry.name}/[/bold blue]"
        return f"{size}  {entry.name}"
