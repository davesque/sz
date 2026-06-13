"""
Tests for sz.scanner.
"""

import pytest

from sz.scanner import Scanner


@pytest.mark.skip(reason="scanner not implemented yet")
def test_scan_directory(tmp_path):
    scanner = Scanner()
    scanner.scan(tmp_path)
