# Itineraries

[Back to Thea](../../README.md) | [Developer guide](dev.readme.md)

Create printable trip plans, supplement them with indexed recording locations,
and supply date/GPS-matched context to video captioning. A shared `Itinerary`
model connects structured JSON, generated HTML and catalogue metadata.

## Operations

| Interface | Input | Result |
|-----------|-------|--------|
| MCP prompt `formatitinerary` | Optional source text in `itinerary`; documents available to the calling assistant | JSON schema examples and editing guidance |
| CLI/MCP `extractitinerary` | Thea-generated HTML/HTM | Embedded itinerary object |
| CLI/MCP `exportitinerary` | Itinerary JSON or generated HTML | New printable HTML |
| MCP `enrichitinerary` | Generated HTML, optional indexed `directory`; directory-only input is also supported | Supplemented `itinerary`, separate `confirmed_visits` and research instructions |
| CLI `enrichitinerary` | JSON or generated HTML, plus a text-model endpoint | New enriched JSON |
| CLI/MCP `matchitinerary` | Indexed video and JSON or generated HTML | Match status, candidates and matched-day context |

Exports and CLI enrichment default to configured `data_dir\itineraries`;
`output_path` selects another destination. Existing outputs are protected.
**Successful HTML export deletes its input JSON.** Failed HTML generation
retains the JSON; cleanup failures log a warning. HTML inputs remain unchanged.

## From a source document to HTML

| Input | Step | Output |
|-------|------|--------|
| PDF, Word, HTML or text document | The calling assistant reads the source using its client's document capabilities and the `formatitinerary` prompt | Itinerary JSON containing the documented facts |
| JSON and any requested enrichment gaps | The assistant optionally verifies missing locations or practical details using available research tools | Completed JSON with concise travel descriptions |
| Completed JSON | `exportitinerary` calls the existing renderer directly | Printable HTML with embedded itinerary data |

Source-document access belongs to the calling client. `extractitinerary` reloads
Thea-generated HTML; it is not the source-document interpretation step.
Once the JSON is ready, one export call produces the HTML.

Each day uses either one narrative Description or multiple activities with
distinct time-of-day labels. Clock times can remain within narrative prose.
The renderer selects Description when all days have at most one activity;
otherwise it uses period columns, with untimed days spanning the schedule.
Night appears when it contains meaningful text. Dates, bookings, optional plans
and genuine conflicts remain part of the trip.

This command renders saved JSON through the packaged HTML templates:

```powershell
thea exportitinerary "C:\trips\trip.json" --output-path "C:\trips\trip.html"
```

The HTML retains the full class data after JSON cleanup. Regenerate the document
when the plan changes so the visible table and embedded data stay consistent.
This command returns that embedded object:

```powershell
thea extractitinerary "C:\trips\trip.html"
```

## Enrichment

### Assistant-driven enrichment (MCP)

`enrichitinerary` prepares data for the current calling assistant. It returns an
`itinerary` object, recording-backed `confirmed_visits`, and editing/research
instructions. The assistant researches useful gaps using its available tools,
such as the configured Exa MCP, then saves JSON and calls `exportitinerary`.
Playwright remains available for browser-dependent research.

This MCP payload supplements an existing plan with indexed media locations;
`reverse_geocode: false` keeps preparation catalogue-only:

```json
{
  "path": "C:\\trips\\trip.html",
  "directory": "C:\\videos\\trip",
  "capture_timezone": "Asia/Ho_Chi_Minh",
  "reverse_geocode": false
}
```

The directory supplements the plan rather than replacing it. Recorded dates and
GPS supply confirmed recording locations and research candidates; planned-only
stops remain planned. Venue identities still require a matching location.
The source HTML and video catalogue remain unchanged.

Directory inputs require prior indexing. Supplying the directory alone as
`path` composes an initial trip from its records. Supplied date bounds filter
records. Unless both bounds are supplied, the longest consecutive recording-date
run is selected, with the earliest run winning a tie. Missing bases use the
densest daily GPS neighbourhood. Existing hotels and supplied coordinates are
preserved.

### Endpoint-based enrichment (CLI)

The CLI uses Playwright search snippets and an explicitly selected text endpoint
to supplement descriptions and missing coordinates. This command saves a new
JSON artifact for subsequent export:

```powershell
thea enrichitinerary "C:\trips\trip.html" --model "your-text-model" --output-path "C:\trips\trip.enriched.json"
```

The optional `mcp` extra and configured Playwright command/browser are required.
`--browser-mcp-config` selects a launch configuration; otherwise project then
parent-workspace `.vscode\mcp.json` files are checked. Text credentials use
`THEA_ITINERARY_API_KEY`, or the variable named by `--api-key-env`.
Search failures, including human-verification challenges, prevent saving an
enriched artifact. [Developer details](dev.readme.md#cli-web-enrichment) describe
the browser lifecycle and evidence checks.

## Locations and configuration

Activity descriptions retain named references as `Place [latitude, longitude]`.
Immediately adjacent parentheses, hemisphere letters and degrees/minutes/seconds
are accepted too. Temporary Google Maps links in JSON take precedence over
adjacent coordinates; resolution replaces links with coordinate references.
Unresolved Maps links produce an error. Base coordinates describe the day's
city separately from individual sightseeing stops.

| Setting or option | Effect |
|-------------------|--------|
| `location_accuracy_offset` | Maximum itinerary/video matching distance; default 10 km |
| `itinerary_location_group_radius_km` | Daily base-location neighbourhood in directory enrichment; default 10 km |
| `capture_timezone` | Interpretation of naive indexed recording timestamps |
| MCP `reverse_geocode` | Optional directory place naming; default true |
| `THEA_GEOAPIFY_API_KEY` | Selects Geoapify for directory naming; otherwise Nominatim is used |

Settings follow [project configuration](../configuration.md).
Reverse geocoding retains recorded GPS and caches names in
`data_dir\places.sqlite3`. Provider failures leave unresolved names blank.
Successful naming adds attribution to trip details and provider/data links to
rendered HTML. Nominatim's sequential requests can make uncached lookups slower;
see [provider behavior](dev.readme.md#reverse-geocoding).
The optional `itinerary` dependency extra supplies `tzdata`.

## Matching requirements

Matching needs indexed recording time/GPS, dated itinerary entries and an
explicit IANA trip timezone. Naive recording times additionally require
`capture_timezone`; ambiguous local times need an explicit UTC offset.
This command collects available recording metadata before matching:

```powershell
thea index "C:\videos" --probe
```

All activity coordinates on the recording's local date are eligible. The closest
location within the configured radius wins; equal-distance matches are ambiguous.
Planned periods are reference information rather than eligibility gates.
Days with no activity coordinates can use their base coordinates.
Stored filesystem-time fallbacks or approximate locations affect reliability.

This command reports `matched`, `ambiguous`, `no_match` or `missing_metadata`:

```powershell
thea matchitinerary "C:\videos\clip.mp4" --itinerary "C:\trips\trip.html"
```

This command passes a unique matched day's context to the selected caption model:

```powershell
thea caption "C:\videos\clip.mp4" --model "your-image-capable-model" --itinerary "C:\trips\trip.html"
```

Caption itinerary input is generated HTML, loaded once per operation.
`--itinerary-start-date` and `--itinerary-timezone` can fill missing trip metadata;
conflicting values are rejected. Directory captioning selects indexed catalogue
members. Captioning uses planned context only when consistent with visible frames.
