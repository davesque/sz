"""
Scan-result cache for sz.

Persists per-entry facts and per-volume FSEvents baselines so a re-scan can reuse
unchanged subtrees instead of re-walking the filesystem. This package is storage
and domain logic only; the platform-specific change feed lives behind the
``ChangeSource`` abstraction.
"""

from sz.core.cache.fsevents import FseventsChangeSource, fsevents_available
from sz.core.cache.population import CacheWritingObserver, scan_to_records
from sz.core.cache.revalidate import CachedScanner
from sz.core.cache.source import (
    ChangeSource,
    Delta,
    FullScanRequired,
    VolumePosition,
)
from sz.core.cache.store import CacheRecord, SqliteCacheStore, VolumeBaseline

__all__ = [
    "CacheRecord",
    "CacheWritingObserver",
    "CachedScanner",
    "ChangeSource",
    "Delta",
    "FseventsChangeSource",
    "FullScanRequired",
    "SqliteCacheStore",
    "VolumeBaseline",
    "VolumePosition",
    "fsevents_available",
    "scan_to_records",
]
