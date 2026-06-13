"""
SQLite-backed storage for cached scan results.

Stores raw per-entry facts (both block and apparent sizes, mtime, inode, and the
parent link) plus per-volume FSEvents baselines. The store is independent of how
results are displayed: it reconstructs a fully-sized :class:`Entry` tree to a
requested depth, and the selection layer applies name/type filtering afterward.
"""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType

from sz.core.model import Entry

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE volumes (
    device_uuid       TEXT PRIMARY KEY,
    st_dev            INTEGER NOT NULL,
    baseline_event_id INTEGER NOT NULL,
    baseline_time_ns  INTEGER NOT NULL
);

CREATE TABLE entries (
    path              TEXT PRIMARY KEY,
    parent_path       TEXT,
    name              TEXT NOT NULL,
    is_dir            INTEGER NOT NULL,
    st_dev            INTEGER NOT NULL,
    st_ino            INTEGER NOT NULL,
    mtime_ns          INTEGER NOT NULL,
    block_size        INTEGER NOT NULL,
    apparent_size     INTEGER NOT NULL,
    agg_block_size    INTEGER NOT NULL,
    agg_apparent_size INTEGER NOT NULL
);

CREATE INDEX entries_parent ON entries(parent_path);
CREATE INDEX entries_devino ON entries(st_dev, st_ino);
"""


@dataclass
class CacheRecord:
    """
    The cached facts for a single filesystem entry.

    Parameters
    ----------
    path : str
        Absolute, canonical path (the primary key).
    parent_path : str or None
        Absolute path of the parent, or None for a scan root.
    name : str
        The entry's basename.
    is_dir : bool
        Whether the entry is a directory.
    st_dev : int
        Device id, for inode-identity checks.
    st_ino : int
        Inode number, for inode-identity checks.
    mtime_ns : int
        Modification time in nanoseconds.
    block_size : int
        The entry's own block-allocated size (files; 0 for directories).
    apparent_size : int
        The entry's own apparent size (files; 0 for directories).
    agg_block_size : int
        Recursive block-allocated size (equals block_size for files).
    agg_apparent_size : int
        Recursive apparent size (equals apparent_size for files).
    """

    path: str
    parent_path: str | None
    name: str
    is_dir: bool
    st_dev: int
    st_ino: int
    mtime_ns: int
    block_size: int
    apparent_size: int
    agg_block_size: int
    agg_apparent_size: int


@dataclass
class VolumeBaseline:
    """
    The stored FSEvents sync position for a volume.

    Parameters
    ----------
    device_uuid : str
        The volume's FSEvents device UUID.
    st_dev : int
        The device id the UUID was resolved from.
    baseline_event_id : int
        The event id of the last successful sync.
    baseline_time_ns : int
        Wall-clock time of that sync, used for the TTL backstop.
    """

    device_uuid: str
    st_dev: int
    baseline_event_id: int
    baseline_time_ns: int


class SqliteCacheStore:
    """
    SQLite-backed cache of scan results.

    Parameters
    ----------
    db_path : Path or str
        Path to the database file, or ``":memory:"`` for an ephemeral store.
    """

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = str(db_path)
        self.conn = sqlite3.connect(self.db_path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=OFF")
        self._ensure_schema()

    def __enter__(self) -> SqliteCacheStore:
        """
        Enter a context manager.

        Returns
        -------
        SqliteCacheStore
            This store.
        """
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """
        Close the store on context exit.

        Parameters
        ----------
        exc_type : type of BaseException or None
            Exception type, if propagating.
        exc : BaseException or None
            Exception instance, if any.
        tb : TracebackType or None
            Traceback, if any.
        """
        self.close()

    def close(self) -> None:
        """
        Close the database connection.
        """
        self.conn.close()

    def _ensure_schema(self) -> None:
        """
        Create the schema, rebuilding if the stored version differs.
        """
        version = self.conn.execute("PRAGMA user_version").fetchone()[0]
        if version == SCHEMA_VERSION:
            return
        if version != 0:
            logger.info("cache schema %d != %d; rebuilding", version, SCHEMA_VERSION)
            self.conn.executescript(
                "DROP TABLE IF EXISTS entries; DROP TABLE IF EXISTS volumes;"
            )
        self.conn.executescript(SCHEMA)
        self.conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
        self.conn.commit()

    # -- volume baselines --------------------------------------------------

    def get_volume(self, device_uuid: str) -> VolumeBaseline | None:
        """
        Look up the stored baseline for a volume.

        Parameters
        ----------
        device_uuid : str
            The volume's FSEvents device UUID.

        Returns
        -------
        VolumeBaseline or None
            The baseline, or None if the volume is unknown.
        """
        row = self.conn.execute(
            "SELECT * FROM volumes WHERE device_uuid = ?", (device_uuid,)
        ).fetchone()
        if row is None:
            return None
        return VolumeBaseline(
            device_uuid=row["device_uuid"],
            st_dev=row["st_dev"],
            baseline_event_id=row["baseline_event_id"],
            baseline_time_ns=row["baseline_time_ns"],
        )

    def set_volume(self, baseline: VolumeBaseline) -> None:
        """
        Insert or update a volume's baseline.

        Parameters
        ----------
        baseline : VolumeBaseline
            The baseline to store.
        """
        self.conn.execute(
            """
            INSERT INTO volumes
                (device_uuid, st_dev, baseline_event_id, baseline_time_ns)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(device_uuid) DO UPDATE SET
                st_dev = excluded.st_dev,
                baseline_event_id = excluded.baseline_event_id,
                baseline_time_ns = excluded.baseline_time_ns
            """,
            (
                baseline.device_uuid,
                baseline.st_dev,
                baseline.baseline_event_id,
                baseline.baseline_time_ns,
            ),
        )
        self.conn.commit()

    # -- entries -----------------------------------------------------------

    def replace_subtree(self, root_path: str, records: list[CacheRecord]) -> None:
        """
        Replace all cached rows under a root with a fresh record set.

        Parameters
        ----------
        root_path : str
            Absolute path whose existing rows (the root and everything under it)
            are deleted before inserting.
        records : list of CacheRecord
            The new rows to insert.
        """
        with self.conn:
            self._delete_subtree(root_path)
            self.conn.executemany(
                """
                INSERT OR REPLACE INTO entries (
                    path, parent_path, name, is_dir, st_dev, st_ino, mtime_ns,
                    block_size, apparent_size, agg_block_size, agg_apparent_size
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        r.path,
                        r.parent_path,
                        r.name,
                        int(r.is_dir),
                        r.st_dev,
                        r.st_ino,
                        r.mtime_ns,
                        r.block_size,
                        r.apparent_size,
                        r.agg_block_size,
                        r.agg_apparent_size,
                    )
                    for r in records
                ],
            )

    def upsert(self, record: CacheRecord) -> None:
        """
        Insert or replace a single entry row.

        Parameters
        ----------
        record : CacheRecord
            The row to store.
        """
        self.conn.execute(
            """
            INSERT OR REPLACE INTO entries (
                path, parent_path, name, is_dir, st_dev, st_ino, mtime_ns,
                block_size, apparent_size, agg_block_size, agg_apparent_size
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record.path,
                record.parent_path,
                record.name,
                int(record.is_dir),
                record.st_dev,
                record.st_ino,
                record.mtime_ns,
                record.block_size,
                record.apparent_size,
                record.agg_block_size,
                record.agg_apparent_size,
            ),
        )
        self.conn.commit()

    def get_entry(self, path: str) -> CacheRecord | None:
        """
        Look up a single entry by path.

        Parameters
        ----------
        path : str
            The absolute path to look up.

        Returns
        -------
        CacheRecord or None
            The cached record, or None if absent.
        """
        row = self.conn.execute(
            "SELECT * FROM entries WHERE path = ?", (path,)
        ).fetchone()
        return self._row_to_record(row) if row is not None else None

    def delete_subtree(self, root_path: str) -> None:
        """
        Delete a path and everything beneath it.

        Parameters
        ----------
        root_path : str
            Absolute path of the subtree root to remove.
        """
        with self.conn:
            self._delete_subtree(root_path)

    def _delete_subtree(self, root_path: str) -> None:
        """
        Delete a subtree within the current transaction (no commit).

        Uses an indexed range over the ``path`` primary key rather than a
        ``LIKE`` scan. Every descendant shares the ``base + "/"`` prefix, so the
        half-open range ``[base + "/", base + "0")`` matches exactly those rows
        (``"0"`` is the byte immediately after ``"/"``). This resolves to an
        index range scan, making the cost logarithmic in the table size plus the
        rows removed, rather than a full table scan on every call.

        Parameters
        ----------
        root_path : str
            Absolute path of the subtree root.
        """
        base = root_path.rstrip("/")
        self.conn.execute("DELETE FROM entries WHERE path = ?", (root_path,))
        self.conn.execute(
            "DELETE FROM entries WHERE path >= ? AND path < ?",
            (base + "/", base + "0"),
        )

    def recompute_aggregates(self, paths: list[str]) -> None:
        """
        Recompute aggregate sizes for the given directories from their children.

        The caller must supply the paths deepest-first, so each directory's
        children already hold correct aggregates when it is recomputed.

        Parameters
        ----------
        paths : list of str
            Directory paths to recompute, ordered deepest-first.
        """
        with self.conn:
            for path in paths:
                own = self.conn.execute(
                    "SELECT block_size, apparent_size FROM entries WHERE path = ?",
                    (path,),
                ).fetchone()
                if own is None:
                    continue
                children = self.conn.execute(
                    """
                    SELECT agg_block_size, agg_apparent_size
                    FROM entries WHERE parent_path = ?
                    """,
                    (path,),
                ).fetchall()
                agg_block = own["block_size"] + sum(
                    c["agg_block_size"] for c in children
                )
                agg_apparent = own["apparent_size"] + sum(
                    c["agg_apparent_size"] for c in children
                )
                self.conn.execute(
                    """
                    UPDATE entries
                    SET agg_block_size = ?, agg_apparent_size = ?
                    WHERE path = ?
                    """,
                    (agg_block, agg_apparent, path),
                )

    def load_tree(
        self,
        root_path: str,
        max_depth: int | None = None,
        apparent: bool = False,
    ) -> Entry | None:
        """
        Reconstruct a sized Entry tree from the cache.

        Parameters
        ----------
        root_path : str
            Absolute path of the cached root to load.
        max_depth : int or None
            How many levels of children to include; ``0`` is the root alone and
            ``None`` is the whole cached subtree.
        apparent : bool
            Whether to use apparent sizes rather than block-allocated sizes.

        Returns
        -------
        Entry or None
            The reconstructed tree, or None if the root is not cached.
        """
        root_row = self.conn.execute(
            "SELECT * FROM entries WHERE path = ?", (root_path,)
        ).fetchone()
        if root_row is None:
            return None
        return self._build_entry(
            root_row, depth=0, max_depth=max_depth, apparent=apparent
        )

    def _build_entry(
        self,
        row: sqlite3.Row,
        depth: int,
        max_depth: int | None,
        apparent: bool,
    ) -> Entry:
        """
        Build an Entry from a row, recursing into children within the depth.

        Parameters
        ----------
        row : sqlite3.Row
            The entry row.
        depth : int
            Depth of this row relative to the loaded root.
        max_depth : int or None
            Maximum depth of children to materialize.
        apparent : bool
            Whether to use apparent sizes.

        Returns
        -------
        Entry
            The reconstructed entry.
        """
        size = row["agg_apparent_size"] if apparent else row["agg_block_size"]
        children: list[Entry] = []
        if (max_depth is None or depth < max_depth) and row["is_dir"]:
            child_rows = self.conn.execute(
                "SELECT * FROM entries WHERE parent_path = ?", (row["path"],)
            ).fetchall()
            for child_row in child_rows:
                children.append(
                    self._build_entry(child_row, depth + 1, max_depth, apparent)
                )
            children.sort(key=lambda e: e.size, reverse=True)
        return Entry(
            path=Path(row["path"]),
            size=size,
            is_dir=bool(row["is_dir"]),
            children=children,
        )

    def _row_to_record(self, row: sqlite3.Row) -> CacheRecord:
        """
        Convert an entries row into a CacheRecord.

        Parameters
        ----------
        row : sqlite3.Row
            The row to convert.

        Returns
        -------
        CacheRecord
            The corresponding record.
        """
        return CacheRecord(
            path=row["path"],
            parent_path=row["parent_path"],
            name=row["name"],
            is_dir=bool(row["is_dir"]),
            st_dev=row["st_dev"],
            st_ino=row["st_ino"],
            mtime_ns=row["mtime_ns"],
            block_size=row["block_size"],
            apparent_size=row["apparent_size"],
            agg_block_size=row["agg_block_size"],
            agg_apparent_size=row["agg_apparent_size"],
        )
