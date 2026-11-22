# Itineraries

[Back to Thea](../../README.md) | [Developer guide](dev.readme.md)

The `itinerary` module turns text-based travel documents into reusable typed
itineraries, formats their documented facts into printable HTML, and optionally
provides recording-date/GPS-matched context to video captioning.

Input documents can use narrative text, lists, tables or mixed layouts. Format
readers recover readable text and structural boundaries; the selected LLM maps
the complete content into the `Itinerary` class schema. The reference HTML
template controls export presentation only.

## Independent operations

| CLI / MCP name | Purpose |
|----------------|---------|
| `extractitinerary` | Extract HTML/HTM, text PDF, DOCX, DOC, TXT or Markdown into validated JSON using an explicitly selected text model. |
| `exportitinerary` | Format saved JSON as a professional day/hotel/city and morning/afternoon/evening/night HTML table, without inference or enrichment. |
| `enrichitinerary` | Search for missing-period recommendations and place coordinates; save sourced suggestions separately from documentary facts. |
| `matchitinerary` | Match an indexed video's stored recording time and coordinates to a planned activity. |

Outputs are new files under configured `data_dir\itineraries` unless
`output_path` selects another destination. Existing files are never overwritten.
Successful HTML export deletes its input JSON. Cleanup failures are warning logs
only; failed HTML generation retains the JSON. Complete any JSON-based matching
or enrichment before export.
No itinerary is automatically inserted into the video catalogue.

The optional `itinerary` dependency extra contains `pypdf`, `python-docx` and
`tzdata`; select the existing compatible environment before installing it.
Legacy binary DOC additionally needs an existing LibreOffice `soffice` on PATH,
or can be saved as DOCX first. Documents must contain text; there is no OCR.

## Usage

This extracts documented facts into `trip.json`. The text model must already be
served by an OpenAI-compatible chat endpoint supporting JSON-schema responses.
Its context window must accommodate the complete document, schema and output.
The supplied timezone resolves the itinerary's local clock; it does not guess
the timezone of naive media timestamps.

```powershell
thea extractitinerary "C:\trips\original.html" --model "your-text-model" --timezone Asia/Kolkata --output-path "C:\trips\trip.json"
```

This formats the saved facts into printable HTML without calling a model, then
removes the input JSON after the HTML has been written.
Missing fields remain blank or absent; recommendations are not included.
The Night column is omitted when every day lacks night information; empty
morning/afternoon/evening columns remain. Hotel, city and room details appear
without internal property labels. `Location: latitude, longitude` appears in the
first column only when base coordinates are non-null. Accommodation links are
not retained in the structured itinerary or HTML.

```powershell
thea exportitinerary "C:\trips\trip.json" --output-path "C:\trips\trip.html"
```

This searches public place/activity information using Playwright MCP and saves
a separate enriched JSON. Browser research uses DuckDuckGo's HTML search page
and requires no search API key. The text endpoint interprets result titles,
snippets and URLs; suggestions retain their citations for review.

```powershell
thea enrichitinerary "C:\trips\trip.json" --model "your-text-model" --output-path "C:\trips\trip.enriched.json"
```

Browser enrichment requires the optional `mcp` extra and the existing Playwright
MCP command/browser prerequisites. Thea finds a `playwright` stdio entry in the
project's `.vscode\mcp.json`, then the parent workspace's `.vscode\mcp.json`.
`--browser-mcp-config PATH` selects another JSON configuration explicitly.
Both VS Code `servers` and `mcpServers` mappings are supported.

Each search launches the configured command in a headless, isolated session,
discovers browser tools, reads up to five results, then closes its browser and
connection. Existing editor browser sessions and configuration stay unchanged.
Searches have a 30-second budget, with up to five seconds for browser cleanup.
Missing tools/browser installation, blocked pages and changed result layouts
surface as failures. No enriched artifact is saved when research fails.

This checks one video's indexed metadata without generating a caption.
`matched`, `ambiguous`, `no_match` and `missing_metadata` are distinct outcomes.

```powershell
thea matchitinerary "C:\videos\clip.mp4" --itinerary "C:\trips\trip.json"
```

This captions using a unique itinerary match as planned context. Missing or
ambiguous matches leave the visual caption prompt without itinerary context.
The result includes `itinerary_match` for inspection.

```powershell
thea caption "C:\videos\clip.mp4" --model "your-vision-model" --itinerary "C:\trips\trip.json"
```

