"""
Tests for sz.core.filters.
"""

from sz.core.filters import CompositeFilter, RegexNameFilter


def test_regex_name_filter_searches_substring():
    filt = RegexNameFilter("test")
    assert filt.matches("test_thing.py")
    assert filt.matches("my_test.py")
    assert not filt.matches("main.py")


def test_regex_name_filter_anchored():
    filt = RegexNameFilter("^test_")
    assert filt.matches("test_a.py")
    assert not filt.matches("a_test.py")


def test_regex_name_filter_matches_directory_name():
    filt = RegexNameFilter(r"^\.venv$")
    assert filt.matches(".venv")
    assert not filt.matches("venv")
    assert not filt.matches(".venv.bak")


def test_composite_filter_is_logical_and():
    filt = CompositeFilter([RegexNameFilter("^test_"), RegexNameFilter(r"\.py$")])
    assert filt.matches("test_a.py")
    assert not filt.matches("test_a.txt")
    assert not filt.matches("a.py")


def test_empty_composite_matches_everything():
    filt = CompositeFilter([])
    assert filt.matches("anything.xyz")
