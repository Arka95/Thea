# CLI and MCP development

[Back to Thea](../../README.md) | [Usage](README.md)

`src\main.py` owns argument parsing and `run_command`, the shared dispatcher.
`src\cli\commands.py` adapts crop/pan, caption, indexing, import and search APIs; existing
processing handlers now also return structured results without removing CLI
logging. `video_metadata.walkdir.index_videos` provides the quiet indexing API used by both
interfaces; `thea-index` retains its existing console summary.

`src\itinerary\operations.py` owns the four itinerary adapters; their arguments
are parsed/dispatched by `main`. MCP enrichment is a separate thin adapter:
it loads generated HTML and optionally supplements it through
`prepare_directory_enrichment` (shared with `enrichFromDirectory`). It returns
the plan, recording-only `confirmed_visits` and assistant research instructions
without using the CLI's text-model backend.
See [itinerary internals](../itinerary/dev.readme.md).

`src\cli\mcp.py` lazily imports the optional MCP v2 SDK, registers typed tools,
and calls the same dispatcher. Root `mcp_server.py` and installed `thea-mcp`
launch it. The CLI does not require the MCP extra. SDK input schemas validate
tool arguments; media bounds/codec checks remain in their owning APIs.
Each operation holds a process-local lock and resets its metrics. Only the
stdio launcher configures stderr logging; it never invokes CLI printing.

Caption defaults use an auto-cleaned JPEG below resolved `data_dir\captions`.
Cleanup belongs to `SampledCaptioner.caption_video`, not the MCP transport;
the core also handles direct Python calls and failed/partial attempts.
Explicit existing JPEG destinations are rejected. The adapter validates paths
and positive sampling/timeout settings before invoking the sampler or endpoint.
API keys are read at the interface boundary from the named environment variable
and are not included in results.
Caption directory batching is owned by the adapter; it persists each successful
description before proceeding. `video_metadata.catalogue` supplies the shared path,
metadata merge, locale enrichment, read-only legacy import and ranked search.
No operational Python client script is needed to batch or query the catalogue.

`pipeline --output` now selects the run's output root; it was previously parsed
but ignored. Other existing defaults, aliases and Python APIs are retained.

## Validation

```powershell
python -m pytest src\cli\tests src\video_metadata\tests\test_walkdir.py src\cropandpan\tests src\sampled_captioner\tests -q
python -m black --check src\main.py src\cli src\video_metadata\walkdir.py mcp_server.py
python -m ruff check src\main.py src\cli src\video_metadata\walkdir.py mcp_server.py
```

Unit tests fake media APIs and endpoints. MCP tests use the SDK's in-process
client, compare tool schemas with every CLI parser, and check dispatch, defaults,
structured results and errors. They require the optional MCP v2 SDK; without it
only that protocol-test module is skipped. Subprocess/real-media protocol checks
are explicit opt-in integrations, not routine units.

Keep the root command reference, MCP parameter table, client configuration and
`.github\skills\thea-mcp\SKILL.md` consistent when changing the public interface.
The upstream [SDK documentation](https://py.sdk.modelcontextprotocol.io/) covers
the MCP v2 server/client contract.
