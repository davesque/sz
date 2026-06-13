"""
Human-readable size formatting.
"""

from __future__ import annotations

UNITS = ("B", "KiB", "MiB", "GiB", "TiB", "PiB", "EiB", "ZiB", "YiB")


def human_size(num_bytes: int) -> str:
    """
    Format a byte count using binary (1024-based) units, like ``du -h``.

    Parameters
    ----------
    num_bytes : int
        The size in bytes.

    Returns
    -------
    str
        A compact string such as ``"0 B"``, ``"512 B"``, ``"1.5 KiB"``, or
        ``"2.0 GiB"``. Bytes are shown without a decimal; larger units use one
        decimal place.
    """
    size = float(num_bytes)
    for unit in UNITS:
        if abs(size) < 1024.0 or unit == UNITS[-1]:
            if unit == "B":
                return f"{int(size)} {unit}"
            return f"{size:.1f} {unit}"
        size /= 1024.0
    # Unreachable: the loop always returns on the final unit.
    return f"{size:.1f} {UNITS[-1]}"  # pragma: no cover
