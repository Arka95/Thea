---
name: thea-mcp
description: Use Thea CLI or MCP tools to analyze, index, slice, merge, crop, pan and caption existing video.
user-invocable: true
---

# Thea video commands

Read `AGENTS.md`, `README.md` and `docs\mcp\README.md` for current contracts.
The root `mcp_server.py` launcher is configured as `thea` in `.vscode\mcp.json`.
Use an available client's tool-discovery mechanism before invoking MCP tools.
Do not assume configuration alone makes tools available in the current client.

Tools are `presets`, `downscale`, `analyze`, `slice`, `pipeline`, `merge`,
`crop`, `centercrop`, `ratiocrop`, `pan`, `caption`, `index`, `importindex`
and `search`, plus `extractitinerary`, `exportitinerary`, `enrichitinerary` and
`matchitinerary`. Names match
`thea <command>`; `thea-index` remains an indexing alias. CLI hyphenated options
use underscored MCP parameters. Use existing Python APIs rather than subprocess
CLI invocation when developing inside Thea.

## Common calls

- Full-duration portrait pan: `pan({"path": "C:\\videos\\clip.mp4"})`.
  Default is 9:16, left-to-right; vertical-only travel uses top-to-bottom.
  Supply a complete `resolutionx`/`resolutiony` pair or `ratiox`/`ratioy` pair,
  never both. `duration` trims from the beginning; it never changes playback speed.
- Crop: `crop({"path": "C:\\videos\\clip.mp4", "width": 1000, "height": 600, "x": 100, "y": 200})`.
  Coordinates are the crop's top-left in displayed-source pixels.
- Caption: `caption({"path": "C:\\videos\\clip.mp4", "model": "your-vision-model"})`.
  The selected image-capable endpoint must already be running. Never invent a
  model ID or treat editor text-only models as vision models.
- Index: `index({"root": "C:\\videos"})`.
  Always give `root` explicitly. Every catalogue tool uses configured
  `data_dir\video-index.sqlite3`; per-command `db` is no longer supported.
  Add `report_path` pointing to a new JSON for full path/count audits. Inspect
  `scan.complete`, `scan.limited`, per-directory counts and errors; top-level
  `distinct` includes earlier database contents. Do not equate discovered paths
  with distinct content hashes or claim a live scan is an atomic snapshot.
  Writable catalogue operations atomically remove retired metadata columns.
  Inspect `schema.columns` and `schema.removed_columns` in the index response.
  Reload an existing server process after code changes before applying migration.
- Import old catalogues: `importindex({"paths": ["E:\\Thea\\old.sqlite3"]})`.
  Sources remain untouched; retain them until the merge is verified.
- Search: `search({"query": "kayaking in ningbinh", "limit": 10})`, optionally with
  `country`, `place`, `date_from`, `date_to` (YYYY-MM-DD). Thea ranks by meaning
  and keywords over stored descriptions/tags/places; pass the user's words as
  the query. Return the ranked paths and descriptions; do not claim matches
  are visually verified. Results include all retained fields, array-valued
  `tags`, computed `score`, `matches` and `exists`. If `semantic.status` is
  `unavailable`, report its `reason` (usually the missing `search` extra).
- Extract itinerary: `extractitinerary({"path": "C:\\trips\\trip.html"})`.
  Reads the embedded class data from Thea-generated HTML/HTM and returns the
  structured itinerary. No model, network access or output file. Source
  PDF/DOC documents are interpreted by the calling assistant through the
  formatitinerary prompt, not by application code.
- Format itinerary: `exportitinerary({"path": "C:\\trips\\trip.json"})`.
  Generates printable HTML using only documented facts, without inference.
  Successful export deletes the input JSON; cleanup failures only log a warning.
  The HTML retains versioned class data for matching/captioning after JSON cleanup.
  Clients supply generated files unedited; older HTML needs re-export.
- Assistant formatting prompt (MCP only): discover/get prompt `formatitinerary`,
  optionally passing source text in `itinerary`. This is a prompt, not a tool.
  Follow its sample JSON and professional editing/location instructions.
  The calling assistant reads user attachments, verifies applicable coordinates,
  generates only the expected itinerary JSON and saves it to a new file. Choose
  coherent period sections or one untimed description naturally for each day;
  isolated time references do not require slots. Then call the existing
  exportitinerary tool to render HTML; never generate or patch HTML/CSS yourself.
  Preserve facts and conflicts; never guess missing coordinates or copy fictional
  example content. Successful export deletes the intermediate JSON. The prompt
  itself does not process documents, write files or call another model. There is
  no corresponding CLI command.
