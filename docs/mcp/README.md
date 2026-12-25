# Thea MCP commands

[Back to Thea](../../README.md) | [Developer guide](dev.readme.md)

The local stdio server exposes the operations in the
[complete CLI reference](../../README.md#usage), with assistant-driven enrichment
instead of the CLI's separate text endpoint. It does not start a model,
download weights, or process media merely by being imported or listing tools.

## Setup

Select the existing compatible Thea environment first. The optional dependency
is declared as `mcp>=2.0,<3` in `pyproject.toml`.
For an already-provisioned runtime, install just the SDK and refresh entry points
without replacing the existing video/CUDA packages:

```powershell
python -m pip install "mcp>=2.0,<3"
python -m pip install --no-deps -e .
```

In a new compatible environment, `python -m pip install -e ".[mcp]"` installs
the runtime and optional SDK together. No additional CLI extra of the SDK is
required.

The checked-in `.vscode\mcp.json` defines the `thea` connection using this
checkout's `.venv` and root launcher. Adjust the Python executable if your
selected environment differs. Other clients can use an absolute executable and
script path:

```json
{
  "command": "C:\\projectWorkspace\\Thea\\.venv\\Scripts\\python.exe",
  "args": ["C:\\projectWorkspace\\Thea\\mcp_server.py"],
  "cwd": "C:\\projectWorkspace\\Thea"
}
```

`thea-mcp` is an equivalent installed launcher. A client starts/stops the stdio
process; no persistent web server is required. Diagnostics use stderr and stdout
is reserved for MCP. Filesystem paths refer to the server's machine.

## Tools and parameters

| MCP tool | Corresponding CLI | Parameters |
|----------|-------------------|------------|
| `presets` | `thea presets` | None |
| `downscale` | `thea downscale PATH` | `path`, `preset`, `config`, `output`, `width`, `lossless` |
| `analyze` | `thea analyze PATH` | `path`, `preset`, `config`, `output`, `output_path` |
| `slice` | `thea slice PATH` | `path`, `preset`, `config`, `output` |
| `pipeline` | `thea pipeline PATH` | `path`, `preset`, `config`, `output` |
| `merge` | `thea merge` | `paths` or `manifest`, plus `output_path` |
| `crop` | `thea crop PATH WIDTH HEIGHT X Y` | `path`, `width`, `height`, `x`, `y`, `output_path` |
| `centercrop` | `thea centercrop PATH WIDTH HEIGHT` | `path`, `width`, `height`, `output_path` |
| `ratiocrop` | `thea ratiocrop PATH RATIOX RATIOY` | `path`, `ratiox`, `ratioy`, `output_path` |
| `pan` | `thea pan PATH` | `path`, `resolutionx`, `resolutiony`, `ratiox`, `ratioy`, `startx`, `starty`, `endx`, `endy`, `duration`, `output_path` |
| `caption` | `thea caption PATH --model MODEL` | `path`, `model`, `base_url`, `api_key_env`, `timeout_sec`, `contact_sheet`, `sampling_video`, `sample_count`, `frame_width`, `frame_height`, `columns`, `location_in_metadata`, `timestamp_in_metadata`, `context`, `itinerary`, `capture_timezone`, `itinerary_start_date`, `itinerary_timezone` |
| `extractitinerary` | `thea extractitinerary PATH` | `path` (Thea-generated HTML/HTM only) |
| `exportitinerary` | `thea exportitinerary PATH` | `path`, `output_path` |
| `enrichitinerary` | Assistant-driven MCP variant | `path` (generated HTML or indexed directory), optional `directory`, `capture_timezone`, `reverse_geocode` (default true) |
| `matchitinerary` | `thea matchitinerary PATH --itinerary HTML` | `path`, `itinerary`, `capture_timezone` |
| `index` | `thea index` / `thea-index` | `root`, `limit`, `report_path`, `probe`, `geocode`, `infer_loc` |
| `importindex` | `thea importindex DB [DB ...]` | `paths` |
| `search` | `thea search QUERY` | `query`, `limit`, `country`, `place`, `date_from`, `date_to` |

For CLI-backed tools, hyphens become underscores in MCP parameter names.
`enrichitinerary` instead prepares data/instructions for the calling assistant;
it has no model or endpoint argument.
Indexing probes embedded metadata and resolves GPS to country offline by default.
Pass `geocode: false` to skip country lookup (CLI `--no-geocode`).
To skip probing, pass both `probe: false` and `geocode: false` and leave
`infer_loc` disabled (CLI `--no-probe --no-geocode`).
Location-enrichment flags still require probing.
`output` means a directory for downscale/slice/pipeline but a batch-report format
(`csv`/`pkl`) for analyze. A custom `config` overrides `preset`.
Pass an explicit indexing `root`; the legacy default remains `D:\`.
All catalogue tools use configured `data_dir\video-index.sqlite3`, never a
tool-specific database. The former `db` parameter is intentionally retired.

Itinerary tools use standalone artifacts, not the video table.
Separately, MCP exposes the **prompt** `formatitinerary` with optional source
text in `itinerary`. It supplies sample JSON and instructions for professional
wording, coordinates and natural selection of timed sections or one Description. The calling
assistant saves only the expected JSON and calls existing `exportitinerary` to
render HTML, rather than generating HTML itself. The prompt performs no document
processing or file writes and calls no model endpoint. Retrieve it through the client's MCP
prompt interface, not `call_tool`. See
[source-document workflow](../itinerary/README.md#from-a-source-document-to-html).
`extractitinerary` returns embedded class data from generated HTML without a model,
network access or a new file. `exportitinerary`
formats only existing facts, following the reference-style day/hotel/city table.
After successfully writing HTML it deletes the input JSON; cleanup failures
only log a warning. Generated HTML retains a versioned class payload and remains
reusable after JSON cleanup. Its page, row and CSS templates stay independent of
the embedded data contract; clients supply the generated HTML unedited.
`enrichitinerary` returns the supplemented `itinerary`, separate `confirmed_visits`
from directory recordings, and research instructions. Supply generated HTML in
`path` plus an optional `directory`; both sources are used together. The calling
assistant uses confirmed recording locations as research candidates with its
available MCPs, such as configured Exa search/page-fetch tools or Playwright
for browser interaction, adds verified details to JSON and calls
`exportitinerary`. Planned-only stops
remain distinct from confirmed visits. No extra text endpoint is involved.
Directory paths use the same metadata composition as `enrichFromDirectory`.
A directory alone in `path` can also establish the initial itinerary.
These reads do not scan media or change the catalogue; indexing is a prerequisite.
`reverse_geocode: false` disables optional network naming. Original HTML remains
unchanged. The separate CLI enrichment command retains its endpoint-based flow.
`matchitinerary` reads indexed
recording time/coordinates. Optional caption `itinerary` uses Thea-generated
HTML, loaded directly without a text model; other caption itinerary formats are rejected.
Older HTML without the payload must be exported again. Invalid HTML fails before
inference rather than falling back to an LLM. Captioning preserves the explicitly
selected model and uses the uniquely closest same-date GPS match.
Periods are references, not eligibility gates. Coordinates are read directly from
activity descriptions, with city fallback only when the day lacks stop coordinates.
See [itineraries](../itinerary/README.md) for all contracts.
Video-backed itinerary operations require existing SQLite records. Missing
catalogue records fail with instructions to index first; itinerary-assisted
directory captioning selects only catalogue members.

## Examples

Call tool `pan` with:

```json
{"path": "C:\\videos\\clip.mp4"}
```

This uses the original video's full duration, a largest-fitting exact 9:16 crop,
and left-to-right travel without changing playback speed. If only vertical
travel is available it moves top-to-bottom. Optional `output_path` selects a new
destination; otherwise configured `data_dir\cropandpan` is used.
The [crop/pan contract](../cropandpan/README.md) still applies.

Call tool `caption` with:

```json
{
  "path": "C:\\videos\\clip.mp4",
  "model": "your-image-capable-model",
  "base_url": "http://localhost:1234/v1",
  "location_in_metadata": true
}
```

The endpoint must already serve the selected image-capable model. Set
`THEA_CAPTION_API_KEY` in the server's environment when authentication is needed,
or name another variable with `api_key_env`. The result includes the caption,
model, contact-sheet path and sampling metadata. Existing contact sheets are
not overwritten by this command.
Default intermediate images are cleaned by the core captioner, including on
failure; their returned `sample.image_path` is null. An explicit `contact_sheet`
path requests retention.
Successful captions populate `videos.description`, using indexed country/state
as prompt context. Folder-derived locale remains approximate. A directory
`path` enables recursive native batching; inspect `complete` and per-file
`errors`, not just MCP `is_error`. Existing descriptions survive failed inference.

Call tool `search` with:

```json
{"query": "kayaking in ningbinh", "limit": 10}
```

Results contain every retained record field, including array-valued `tags` and
the single `creation_time`, plus computed `score`, `matches` and `exists`;
no symlink privileges are needed. Thea ranks results itself by meaning and
keywords over stored descriptions, tags and places, so the client only passes
the query; see [video search](../video_search/README.md). `importindex({"paths": ["E:\\Thea\\old.sqlite3"]})`
merges a legacy store read-only into the canonical destination.
Writable catalogue tools migrate retired technical/provenance/timestamp columns
automatically; the `index` result's `schema` reports physical columns, removals
and counts before indexing. Search remains read-only. See the
[stored metadata contract](../video_metadata/README.md#stored-metadata).

## Results and failures

Tools return JSON in MCP `structured_content` and readable content. Crop/pan
return `{"output": "<absolute path>"}`; a no-op can return the source path.
Motion analysis returns statistics/windows rather than per-frame score arrays.
Batch analysis reports its saved file and compact results; pipeline returns
source, analysis copy, clips, windows and metadata per input.
Index returns save-attempt/distinct counts and up to eight sample records.
Its `scan` separates current-run discovery, skips, duplicate signatures,
per-folder counts and scan/read errors from the whole catalogue's distinct
contents. Pass `report_path` for a new JSON containing every discovered path
and all errors; see [count audits](../video_metadata/README.md#count-audits).

Check `is_error` before using a result. Expected path/argument errors provide
actionable messages. Existing processing behavior, including legacy output
overwrite/failure policies, remains owned by each underlying operation.
Operations are serialized inside a server process so process-local metrics and
media work from separate requests do not overlap.
