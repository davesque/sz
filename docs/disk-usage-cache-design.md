# Design: Incremental scan cache (FSEvents + SQLite)

## Context

`sz` currently re-walks the whole tree on every run. On `~/projects` (about
692k entries, 80 GB) a full scan is ~15s. The target workflow is iterative
cleanup: scan, delete a subtree, re-scan, repeat. Paying ~15s on every re-scan
is the pain point. This design makes a re-scan cost roughly proportional to what
actually changed instead of to the size of the tree.

### Measured facts that shaped the design (warm cache, `~/projects`)

| Operation | Time | Notes |
|---|---|---|
| Full sizing scan | ~15.0s | `scandir` + `stat` every entry + build tree |
| Count-only walk (`scandir`, no `stat`) | ~6.2s | enumeration alone |
| Stat every directory only (~82k) | ~0.1s | dir mtimes are cheap |
| Content-correct revalidation (`stat` every entry, ~692k) | ~12.2s | ~80% of a full scan |

The decisive finding is the last row. Detecting in-place file content changes
requires statting every file, and the `stat` syscall (~18 microseconds each at
scale) dominates. So a cache that re-stats everything to stay content-correct
saves only ~20% and is not worth building. The only way to be both
content-correct and fast is to stop statting unchanged files and instead ask the
OS what changed. On macOS that is FSEvents, which reports content modifications,
not just structural ones.

### Decisions already made (from design discussion)

- **FSEvents historical replay over a SQLite cache**, with the existing
  `Scanner` as both cold-start and ground-truth fallback.
- **Deterministic invalidation** via the device UUID and event-id checks that
  Apple documents, plus the `MustScanSubDirs` / dropped-event flags during
  replay.
- **A per-volume baseline that re-anchors on every clean incremental sync**, so
  the TTL measures idle time since the last good sync.
- **A 1-hour TTL backstop** for the one case FSEvents does not reliably flag:
  `sinceWhen` aging out of the journal while the UUID is still valid. Apple
  explicitly recommends periodic full sweeps for exactly this. The TTL reduces
  the chance of hitting it; it does not eliminate it, so it works alongside the
  deterministic triggers, not instead of them.
- **The cache is advisory, never authoritative.** The full scan is ground
  truth; cached sizes never drive a destructive action on their own.

## Goals / non-goals

**Goals**
- Re-scan cost proportional to changes when FSEvents history is usable.
- Correctness against structural changes (add/remove/rename) and in-place
  content changes (a log or db file growing).
- Preserve the existing core / render / TUI seam: the cache is domain logic and
  returns the same `Entry` tree the renderers already consume.
- Safe, automatic fallback to a full scan whenever history cannot be trusted.

**Non-goals (for v1)**
- Cross-platform change feeds (Linux inotify, Windows USN). The abstraction
  allows them later; only macOS FSEvents ships first.
- Hardlink-deduplicated sizing (still double-counts, same as `du`). Future work.
- A resident watcher daemon. The on-demand historical-replay model is simpler
  and sufficient.

## Architecture

The cache is core domain logic, isolated behind abstractions so the
platform-specific and storage-specific parts are swappable and testable.

```
sz/core/
  model.py        # Entry (+ new optional mtime_ns / st_ino fields)
  scanner.py      # existing full-walk Scanner (ground truth)
  observer.py     # existing per-entry stream (reused to populate the cache)
  cache/
    __init__.py
    store.py      # SqliteCacheStore: schema, CRUD, baselines, tree reconstruction
    source.py     # ChangeSource protocol + Baseline / Delta / FullScanRequired types
    fsevents.py   # macOS ChangeSource via pyobjc (the only platform-specific file)
    revalidate.py # CachedScanner: the invalidation/TTL state machine
```

Dependency injection throughout (per project conventions), so tests need no
mocking:

