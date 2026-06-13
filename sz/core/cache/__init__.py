"""
Scan-result cache for sz.

Persists per-entry facts and per-volume FSEvents baselines so a re-scan can reuse
unchanged subtrees instead of re-walking the filesystem. This package is storage
and domain logic only; the platform-specific change feed lives behind the
``ChangeSource`` abstraction.
"""

from sz.core.cache.store import CacheRecord, SqliteCacheStore, VolumeBaseline

__all__ = ["CacheRecord", "SqliteCacheStore", "VolumeBaseline"]