- Enrich itinerary: `enrichitinerary({"path": "C:\\trips\\trip.html"})`.
  Returns itinerary JSON, separate directory-confirmed `confirmed_visits`, and
  research instructions for the calling assistant; no separate model endpoint.
  Supply HTML plus optional `directory` to supplement the plan. Recorded dates
  and GPS supply visit evidence and become primary research candidates;
  planned-only stops remain planned. A directory alone in `path` can establish
  the initial itinerary. Directory inputs require prior indexing and share
  enrichFromDirectory composition; capture_timezone resolves naive recording times,
  and reverse_geocode=false disables network naming. Update verified missing
  details using available research MCPs, such as configured Exa search/page-fetch
  tools or Playwright for browser interaction. Render the updated JSON through
  exportitinerary.
  Follow formatitinerary's class/editing rules.
  CLI `thea enrichitinerary --model ...` is a separate endpoint-based operation,
  not the MCP enrichment path.
- Match itinerary: `matchitinerary({"path": "C:\\videos\\clip.mp4", "itinerary": "C:\\trips\\trip.html"})`.
  Reads indexed capture time/coordinates. Missing SQLite records require an
  explicit `index` call first; use `probe=True` to collect available metadata.
  Caption accepts only generated itinerary HTML, without text-model extraction.
  Invalid HTML and other input formats fail before inference.
  Only a unique closest same-date GPS match supplies planned context. Itinerary
  time periods are references, not matching gates; all descriptions on that
  date are eligible. Complete matched-day fields reach the caption prompt.
  Distance radius is
  configured by `location_accuracy_offset` in kilometres (default 10).
  Itinerary-assisted directory captioning selects only indexed video records.
  `capture_timezone` must be explicit for naive indexed recording times.
  Directory composition is a Python API: `itinerary.enrichFromDirectory(root, itinerary=None)`.
  It reads SQLite, selects the longest consecutive date run unless outer trip dates
  are supplied, and uses the densest daily GPS neighbourhood for missing bases.
  `itinerary_location_group_radius_km` configures that neighbourhood (default 10 km).
  Names use Geoapify when `THEA_GEOAPIFY_API_KEY` exists, otherwise logged Nominatim
  fallback with caching/rate limits. Failed lookups retain coordinates and leave
  unresolved names blank; `reverse_geocoder=False` explicitly disables network naming.
  MCP enrichitinerary exposes this directory operation; there is no directory CLI.

Persist only the slim organizing schema: identity, device, basic video properties,
description, user-managed tags and the five requested location fields.
`creation_time` prefers embedded recording time; filesystem creation time is the
fallback, never modification time. Reindexing preserves known recording times.
Do not copy codec/audio/container/probe data or arbitrary file tags into records.
Indexing probes embedded metadata and resolves GPS to country offline by default.
`geocode=False` skips country lookup. To skip probing too, set both `probe=False`
and `geocode=False` with `infer_loc=False`.
Missing country/state names automatically use recognized folder-place names;
that name-only fallback does not manufacture GPS coordinates.

Caption accepts a file or directory and saves successful text into
`videos.description`. It automatically supplies indexed country/state context,
marking folder inference approximate. Directory mode is recursive/sequential;
inspect `complete` and per-file `errors`. Failed inference retains existing
descriptions. Do not equate generated text with reviewed visual accuracy.
Temporary JPEG cleanup belongs to the core captioner and runs on success or
failure. `sample.image_path` is null after cleanup. Supply `contact_sheet` only
to retain an explicit new JPEG; never remove user-provided images.

Pass `output_path` for crop/pan/merge destinations. Processing `output` is a
directory except analyze, where it is `csv`/`pkl` for batch reports. Settings
and optional local overrides determine default output locations.

Check MCP `is_error` before reading `structured_content`. Report the actual
returned path; crop/pan no-ops may return the source without creating a file.
Preserve source footage and existing output protections. Caption credentials
come from `api_key_env` (default `THEA_CAPTION_API_KEY`), not tool arguments
containing the secret itself. Do not start a model, download weights or run
real media unless the user's task calls for it. No video generation.