```python
CachedScanner(
    store=SqliteCacheStore(db_path),
    change_source=FseventsChangeSource(),   # or FakeChangeSource in tests
    full_scanner=Scanner(max_depth=None),   # ground-truth fallback
    now_ns=time.monotonic_ns,               # injected clock for TTL tests
    ttl_ns=3600 * 1_000_000_000,            # 1 hour
)
```

`CachedScanner.scan(root, max_depth, apparent)` returns an `Entry` tree identical
in shape to `Scanner.scan`, so `cli.py` and the renderers are unchanged apart from
choosing which scanner to construct. Name and type filtering are not cache
concerns: they are applied after reconstruction by the existing selection layer
(`collect_matches` / `filter_tree_by_kind`), which never affects sizes.

### Why reuse the observer to populate the cache

The existing `ScanObserver` is already notified of **every** entry the walk
visits, regardless of display depth (that was a deliberate property). So a full
scan can stream the entire tree into the cache through a `CacheWritingObserver`
without materializing a 700k-node `Entry` tree in memory and without a second
walk. The progress sink and the cache sink compose (a small `CompositeObserver`).

The observer payload is enriched so the cache has what it needs:
`entry_scanned(path, is_dir, block_size, apparent_size, mtime_ns, st_ino)` where
for directories `block_size` is the recursive aggregate already computed by the
walk. The progress sink ignores the extra fields.

## Cache schema (SQLite, WAL mode)

```sql
PRAGMA user_version = <schema_version>;   -- bump to force rebuild on change

CREATE TABLE volumes (
    device_uuid       TEXT PRIMARY KEY,   -- FSEventsCopyUUIDForDevice(st_dev)
    st_dev            INTEGER NOT NULL,
    baseline_event_id INTEGER NOT NULL,   -- last good sync position
    baseline_time_ns  INTEGER NOT NULL    -- wall clock of that sync, for the TTL
);

CREATE TABLE entries (
    id                INTEGER PRIMARY KEY,
    parent_id         INTEGER REFERENCES entries(id) ON DELETE CASCADE,
    path              TEXT UNIQUE NOT NULL,   -- absolute, canonicalized
    name              TEXT NOT NULL,
    is_dir            INTEGER NOT NULL,
    st_dev            INTEGER NOT NULL,
    st_ino            INTEGER NOT NULL,
    mtime_ns          INTEGER NOT NULL,
    block_size        INTEGER NOT NULL,   -- own size (files); dirs aggregate below
    apparent_size     INTEGER NOT NULL,
    agg_block_size    INTEGER NOT NULL,   -- recursive aggregate, default (unfiltered)
    agg_apparent_size INTEGER NOT NULL
);
CREATE INDEX entries_parent ON entries(parent_id);
CREATE INDEX entries_devino ON entries(st_dev, st_ino);
```

The cache stores **raw per-entry facts** (both block and apparent size, mtime,
inode, structure), so it is independent of how results are later displayed.
Reconstruction reads the rows under a root down to the requested depth and uses
the stored `agg_*` columns so sizes need no recomputation. Name and type
filtering happen afterward in the selection layer, never against the cache.
Property to hold in tests: a cache-reconstructed tree equals a fresh `Scanner`
result for the same `(depth, apparent)`.

## Invalidation / TTL state machine

`CachedScanner.scan(root)`:

1. Resolve `root`, get `st_dev`, look up the volume's `device_uuid` and
   baseline.
2. **Cold start** (no cache rows under root, or no baseline): full scan, populate
   cache, set baseline to the current FSEvents position. Return.
3. **Deterministic invalidation** (any -> full scan + re-anchor):
   - `FSEventsCopyUUIDForDevice(st_dev)` is NULL or != stored UUID
     (reformat / different volume / purged store).
   - `FSEventsGetCurrentEventId() < baseline_event_id` (restore-from-backup or
     wrap).
   - `EventIdsWrapped` reported.
4. **TTL backstop**: `now_ns() - baseline_time_ns > ttl_ns` (default 1 hour) ->
   full scan + re-anchor. Covers the journal-aged-out case that has no
   deterministic signal.
