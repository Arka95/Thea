# Itinerary development

[Back to Thea](../../README.md) | [Usage](README.md)

## Boundaries

| Responsibility | Implementation | Input / output |
|----------------|----------------|----------------|
| Model and compatibility | `models.py` | Mappings become validated `Itinerary`, `ItineraryDay` and `ItineraryActivity` objects |
| HTML persistence | `rendering.py`, packaged `templates`, `extraction.py` | Typed models become printable HTML; the embedded payload reconstructs the models |
| Interface adapters | `operations.py`, `src\main.py`, `src\cli\mcp.py` | CLI/MCP parameters become service calls and structured results |
| Directory composition | `enrichment.py` | Recursive catalogue records supplement a plan and supply recording-only research candidates |
| CLI web enrichment | `browser_search.py`, `text_backend.py`, `ItineraryEnricher` | Browser snippets and structured text generation become evidence-checked additions |
| Locations | `places.py` | Text/Maps references become coordinates; optional reverse geocoders supply cached names |
| Capture matching | `matching.py` | Indexed recording metadata and a trip become a status, candidates and matched-day context |

Source-document interpretation is owned by the calling assistant/client.
The application entry `extractItinerary(path)` reads the versioned payload from
generated HTML/HTM. `load_itinerary()` additionally accepts structured JSON and
resolves temporary place links. Caption loading uses `extractItinerary()` once
per file/directory operation.

## Model contract

| Class | Persisted fields |
|-------|------------------|
| `Itinerary` | `start_date`, `end_date`, `trip_name`, `days`, `timezone`, trip-level `extra_details` |
| `ItineraryDay` | `date`, `day_number`, `location_base_name`, `location_base_coordinates`, `accommodation_name`, `activities` |
| `ItineraryActivity` | `time_of_day`, `description` |

One untimed activity uses `time_of_day: null`; multiple activities require unique
explicit periods. A section can contain several places. The computed
`activity.locations` maps inline names to coordinates without adding JSON fields.
Anonymous coordinate pairs remain eligible for matching.

`str(model)` emits JSON; `to_dict()` recursively produces JSON-ready values.
Native `__dict__` retains dates and nested objects. `Itinerary.from_dict()`
validates dates, ranges, timezone, day uniqueness and structure.
Legacy summaries, period fields, place activities and enrichment lists migrate
into descriptions. Retired room/day-detail fields and accommodation links are
discarded during loading.

This example loads, inspects and renders the shared model directly:

```python
from itinerary import Itinerary, extractItinerary
from itinerary.rendering import ItineraryHtmlRenderer

trip = extractItinerary(r"C:\trips\trip.html")
restored = Itinerary.from_dict(trip.to_dict())
json_text = str(restored)
native_attributes = restored.__dict__
html = ItineraryHtmlRenderer().render(restored)
```

## HTML and persistence

The renderer selects columns from activity structure, escapes field values and
uses separate page, row and CSS assets. `ItineraryColumn("description", "Details")`
selects a custom description heading. Description and period layouts are mutually
exclusive; single untimed days span a mixed table's schedule cells. Additional
populated model fields feed detail panels.

Exactly one `script#thea-itinerary` of type `application/json` contains
`{"version": 1, "itinerary": ...}`. Script-sensitive characters are JSON-escaped.
The payload is authoritative and independent of the visible layout.
Missing, duplicate, malformed or unsupported payloads fail explicitly.

`cmd_exportitinerary` loads JSON/generated HTML, renders and creates a new file
exclusively. Only after successful persistence does it delete an input JSON.
Cleanup errors warn without failing the completed export. HTML sources and JSON
needed after a failed render/write remain intact.

## MCP orchestration

CLI-backed tools share `main.run_command`; MCP `enrichitinerary` is a separate
adapter with its own parameters. Its process-local lock covers preparation.
HTML loading and optional `prepare_directory_enrichment()` return `itinerary`,
recording-only `confirmed_visits` and the enrichment prompt text.

The MCP prompt `formatitinerary` reads
`.github\prompts\format-itinerary.prompt.md` and appends optional source text.
It supplies schema/editing guidance; the calling client provides document access.
`.github\prompts\enrich-itinerary.prompt.md` guides the same assistant's targeted
research through available tools, including configured Exa or Playwright.
JSON preparation is followed by the existing export operation.
The [MCP guide](../mcp/README.md) owns tool parameters and client configuration.

## Directory composition and evidence

`enrichFromDirectory()` returns an `Itinerary`.
`prepare_directory_enrichment()` uses the same catalogue read/composition and
also returns a `DirectoryEnrichment` object with separate `confirmed_visits`.
Recording-only days are constructed independently of the supplied plan, so
planned locations are not promoted to confirmed visits and overlapping
recorded/planned locations retain their evidence.

| Stage | Rule | Result |
|-------|------|--------|
| Catalogue selection | Escaped, separator-bounded recursive lookup through `indexed_videos` | Existing records; absent roots report the indexing prerequisite |
| Date selection | Filter by supplied bounds; select the longest consecutive run unless both bounds are supplied, earliest on ties | Dated days within the selected range |
| Daily base | Count neighbours around each observed seed using the configured radius, including duplicates/return visits | Exact densest seed; earliest wins ties |
| Stop grouping | Sort recordings chronologically; accept a new anchor at least 10 km from the previous anchor | Period-grouped coordinate references |
| Merge | Copy the plan and append missing details; preserve hotels and supplied coordinates | Supplemented plan plus separate recorded evidence |

