# Itinerary development

[Back to Thea](../../README.md) | [Usage](README.md)

## Ownership and extension points

| Component | Contract |
|-----------|----------|
| `models.py` | Dataclasses and validation, recursive JSON serialization, native `__dict__`. Documentary facts and sourced enrichment are separate fields. |
| `documents.py` | Text-only document reading. HTML parsing strips scripts/styles and repeats table-column headers beside their cells; DOCX visits paragraphs/nested tables in order. PDF/DOCX dependencies load only when needed. |
| `extraction.py` | `StructuredTextBackend` protocol, explicitly selected compatible text backend, `ItineraryExtractor.extractItinerary()` and convenience function. No web enrichment. |
| `browser_search.py` | Lazy Playwright MCP client, project/parent config discovery, isolated browser lifecycle and bounded DuckDuckGo snippet extraction. A worker event loop supports synchronous and async callers. |
| `enrichment.py` | `WebSearchProvider` protocol and `ItineraryEnricher`. One search and at most one text request per eligible day, no automatic retries. Source URLs are checked against evidence. |
| `matching.py` | `MediaCapture` reads stored time/coordinates through read-only catalogue lookup. Pure same-date/haversine matching selects the closest documented place, with periods as reference. Match context retains all fields of the selected day. |
| `rendering.py`, `templates` | Deterministic escaped HTML with separate page, row and CSS assets; configurable `ItineraryColumn` objects. No model or search access. |
| `operations.py` | Thin shared CLI/MCP boundary, environment credentials, reusable JSON loading and exclusive new-file persistence. |

After successful HTML persistence, `cmd_exportitinerary` deletes only the input
JSON. An `OSError` during cleanup logs its error type as a warning without
failing export. HTML rendering/write failures retain the input for recovery.
Run JSON-dependent captioning, matching or enrichment before exporting.

`src\main.py` owns CLI parsing/dispatch; `src\cli\mcp.py` registers the same
names/parameters. `SampledCaptioner.caption_video()` optionally accepts a typed
`Itinerary`; core captioning owns matching and contact-sheet cleanup. CLI loads
an itinerary once per file/directory operation and passes the configured radius.
With an itinerary, directory selection and per-file metadata use
`tools.catalogue.indexed_videos`; existing records supply identity and locale
directly. A missing file/directory raises an indexing prerequisite error before
sampling or model calls. The ordinary caption path retains its existing behavior.

The HTML layout follows the supplied reference's green, alternating-row
day/hotel/city table, adding a document title and a Night column only when at
least one day has meaningful night text or activity information. Blank night
placeholders do not create a column; other time columns are never auto-hidden.
Hotel/city/room values render without model-property labels. Non-null base
coordinates render as `Location: latitude, longitude`; null coordinates produce
no line. Template assets
are package data; they contain layout only, not the reference's travel content.
All itinerary values are escaped, including fields added later. Displayed
columns render in the main table; other populated dataclass fields render in
the day/trip detail panels. Enrichment is explicitly excluded from the factual
export. Recommendations need a separate future presentation if desired.

To extend the model, add descriptive dataclass fields/validation and regression
tests. The extraction example is built from the dataclasses rather than a
duplicate field list. The HTML detail fallback picks up new fields; change
columns or template assets only when a specific layout is wanted.
Day `summary` stores the factual overall plan, including untimed activities;
extraction keeps unspecified periods empty.
Matching considers named places across every period and summary on the recording
date. A unique sourced lookup can supply missing place coordinates; it cannot
replace them with hotel coordinates. The closest eligible place wins, with
equal-distance candidates remaining ambiguous. Date/radius checks stay mandatory.
Summary candidates expose `time_of_day: null`; older JSON defaults to an empty
summary. Loading legacy JSON moves former day notes into an empty summary and
discards the removed trip notes field; neither field is exported.
Use `extra_details` for documentary content outside named fields, rather than
silently discarding it or accepting arbitrary model-produced object keys.
Accommodation link/URL/website entries are intentionally discarded during model
construction, including when loading older JSON. Extraction also instructs the
model to omit them; source-document links do not become stored itinerary fields.