5. **Incremental** otherwise: `change_source.changes_since(root, baseline)`:
   - Returns `FullScanRequired(reason)` if any `MustScanSubDirs` / dropped /
     `RootChanged` flag appears during replay -> full scan + re-anchor.
   - Returns `Delta(changed_paths, new_event_id)` -> apply the delta:
     - For each changed path: `stat` it (or mark removed if gone); insert /
       update / delete its `entries` row from fresh stat facts.
     - Mark each touched path's ancestor chain dirty.
     - Recompute aggregates bottom-up for the dirty set only.
     - **Re-anchor**: set `baseline_event_id = new_event_id`,
       `baseline_time_ns = now_ns()` (this resets the TTL clock, so frequent runs
       never approach the journal window).
6. Reconstruct and return the `Entry` tree for the requested depth / filter /
   kind / size mode from the cache.

A successful incremental sync advances the baseline, so the TTL effectively
measures idle time since the last good sync rather than absolute cache age.

## FSEvents layer (`cache/fsevents.py`)

The only platform-specific file. Implemented with `pyobjc-framework-FSEvents`
(declared as a darwin-only dependency via an environment marker). It provides the
`ChangeSource` protocol:

- `volume_position(path) -> Baseline`: `device_uuid` from
  `FSEventsCopyUUIDForDevice(st_dev)`, `event_id` from
  `FSEventsGetCurrentEventId()`, timestamp from the injected clock.
- `changes_since(root, baseline) -> Delta | FullScanRequired`: create an
  `FSEventStream` with `sinceWhen = baseline.event_id` and the file-level events
  flag, run a `CFRunLoop` briefly, collect historical events until the
  `HistoryDone` sentinel, then stop. Inspect flags for the
  `FullScanRequired` triggers above; otherwise return the changed paths and the
  current event id as the new baseline.

This is the hardest and riskiest part. It should be de-risked first with a small
standalone spike (prove `sinceWhen` replay, `HistoryDone`, and flag detection
behave as the state machine assumes) before the rest is wired together.

## CLI integration

`cli.py` constructs a `CachedScanner` instead of a `Scanner` when caching is on,
then renders its `Entry` exactly as today. New options:

- `--cache / --no-cache` (default on): use the cache; `--no-cache` forces the
  plain `Scanner`.
- `--rescan`: force a full scan and re-anchor (manual override of the TTL and
  incremental path).
- `--cache-ttl SECONDS` (default 3600): the backstop TTL.

Cache location: `~/.cache/sz/cache.db` (created on first use). One DB holds all
roots; absolute paths and per-volume baselines keep multiple roots and volumes
separate.

## Correctness and edge cases

- **Inode reuse / renames**: key entries on `(st_dev, st_ino)` as well as path, so
  a path replaced by a different inode is treated as changed even if mtime
  coincides.
- **Cross-volume roots**: FSEvents and baselines are per volume. If a root spans
  mount points (detected by `st_dev` changing mid-walk), track a baseline per
  volume; v1 may fall back to a full walk for any subtree on a different volume
  than the root.
- **Path canonicalization**: FSEvents returns paths that must match cached keys.
  Normalize Unicode and case to the volume's behavior (APFS is typically
  case-insensitive, normalization-preserving). Store and compare canonical form.
- **Symlinks**: unchanged from `Scanner` (not followed; counted as their own
  size).
- **Schema migrations**: a `user_version` mismatch rebuilds the cache (the full
  scan makes this safe and cheap-ish).
- **DB corruption / open errors**: catch, discard the DB, full scan, rebuild.
- **System clock changes**: the TTL uses wall clock; a large backward jump could
  delay a backstop scan. Minor; `--rescan` is the manual escape hatch.
- **Advisory trust**: never let a cached size drive a deletion. The cleanup
  workflow acts on what is displayed, then re-scans, which keeps ground truth in
  the loop.

## Test strategy

