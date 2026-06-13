"""
UI-agnostic core for sz: the filesystem model, filters, scanner, and selection.

Nothing in this package imports a presentation library, so it can be reused
unchanged by the CLI, a future TUI, or any other front end.
"""

from sz.core.filters import (
    CompositeFilter,
    EntryFilter,
    RegexNameFilter,
)
from sz.core.model import Entry, EntryKind
from sz.core.observer import ScanObserver
from sz.core.scanner import Scanner
from sz.core.select import collect_matches, filter_tree_by_kind, kind_matches

__all__ = [
    "CompositeFilter",
    "Entry",
    "EntryFilter",
    "EntryKind",
    "RegexNameFilter",
    "ScanObserver",
    "Scanner",
    "collect_matches",
    "filter_tree_by_kind",
    "kind_matches",
]