Extraction accepts up to 120,000 source characters. Local format readers recover
text, headings, lists and table labels; the complete document goes to the selected
text endpoint in one request. The LLM interprets arbitrary layouts and maps facts
into the dataclass-derived response schema, which requires every field and at
least one day. Explicit day numbers are preserved; unnumbered documented days
are numbered in source order. Untimed activities remain in the day summary.
No source-template field assignment or heading-based request splitting occurs.
Custom text backends accept the keyword-only `schema` argument to `generate_object`.

The endpoint context window must accommodate the source, schema and generated
itinerary; the character limit is not a model-context guarantee. Extraction
rejects malformed JSON, truncated responses, empty itineraries, duplicate days,
invalid fields, enrichment and contradictory date ranges. Structural validation
does not establish complete or faithful extraction of source facts.

Legacy DOC conversion uses an isolated temporary LibreOffice profile and
temporary DOCX, a 60-second timeout and no source modifications. Tests fake the
converter. Existing LibreOffice is optional; do not install it or run a real
converter as a unit check.

Web snippets are evidence for suggestions, not authoritative proof. Only named
documentary locations, including places in day descriptions, can receive place lookups. Missing periods can receive
recommendations; actual attendance, dates and bookings cannot be recovered from
public sources. Enrichment is explicit and writes a new artifact. Text-provider
credentials are read from the named environment variable at the boundary.
Browser search reuses only the selected `playwright` stdio launch entry; it adds
`--isolated` and `--headless` to an owned process per query. Configuration is read
without modification; `${workspaceFolder}` resolves against its workspace.
The project entry pins `@playwright/mcp@0.0.84`; the older workspace-local alpha
does not support the required isolation flag. Its Windows configuration uses
installed Edge rather than requiring a Chrome download. The SDK receives a
`stdio_client` transport, not server parameters directly.
Attached-browser/HTTP server configurations are rejected because browser cleanup
belongs to the research session.

The optional MCP SDK loads when research starts. Tool discovery requires
`browser_navigate`, `browser_evaluate` and `browser_close`. Evaluation reads
result rows into a small JSON object; both structured and Markdown-wrapped MCP
results are accepted. Redirects resolve to HTTP(S) source links, duplicate links
are removed, and five results are retained. Human challenges stop enrichment with
an explicit error. Unexpected layouts also fail rather than returning an
apparently successful empty search. Single-cause SDK exception groups expose
their underlying error at the synchronous boundary.
The query budget is 30 seconds; browser close gets up to five seconds during
cleanup. The transport context releases the owned server on success or failure.
An independent worker event loop avoids nesting `asyncio.run()` inside MCP
callers. Search results are snippets; the adapter does not open linked articles.

The canonical video table is unchanged. `MediaCapture.from_video()` reads only
indexed `creation_time`, `latitude` and `longitude`; missing records require an
explicit `index` operation. Missing fields remain unresolved. The catalogue
keeps one timestamp and no provenance fields, so stored filesystem-time or
approximate-coordinate fallbacks can affect matching. The read-only lookup
neither migrates schemas nor creates records. A future media-folder reconstructor
should consume separate capture
observations and produce the same `Itinerary`, with provenance/confidence for
inferred stops and user review before replacing any existing itinerary.

## Validation

Run this command for mocked module, shared-interface and caption tests:

```powershell
python -m pytest src\itinerary\tests src\cli\tests src\sampled_captioner\tests -q
```

PDF/DOCX reader units require their optional libraries; those cases skip if the
extra is absent. Tests use synthetic text/documents, fake HTTP/LLM responses and
temporary SQLite capture records and fake document conversion. Browser units fake MCP clients to cover tool discovery,
result formats, redirects, failures and cleanup. Live search, model extraction
quality and rendering in a browser remain separately requested acceptance checks.
