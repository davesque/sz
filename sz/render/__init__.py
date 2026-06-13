"""
Presentation layer for sz: rich-based renderers for the CLI.

These modules turn a scanned :class:`sz.core.model.Entry` tree into terminal
output. They are the only part of sz that depends on ``rich``; the core stays
presentation-free so other front ends (e.g. a TUI) can reuse it.
"""

from sz.render.format import human_size
from sz.render.matches import MatchesRenderer
from sz.render.progress import RichScanProgress
from sz.render.table import FlatTableRenderer
from sz.render.tree import TreeRenderer

__all__ = [
    "FlatTableRenderer",
    "MatchesRenderer",
    "RichScanProgress",
    "TreeRenderer",
    "human_size",
]