The state machine is fully testable without a real journal by injecting a
`FakeChangeSource` and a fake clock (both DI, no mocking):

- **Store unit tests**: CRUD, aggregate recompute, subtree reconstruction, and
  the property that a cache-reconstructed tree equals a fresh `Scanner` result
  for the same `(depth, filter, kind, apparent)` over a `tmp_path` tree.
- **State-machine tests** (the core correctness harness): drive every branch with
  `FakeChangeSource` returning cold-start, UUID mismatch, event-id regression,
  wrapped, `MustScanSubDirs -> FullScanRequired`, TTL expiry (advance the fake
  clock), and clean deltas (file added / removed / modified-in-place / renamed).
  After each, assert the returned tree matches a ground-truth full scan of the
  mutated `tmp_path`.
- **TTL / re-anchor tests**: verify the baseline advances on a clean sync and the
  TTL fires only after idle time exceeds the limit.
- **Simulated stale / dropped journal**: `FakeChangeSource` returns
  `FullScanRequired(reason="out_of_range")` and `reason="must_scan")`; assert a
  full scan runs and re-anchors.
- **Real FSEvents integration** (macOS-only, marked slow/integration, excluded
  from the default run): scan a `tmp` tree, mutate it, run a real replay, assert
  the change is detected. A purged journal cannot be simulated in CI, so that
  path is covered by the fake plus a documented manual test.

Coverage tracked as usual; the `fsevents.py` runloop glue carries explicit
no-cover pragmas where it cannot be exercised in CI.

## Build sequence and effort

Estimates in sittings (a sitting is ~1-2 engaged hours). FSEvents is the long
pole and the main risk; do its spike first.

1. **FSEvents spike** (decision-bound, risky): prove `sinceWhen` replay,
   `HistoryDone`, and flag detection via pyobjc on a real tmp tree. ~1-2 sittings.
2. **Cache store + schema + tree reconstruction** + tests (output-bound):
   ~1-2 sittings.
3. **CachedScanner state machine** with `FakeChangeSource`, TTL/clock DI, and the
   full correctness harness (decision + output): ~2 sittings.
4. **Cache population via enriched observer** + full-scan-populate wiring
   (output-bound): ~1 sitting.
5. **Real FSEvents `ChangeSource`** built on the spike (decision-bound): ~1-2
   sittings.
6. **CLI flags, cache location, docs, integration polish** (output-bound):
   ~1 sitting.

Total ~7-10 sittings, front-loaded on the FSEvents spike so the riskiest
assumption is validated before the surrounding machinery is built. No
wall-clock-bound work (the cold full scan is ~15s, negligible).

## Spike outcome (step 1, validated)

A standalone spike confirmed the assumptions this design rests on, using
`pyobjc-framework-FSEvents` on a real temp tree:

- Reading the device UUID (`FSEventsCopyUUIDForDevice`) and the current event id
  (`FSEventsGetCurrentEventId`) works as expected.
- `sinceWhen` replay delivers historical events for all three change kinds:
  structural add, **in-place content modification** (reported as `ItemModified`,
  which is the content-change detection the design depends on), and removal.
- `HistoryDone` reliably marks the end of the historical replay.
- A clean replay reports no `MustScanSubDirs`/dropped flags, so the full-scan
  trigger stays correctly off.

Two implementation notes carried forward:

- pyobjc delivers event paths as `bytes`; decode with `os.fsdecode`.
- Flags are coalesced and advisory (a path created before the baseline and
  removed after showed `Created|Removed|Modified` merged), so the delta apply
  must **re-stat each changed path** for ground truth rather than infer state
  from flags. This matches the planned reconciliation step.

Resolved: **pyobjc**, not `ctypes`. The binding is concise and complete, and the
dependency is darwin-only via an environment marker.

## Open questions

- Whether to ship the amortized per-entry re-verification variant (re-stat the
  oldest N% each run) as an alternative to the global TTL. Deferred unless the
  periodic full scan proves disruptive in practice.