All commands have identically named MCP tools, with underscored parameters.
For example:

```json
{
  "path": "C:\\trips\\original.html",
  "model": "your-text-model",
  "timezone": "Asia/Kolkata",
  "output_path": "C:\\trips\\trip.json"
}
```

Call that payload with `extractitinerary`, then pass its returned `output` to
`exportitinerary`. Text credentials come from `THEA_ITINERARY_API_KEY` or the
named `api_key_env`; they are not tool arguments or saved output.

## Python model

```python
from itinerary import Itinerary, ItineraryDay, extractItinerary
from itinerary.extraction import OpenAICompatibleTextBackend
from itinerary.rendering import ItineraryHtmlRenderer

trip = extractItinerary(
    r"C:\trips\original.html",
    backend=OpenAICompatibleTextBackend(model="your-text-model"),
    timezone="Asia/Kolkata",
)
assert isinstance(trip, Itinerary)
assert all(isinstance(day, ItineraryDay) for day in trip.days)
json_text = str(trip)
json_ready_mapping = trip.to_dict()
native_attributes = trip.__dict__
html = ItineraryHtmlRenderer().render(trip)
```

`__dict__` retains normal Python values, including dates and nested objects.
`to_dict()` recursively produces JSON-ready strings, arrays and mappings.
`Itinerary.from_dict()` validates a JSON round trip.

Days preserve the requested date, morning/afternoon/evening, base location,
coordinates, accommodation and room details. They also support night,
`day_number`, a day-level `summary`, `extra_details` and activity-level locations. Unknown dates
remain `None`; `--start-date YYYY-MM-DD` explicitly resolves relative numbered
days and rejects conflicts. Plans without stated activity times belong in `summary`.
Summary text also appears in HTML day details.

## Matching requirements

Video-backed itinerary operations require prior indexing in the configured
SQLite catalogue. `matchitinerary` and itinerary-assisted captioning read stored
`creation_time`, `latitude` and `longitude`. Missing file/directory records raise
an error directing the caller to index the source directory first.

This command explicitly indexes a directory and extracts available embedded
time/location metadata before itinerary-assisted processing:

```powershell
thea index "C:\videos" --probe
```

Itinerary-assisted directory captioning selects its recursive video list from
SQLite. It processes only those records; indexing is how newly added videos
become available. Matching performs read-only queries and does not probe media,
scan folders, infer new locations or create records. Document extraction,
HTML export and public-web suggestions operate on itinerary documents independently.

The itinerary needs an explicit IANA timezone and dated entries. A naive indexed
timestamp additionally needs the caller's `capture_timezone`; ambiguous DST
wall times are rejected. Missing indexed time/coordinates produce
`missing_metadata`; explicitly reindex with `--probe` to collect available
metadata. The catalogue's single timestamp can contain a filesystem creation
fallback, and coordinates can be approximate. Their original provenance is not
stored; inspect indexed values before relying on a match.

Local buckets are morning 05:00-11:59, afternoon 12:00-16:59,
evening 17:00-21:59 and night 22:00-04:59. Night after midnight belongs to its
actual calendar date; no previous-day reassignment is inferred. These buckets
describe the recording, not eligibility: itinerary periods are references.
All activities and places mentioned in any description or `summary` on that
date are eligible when coordinates are available.

The maximum distance defaults to 10 km via
`config\settings\settings.json`'s `location_accuracy_offset`, with the usual
local override. Activity locations take precedence; a named activity lacking
coordinates is not silently assigned the hotel's coordinates. The closest
eligible location within the radius wins; equally close candidates are ambiguous.
Days without activity-level locations use base coordinates with their period
text, summary or remaining day descriptions. A base-vicinity match is not proof
of any remote stop. Caption context includes trip metadata and every field of
the matched day, not just the winning description.

Web enrichment never changes dates, bookings or factual day fields. Proposed
coordinates remain separate as sourced lookups. A unique coordinate lookup for
a documented place can supply its missing matching coordinates; conflicting
lookups stay unresolved. Recommendations never establish attendance or supply
matching locations. Internet search cannot establish a missing personal
schedule. Matching context must remain consistent with visible frames.

Generating or correcting itineraries from a folder of images/videos is
**deferred**. The typed models and separate services provide its future output
boundary; none of these commands currently reconstructs a trip from media.
