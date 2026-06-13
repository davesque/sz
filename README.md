# sz

A nicer, more powerful `du`: explore where disk space is being used in your file system.

## Install

```bash
make install
```

## Usage

List the current directory, largest first, with a running total:

```bash
sz
```

Scan a specific path:

```bash
sz /path/to/explore
```

Show a tree a few levels deep:

```bash
sz ~/projects --depth 2
```

Show only the total for a path:

```bash
sz ~/projects --depth 0
```

### Find things by name

Give `--name` a regular expression to list every matching entry with its full
size, sorted largest first. This answers questions like "where are all my
virtualenvs, and how big are they":

```bash
sz ~/projects --type dir --name '\.venv$'
```

`--depth` bounds how deep the search goes. `--type file` or `--type dir`
restricts the listing to files or directories.

### Sizes

Sizes are actual disk usage (allocated blocks), like `du`. Pass `--apparent` to
report apparent file sizes instead. Sizes are always full recursive directory
totals; `--name` and `--type` change only what is listed, never the totals.

### Fast re-scans (macOS)

On macOS, `sz` caches scan results and uses FSEvents to update only what changed
since the last run, so re-scanning a large tree is near-instant. The cache is
used automatically. Options:

- `--no-cache` scans without the cache.
- `--rescan` forces a full rescan.
- `--cache-ttl SECONDS` sets how stale the cache may get before a full rescan
  (default one hour).

The cache lives at `~/.cache/sz/cache.db` (override with the `SZ_CACHE_DB`
environment variable). On other platforms `sz` always does a full scan.

Run `sz --help` to see all options.

## Development

```bash
make check    # lint, typecheck, and test
make test     # run tests with coverage
make format   # format with ruff
```
