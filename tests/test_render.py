"""
Tests for sz.render renderers.
"""

from io import StringIO
from pathlib import Path

from rich.console import Console

from sz.core.model import Entry
from sz.render.matches import MatchesRenderer
from sz.render.table import FlatTableRenderer
from sz.render.tree import TreeRenderer


def make_console() -> tuple[Console, StringIO]:
    """
    Build a non-terminal console that writes to an in-memory buffer.

    Returns
    -------
    tuple of (Console, StringIO)
        The console and the buffer capturing its output.
    """
    buffer = StringIO()
    console = Console(file=buffer, force_terminal=False, width=100)
    return console, buffer


def sample_tree() -> Entry:
    """
    Build a small two-level Entry tree for rendering.

    Returns
    -------
    Entry
        A root directory with a file and a subdirectory containing a file.
    """
    nested = Entry(path=Path("/root/sub/inner.py"), size=300, is_dir=False)
    sub = Entry(path=Path("/root/sub"), size=300, is_dir=True, children=[nested])
    big = Entry(path=Path("/root/big.bin"), size=2048, is_dir=False)
    return Entry(path=Path("/root"), size=2348, is_dir=True, children=[big, sub])


def test_flat_table_lists_children_with_sizes():
    console, buffer = make_console()
    FlatTableRenderer(console).render(sample_tree())
    out = buffer.getvalue()
    assert "big.bin" in out
    assert "sub/" in out
    assert "2.0 KiB" in out


def test_flat_table_header_shows_total():
    console, buffer = make_console()
    FlatTableRenderer(console).render(sample_tree())
    out = buffer.getvalue()
    # The root total appears next to the path at the top.
    assert "/root" in out
    assert "2.3 KiB" in out


def test_flat_table_handles_empty_directory():
    console, buffer = make_console()
    empty = Entry(path=Path("/root"), size=0, is_dir=True, children=[])
    FlatTableRenderer(console).render(empty)
    assert "(empty)" in buffer.getvalue()


def test_tree_shows_nested_entries():
    console, buffer = make_console()
    TreeRenderer(console).render(sample_tree())
    out = buffer.getvalue()
    assert "big.bin" in out
    assert "inner.py" in out
    assert "sub/" in out


def test_tree_depth_zero_shows_only_total():
    console, buffer = make_console()
    # A root with no materialized children (as produced by max_depth=0).
    root = Entry(path=Path("/root"), size=2348, is_dir=True, children=[])
    TreeRenderer(console).render(root)
    out = buffer.getvalue()
    assert "/root" in out
    assert "2.3 KiB" in out
    assert "big.bin" not in out


def test_matches_renderer_lists_paths_and_total():
    console, buffer = make_console()
    root = sample_tree()
    matches = [root.children[1]]  # the sub/ directory
    MatchesRenderer(console).render(root, matches)
    out = buffer.getvalue()
    assert "sub/" in out
    # Header total plus the match's own size.
    assert "2.3 KiB" in out


def test_matches_renderer_handles_no_matches():
    console, buffer = make_console()
    MatchesRenderer(console).render(sample_tree(), [])
    assert "(no matches)" in buffer.getvalue()