Both supplied date bounds permit gaps. Invalid timestamps are ignored; no usable
dates fail. Undated plan days match by day number. An itinerary timezone converts
aware recordings; `capture_timezone` resolves naive values. Without a trip
timezone, indexed wall dates/hours remain unchanged.
Base clustering and chronological stop distance are independent. Base selection
retains an observed point rather than averaging or chaining a route together.

This call composes from indexed metadata with network naming disabled:

```python
from itinerary import enrichFromDirectory

trip = enrichFromDirectory(r"C:\videos\trip", reverse_geocoder=False)
```

## Place resolution and reverse geocoding

Maps links take precedence over adjacent decimal, hemisphere or DMS coordinates.
Numeric place-pin/search/destination data resolve locally. Share links follow at
most five redirects restricted to recognized HTTPS Maps hosts, with a 10-second
transport timeout and 256 KiB response cap. Camera centres are excluded.
Unresolved Maps links fail explicitly; accepted links become
`Place [latitude, longitude]`. Other URLs retain their labels while being removed
from persisted descriptions. Results are reused within one resolution operation.

### Reverse geocoding

The default provider selects Geoapify when `THEA_GEOAPIFY_API_KEY` exists,
otherwise Nominatim with a missing-key/provider warning. Explicit
`reverse_geocoder=False` disables naming. Lookup failures retain GPS and leave
names unresolved; configured-provider failures do not switch providers.

| Provider | Request behavior | Cache identity |
|----------|------------------|----------------|
| `GeoapifyReverseGeocoder` | At most 1,000 unique points per job; five-second polling, 120-second budget; join results by original query coordinates | Provider/language and original coordinates |
| `NominatimReverseGeocoder` | Sequential requests under a process-wide lock, at least 15 seconds apart; identifying User-Agent required | Provider/language/endpoint and original coordinates |

Both adapters use `data_dir\places.sqlite3`, independently of the video catalogue;
`cache_path` overrides it. Successful chunks and null no-match results are cached;
failed lookups are not. Names replace coordinate-only lines, preserving exact GPS
and unambiguous per-section names. Text attribution is persisted; the renderer
adds static provider/data links outside the embedded JSON.
Public-service use follows the
[Nominatim policy](https://operations.osmfoundation.org/policies/nominatim/);
custom endpoints and explicit provider instances support alternative services.

## CLI web enrichment

The CLI selects the project's then the parent workspace's `playwright` stdio
entry, or an explicit `browser_mcp_config`. Both `servers` and `mcpServers`
are accepted. Workspace variables resolve against the selected configuration.
Each query adds `--isolated --headless`, discovers navigation/evaluation/close
tools, reads up to five DuckDuckGo results, then closes its owned session.
The query budget is 30 seconds; cleanup has up to five seconds.
Attached-browser/HTTP launch entries, human challenges and unexpected layouts
fail explicitly. A worker event loop bridges synchronous and async callers.

`ItineraryEnricher` supplies snippets to a caller-selected structured text backend.
Evidence URLs must occur in the retrieved results. Accepted details append to
descriptions, coordinate lookups fill missing locations, and recommendations
target missing sections. Existing plans/coordinates remain authoritative.
Evidence URLs are transient; text credentials are read from the named environment
variable at the interface boundary. The enriched JSON is saved after completion.

## Matching and caption integration

`MediaCapture.from_video()` reads existing catalogue time/GPS.
`ItineraryMatcher` converts recording time to the trip's date/period and applies
same-date haversine matching. Periods are reference metadata. Local buckets are
morning 05:00-11:59, afternoon 12:00-16:59, evening 17:00-21:59 and night
22:00-04:59; after midnight keeps its calendar date.

All coordinate pairs in nonempty same-date descriptions are considered.
Any resolved stop disables base fallback, even if outside the radius.
Otherwise the day's base and plan supply city-level context.
The nearest candidates are compared at the stored three-decimal kilometre
precision; ties remain ambiguous. A unique match carries trip metadata and all
fields of the selected day into caption context.

Caption adapters load HTML once and pass the typed trip to the core captioner.
Explicit start-date/timezone overrides may fill missing values; conflicts fail
before sampling. Itinerary-assisted batches select existing SQLite members and
reuse their identity/locale. Catalogue fallback timestamps or approximate GPS
remain subject to the [catalogue metadata contract](../video_metadata/README.md#stored-metadata).

## Validation

This command exercises itinerary units and their CLI/MCP/caption boundaries:

```powershell
python -m pytest src\itinerary\tests src\cli\tests src\sampled_captioner\tests -q
```

Units use synthetic itineraries, temporary SQLite records, fake HTTP/text
backends and in-process MCP clients. They cover schema/HTML round trips, legacy
migrations, Maps precedence, directory selection/evidence separation, provider
caching/timing/failures, matching outcomes and caption loading.
Browser tests fake tool discovery, result formats, challenges and cleanup.
Canonical timed/narrative fixtures round-trip to byte-identical HTML.
Live provider requests, media/model execution and visual browser inspection
are separate acceptance checks.
