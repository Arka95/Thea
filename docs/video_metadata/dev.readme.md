# Video metadata development

[Back to Thea](../../README.md) | [Usage](README.md)

`src\video_metadata` extracts video metadata, enriches location and stores
records in the catalogue. It was named `tools` before 2026-12.

| Owner | Responsibility |
|-------|----------------|
| `models\video.py` | Video metadata entity and content identity |
| `storage` | Store/filter interfaces and in-memory/SQLite implementations |
| `video_meta_strategy.py` | ffprobe execution and device/location/metadata extraction |
| `geocoding.py` | Injectable reverse geocoder and place gazetteer |
| `catalogue.py` | Atomic canonical schema migration, imports, safe metadata merging, descriptions and locale enrichment; search lives in [video search](../video_search/dev.readme.md) |
| `walkdir.py` | Directory discovery, metadata population, storage and indexing CLI |

`thea-index` and `python -m video_metadata.walkdir` call the same `main(argv)` function.
Both use configured `data_dir\video-index.sqlite3`, as do caption/import/search.
Generic stores remain injectable for unit tests and library consumers.
No Thea MCP server or model runtime is created by importing these packages.

`index_videos` validates its root and returns a per-run `scan` separately from
the whole store's `distinct` count. It probes embedded metadata and resolves GPS
to country offline by default, matching both CLI aliases and MCP.
`--no-geocode`/`geocode=False` disables country lookup. Skipping probes requires
both `probe=False` and `geocode=False`, with `infer_loc=False`; location
enrichment retains its existing probe requirement.
Optional `report_path` writes a new full
JSON audit. `walk_and_store(..., report=...)` captures discovered path outcomes,
duplicate signatures, directory counts and scan/read errors while preserving
its integer return value. The walker and record builder expose optional
`on_error` callbacks; existing callers retain their default behavior.
Limited discovery remains concurrent; successful paths are processed in sorted
order to avoid arbitrary duplicate-path changes within an unchanged full scan.
The catalogue layer merges by content hash before the generic store's replace
operation, preserving absent metadata/descriptions without carrying captions
across changed content. The [main development guide](../dev.readme.md#sqlite-catalogue-schema)
contains the actual single-table data model.

`migrate_catalogue` runs explicit transactional DDL before canonical writes.
Only the allowlisted retired legacy fields are dropped; unknown columns fail.
It consolidates old timestamps and validates existing tags before committing.
`open_catalogue` applies this migration without changing generic `SQLiteStore`
behavior. Read-only legacy imports discard retired fields without modifying the
source databases. Search never performs a migration.
`build_video(..., store=...)` merges stored metadata before choosing the
filesystem-created fallback, so missing probe data cannot overwrite recording
time. A newly probed recording time can replace an older fallback. User tags
merge without being erased by an empty newly extracted list.
Every indexed record also passes through `enrich_locale`, independently of
`infer_loc`. It fills missing country/state names from recognized folder phrases
without changing GPS coordinates. The offline gazetteer indexes `admin1` and
unambiguous-country `admin2` names; country and state matches take precedence.
`infer_loc` separately controls approximate coordinate inference during probing.
DJI subtitle GPS uses `DJISubtitleLocationStrategy`, after tag-based strategies
and before folder inference. A separate bounded FFmpeg reader supplies subtitle
text only for DJI files lacking usable location tags; strategies perform no I/O.

```powershell
python -m pytest src\video_metadata\tests -q
```

Units use synthetic metadata, fake probes/geocoders and temporary SQLite files.
Index tests cover duplicate-path retention in reports, stable representative
paths, scan/read failures, invalid inputs, old catalogue counts and report
overwrite protection. CLI/MCP tests exercise report export through both native
interfaces without real ffprobe or model calls. Fixtures replace the indexer's
probe runner; focused cases supply fake metadata to verify default probing,
explicit opt-out and recording-time fallback.
Migration tests cover physical column removal, timestamps, tags, source
preservation, idempotency and rollback after DDL/data updates.
Real reverse-geocoder/country-dataset checks moved to
`src\integration_tests\test_geocoding.py` so they are excluded before collection.

## Explicit diagnostics

`scripts\benchmark_hash.py ROOT [LIMIT]` measures partial-hash behavior.
`scripts\explore_metadata.py ROOT [LIMIT]` scans real metadata using ffprobe.
Both require an explicit root, write unique JSON reports under
`data\diagnostics`, and are opt-in real-file work, not application unit tests.
The metadata script may initialize its existing FFmpeg dependency at execution;
do not run it merely to validate imports or documentation.
