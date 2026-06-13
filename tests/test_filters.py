"""
Tests for sz.core.filters.
"""

from sz.core.filters import CompositeFilter, RegexNameFilter


def test_regex_name_filter_searches_substring():
    filt = RegexNameFilter("test")
    assert filt.matches_file("test_thing.py")
    assert filt.matches_file("my_test.py")
    assert not filt.matches_file("main.py")


def test_regex_name_filter_anchored():
    filt = RegexNameFilter("^test_")
    assert filt.matches_file("test_a.py")
    assert not filt.matches_file("a_test.py")


def test_regex_name_filter_matches_extension():
    filt = RegexNameFilter(r"\.py$")
    assert filt.matches_file("main.py")
    assert not filt.matches_file("main.pyc")
    assert not filt.matches_file("notes.txt")


def test_composite_filter_is_logical_and():
    filt = CompositeFilter([RegexNameFilter("^test_"), RegexNameFilter(r"\.py$")])
    assert filt.matches_file("test_a.py")
    assert not filt.matches_file("test_a.txt")
    assert not filt.matches_file("a.py")


def test_empty_composite_matches_everything():
    filt = CompositeFilter([])
    assert filt.matches_file("anything.xyz")
