"""
Change-source abstraction: where the cache learns what changed.

The cache asks a ``ChangeSource`` for the current position of a volume and for
the set of paths changed since a previous position. macOS supplies this with
FSEvents; tests supply a fake. Keeping it abstract means the cache's state
machine carries no platform code.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class VolumePosition:
    """
    A volume's current change-feed position.

    Parameters
    ----------
    device_uuid : str
        The volume's stable change-feed identity. A change here means the prior
        history no longer applies.
    event_id : int
        The current (latest) event id for the volume.
    st_dev : int
        The device id the UUID was resolved from.
    """

    device_uuid: str
    event_id: int
    st_dev: int


@dataclass(frozen=True)
class Delta:
    """
    The set of changes since a baseline event id.

    Parameters
    ----------
    changed_paths : list of Path
        Absolute paths that were created, removed, renamed, or modified.
    new_event_id : int
        The event id to record as the new baseline after applying the changes.
    """

    changed_paths: list[Path]
    new_event_id: int


@dataclass(frozen=True)
class FullScanRequired:
    """
    A signal that an incremental update cannot be trusted.

    Parameters
    ----------
    reason : str
        Short machine-readable reason (e.g. ``"must_scan"``, ``"out_of_range"``).
    """

    reason: str


class ChangeSource(Protocol):
    """
    Protocol for a source of filesystem change information.
    """

    def volume_position(self, path: Path) -> VolumePosition | None:
        """
        Return the current change-feed position for the volume holding path.

        Parameters
        ----------
        path : Path
            A path on the volume of interest.

        Returns
        -------
        VolumePosition or None
            The current position, or None if no change feed is available (in
            which case the cache falls back to a full scan every run).
        """
        ...

    def changes_since(self, root: Path, event_id: int) -> Delta | FullScanRequired:
        """
        Return the changes under root since the given baseline event id.

        Parameters
        ----------
        root : Path
            The scan root to report changes under.
        event_id : int
            The baseline event id to replay from.

        Returns
        -------
        Delta or FullScanRequired
            The changed paths, or a signal that history is insufficient.
        """
        ...
