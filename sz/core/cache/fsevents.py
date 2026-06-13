"""
FSEvents-backed change source (macOS).

Reads a volume's FSEvents identity and replays historical events since a baseline
to discover what changed. The deterministic invalidation checks (UUID change,
event-id regression) live in :class:`CachedScanner`; this module reports the
``MustScanSubDirs``/dropped flags that force a full scan, and otherwise returns
the set of changed paths.
"""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path
from typing import Any

from sz.core.cache.source import Delta, FullScanRequired, VolumePosition

logger = logging.getLogger(__name__)

# The pyobjc frameworks ship no type stubs; hold them in Any-typed aliases so the
# untyped boundary stays contained to this module.
fe: Any = None
cf: Any = None
FSEVENTS_AVAILABLE = False

try:
    import CoreFoundation
    import FSEvents

    fe = FSEvents
    cf = CoreFoundation
    FSEVENTS_AVAILABLE = True
except ImportError:  # pragma: no cover - exercised only off macOS
    pass


def fsevents_available() -> bool:
    """
    Report whether the FSEvents change source can be used.

    Returns
    -------
    bool
        True if the FSEvents framework imported successfully (i.e. on macOS with
        pyobjc installed).
    """
    return FSEVENTS_AVAILABLE


class FseventsChangeSource:
    """
    A :class:`ChangeSource` backed by macOS FSEvents historical replay.

    Parameters
    ----------
    timeout : float
        Maximum seconds to spend collecting a replay before giving up and
        requesting a full scan.
    grace : float
        Seconds to keep pumping the run loop after ``HistoryDone``. Not required
        for correctness (trailing live events are caught on the next run), just a
        small cushion against delivery batching, so it is kept short.
    """

    def __init__(self, timeout: float = 5.0, grace: float = 0.3) -> None:
        self.timeout = timeout
        self.grace = grace

    def volume_position(self, path: Path) -> VolumePosition | None:
        """
        Return the current FSEvents position for the volume holding path.

        Parameters
        ----------
        path : Path
            A path on the volume of interest.

        Returns
        -------
        VolumePosition or None
            The UUID, current event id, and device id, or None if FSEvents is
            unavailable or the volume has no event store.
        """
        if not FSEVENTS_AVAILABLE:  # pragma: no cover - off-macOS path
            return None
        try:
            st_dev = os.stat(path).st_dev
        except OSError:  # pragma: no cover - root must exist to be scanned
            return None
        uuid = fe.FSEventsCopyUUIDForDevice(st_dev)
        if uuid is None:  # pragma: no cover - volumes without an event store
            return None
        uuid_str = str(cf.CFUUIDCreateString(None, uuid))
        event_id = int(fe.FSEventsGetCurrentEventId())
        return VolumePosition(device_uuid=uuid_str, event_id=event_id, st_dev=st_dev)

    def changes_since(self, root: Path, event_id: int) -> Delta | FullScanRequired:
        """
        Replay events under root since event_id and return the changes.

        Parameters
        ----------
        root : Path
            The scan root to watch.
        event_id : int
            The baseline event id to replay from.

        Returns
        -------
        Delta or FullScanRequired
            The changed paths and a new baseline event id, or a full-scan signal
            when the replay reports dropped/coalesced history.
        """
        if not FSEVENTS_AVAILABLE:  # pragma: no cover - off-macOS path
            return FullScanRequired("fsevents_unavailable")

        new_event_id = int(fe.FSEventsGetCurrentEventId())
        changed: list[Path] = []
        state = {"history_done": False, "force_full": False}

        force_flags = (
            fe.kFSEventStreamEventFlagMustScanSubDirs
            | fe.kFSEventStreamEventFlagUserDropped
            | fe.kFSEventStreamEventFlagKernelDropped
            | fe.kFSEventStreamEventFlagRootChanged
            | fe.kFSEventStreamEventFlagEventIdsWrapped
        )

        def callback(stream, info, num, paths, flags, ids):  # pragma: no cover
            for i in range(num):
                flag = flags[i]
                if flag & fe.kFSEventStreamEventFlagHistoryDone:
                    state["history_done"] = True
                    continue
                if flag & force_flags:
                    state["force_full"] = True
                changed.append(Path(os.fsdecode(paths[i])))

        create_flags = (
            fe.kFSEventStreamCreateFlagFileEvents | fe.kFSEventStreamCreateFlagNoDefer
        )
        stream = fe.FSEventStreamCreate(
            None, callback, None, [str(root)], event_id, 0.0, create_flags
        )
        if stream is None:  # pragma: no cover - allocation failure
            return FullScanRequired("stream_create_failed")

        runloop = fe.CFRunLoopGetCurrent()
        fe.FSEventStreamScheduleWithRunLoop(stream, runloop, fe.kCFRunLoopDefaultMode)
        if not fe.FSEventStreamStart(stream):  # pragma: no cover - start failure
            fe.FSEventStreamInvalidate(stream)
            fe.FSEventStreamRelease(stream)
            return FullScanRequired("stream_start_failed")

        deadline = time.monotonic() + self.timeout
        grace_until: float | None = None
        while time.monotonic() < deadline:
            fe.CFRunLoopRunInMode(fe.kCFRunLoopDefaultMode, 0.05, False)
            if state["history_done"] and grace_until is None:
                grace_until = time.monotonic() + self.grace
            if grace_until is not None and time.monotonic() > grace_until:
                break

        fe.FSEventStreamStop(stream)
        fe.FSEventStreamInvalidate(stream)
        fe.FSEventStreamRelease(stream)

        if state["force_full"]:  # pragma: no cover - needs dropped/coalesced events
            return FullScanRequired("must_scan")
        if not state["history_done"]:  # pragma: no cover - timing-dependent
            return FullScanRequired("replay_timeout")
        return Delta(changed_paths=changed, new_event_id=new_event_id)
