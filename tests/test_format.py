"""
Tests for sz.render.format.
"""

from sz.render.format import human_size


def test_bytes_have_no_decimal():
    assert human_size(0) == "0 B"
    assert human_size(512) == "512 B"
    assert human_size(1023) == "1023 B"


def test_kib_boundary():
    assert human_size(1024) == "1.0 KiB"
    assert human_size(1536) == "1.5 KiB"


def test_mib_and_gib():
    assert human_size(1024 * 1024) == "1.0 MiB"
    assert human_size(2 * 1024**3) == "2.0 GiB"
