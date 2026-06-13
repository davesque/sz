"""
Tests for sz.core.stats.
"""

import errno

from sz.core.stats import ScanStats


def test_records_permission_denied_by_type_and_errno():
    stats = ScanStats()
    stats.record(PermissionError(errno.EACCES, "denied"))
    stats.record(OSError(errno.EPERM, "not permitted"))
    assert stats.permission_denied == 2
    assert stats.timed_out == 0
    assert stats.other == 0


def test_records_timeout_by_type_and_errno():
    stats = ScanStats()
    stats.record(TimeoutError(errno.ETIMEDOUT, "timed out"))
    stats.record(OSError(errno.ETIMEDOUT, "timed out"))
    assert stats.timed_out == 2


def test_records_other_errors():
    stats = ScanStats()
    stats.record(OSError(errno.EIO, "io error"))
    assert stats.other == 1
    assert stats.total == 1


def test_total_sums_all_reasons():
    stats = ScanStats(permission_denied=3, timed_out=2, other=1)
    assert stats.total == 6


def test_summary_is_empty_when_nothing_skipped():
    assert ScanStats().summary() == ""


def test_summary_lists_each_nonzero_reason():
    stats = ScanStats(permission_denied=137, timed_out=2)
    summary = stats.summary()
    assert summary == "Skipped 139 entries (137 permission denied, 2 timed out)"


def test_summary_uses_singular_for_one_entry():
    stats = ScanStats(other=1)
    assert stats.summary() == "Skipped 1 entry (1 unreadable)"
