"""
Selection: turn a fully-sized scan tree into what should be displayed.

The scanner produces a tree with full recursive sizes. Selection applies the
display filters (entry name and kind) without ever touching sizes, so a matched
directory is shown with its complete recursive size. Two shapes are produced:

- a flat, size-sorted list of matches (used when a name filter is active, the
  "find all the X dirs and show their sizes" case), and
- a kind-filtered copy of the tree (used for the plain table and tree views).
"""

from __future__ import annotations

from sz.core.filters import EntryFilter
from sz.core.model import Entry, EntryKind


def kind_matches(entry: Entry, kind: EntryKind) -> bool:
    """
    Return whether an entry is of the requested kind.

    Parameters
    ----------
    entry : Entry
        The entry to test.
    kind : EntryKind
        The kind to require (ALL accepts anything).

    Returns
    -------
    bool
        True if the entry matches the kind.
    """
    if kind is EntryKind.ALL:
        return True
    if kind is EntryKind.DIR:
        return entry.is_dir
    return not entry.is_dir


def collect_matches(
    root: Entry,
    name_filter: EntryFilter | None,
    kind: EntryKind,
) -> list[Entry]:
    """
    Collect every entry under root matching the name filter and kind.

    Parameters
    ----------
    root : Entry
        The scanned root. The root itself is never included.
    name_filter : EntryFilter or None
        Name matcher applied to each entry's basename; None matches all names.
    kind : EntryKind
        Restrict matches to this kind.

    Returns
    -------
    list of Entry
        Matching entries with their full recursive sizes, sorted largest first.
    """
    matches: list[Entry] = []

    def visit(entry: Entry, is_root: bool) -> None:
        if not is_root and kind_matches(entry, kind):
            if name_filter is None or name_filter.matches(entry.name):
                matches.append(entry)
        for child in entry.children:
            visit(child, False)

    visit(root, True)
    matches.sort(key=lambda e: e.size, reverse=True)
    return matches


def filter_tree_by_kind(root: Entry, kind: EntryKind) -> Entry:
    """
    Return a copy of the tree keeping only entries of the requested kind.

    Directories that do not match the kind are kept when they still contain kept
    descendants, so the path to a shown entry stays visible. Sizes are unchanged.

    Parameters
    ----------
    root : Entry
        The scanned root.
    kind : EntryKind
        The kind to keep (ALL returns the tree unchanged).

    Returns
    -------
    Entry
        A new root whose children are pruned to the requested kind.
    """

    def rebuild(entry: Entry) -> Entry:
        kept: list[Entry] = []
        for child in entry.children:
            if child.is_dir:
                rebuilt = rebuild(child)
                if kind_matches(rebuilt, kind) or rebuilt.children:
                    kept.append(rebuilt)
            elif kind_matches(child, kind):
                kept.append(child)
        return Entry(
            path=entry.path,
            size=entry.size,
            is_dir=entry.is_dir,
            children=kept,
        )

    if kind is EntryKind.ALL:
        return root
    return rebuild(root)
