"""Exercise MCP schemas and tool calls in memory with faked media operations."""

import json
import sqlite3
from contextlib import closing
from unittest.mock import Mock

import pytest

import main
from cli import commands
from cli.mcp import create_server

mcp = pytest.importorskip("mcp")
if not hasattr(mcp, "Client"):
    pytest.skip("Install Thea's MCP v2 extra for protocol tests", allow_module_level=True)
Client = mcp.Client


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
async def test_mcp_exposes_cli_backed_tools_with_matching_parameters():
    async with Client(create_server()) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
    parser = main.build_parser()
    subparsers = next(action.choices for action in parser._actions if action.dest == "command")
    assert tools.keys() == subparsers.keys()
    for name, parser in subparsers.items():
        if name == "enrichitinerary":
            continue
        cli_fields = {action.dest for action in parser._actions if action.dest != "help"}
        assert set(tools[name].input_schema["properties"]) == cli_fields


@pytest.mark.anyio
async def test_mcp_enrichment_uses_caller_without_dispatching_a_model(tmp_path, monkeypatch):
    """Return generated HTML data and instructions without a model-based CLI call."""
    from itinerary import Itinerary, ItineraryActivity, ItineraryDay
    from itinerary.rendering import ItineraryHtmlRenderer

    operation = Mock(side_effect=AssertionError("Enrichment belongs to the calling assistant."))
    monkeypatch.setattr("cli.mcp.run", operation)
    itinerary = Itinerary(days=[ItineraryDay(activities=[ItineraryActivity(None, "Walk")])])
    source = tmp_path / "trip.html"
    source.write_text(ItineraryHtmlRenderer().render(itinerary), encoding="utf-8")
    async with Client(create_server()) as client:
        result = await client.call_tool("enrichitinerary", {"path": str(source)})
        tools = (await client.list_tools()).tools
    assert not result.is_error
    assert result.structured_content["itinerary"] == itinerary.to_dict()
    assert result.structured_content["confirmed_visits"] == []
    assert result.structured_content["instructions"]
    tool = next(item for item in tools if item.name == "enrichitinerary")
    assert "model" not in tool.input_schema["properties"]
    operation.assert_not_called()


@pytest.mark.anyio
@pytest.mark.parametrize("existing_plan", [False, True])
async def test_mcp_enrichment_accepts_indexed_directory_without_media_or_model(
    tmp_path, catalogue_path, existing_plan
):
    """Compose or supplement from read-only catalogue data without touching media."""
    from itinerary import Itinerary, ItineraryActivity, ItineraryDay
    from itinerary.rendering import ItineraryHtmlRenderer
    from video_metadata.models.video import Video
    from video_metadata.storage.sqlite_store import SQLiteStore

    root = tmp_path / "footage"
    with SQLiteStore(str(catalogue_path)) as store:
        store.save(
            Video(
                path=str(root / "clip.mp4"),
                name="clip.mp4",
                content_hash="indexed",
                creation_time="2023-11-18T08:00:00Z",
                latitude=10.7,
                longitude=106.7,
            )
        )
    before = catalogue_path.read_bytes()
    arguments = {"path": str(root), "reverse_geocode": False}
    if existing_plan:
        source = tmp_path / "trip.html"
        itinerary = Itinerary(
            days=[
                ItineraryDay(
                    date="2023-11-18",
                    location_base_coordinates=(20, 80),
                    accommodation_name="Existing hotel",
                    activities=[
                        ItineraryActivity(
                            None,
                            "Explore the city [10.7, 106.7]. Optional museum [20.0, 80.0].",
                        )
                    ],
                )
            ]
        )
        source.write_text(ItineraryHtmlRenderer().render(itinerary), encoding="utf-8")
        arguments.update(path=str(source), directory=str(root))
    async with Client(create_server()) as client:
        result = await client.call_tool("enrichitinerary", arguments)
    assert not result.is_error
    trip = Itinerary.from_dict(result.structured_content["itinerary"])
    assert str(trip.days[0].date) == "2023-11-18"
    assert trip.days[0].location_base_coordinates == ((20, 80) if existing_plan else (10.7, 106.7))
    confirmed = result.structured_content["confirmed_visits"]
    assert len(confirmed) == 1
    assert confirmed[0]["date"] == "2023-11-18"
    assert confirmed[0]["location_base_coordinates"] == [10.7, 106.7]
    assert confirmed[0]["activities"] == [
        {"time_of_day": "morning", "description": "[10.7, 106.7]"}
    ]
    if existing_plan:
        assert trip.days[0].accommodation_name == "Existing hotel"
        assert itinerary.days[0].activities[0].description in trip.days[0].activities[0].description
    assert catalogue_path.read_bytes() == before
    assert not (root / "clip.mp4").exists()


@pytest.mark.anyio
async def test_mcp_enrichment_requires_indexing_for_directory(tmp_path):
    """Report the indexing prerequisite instead of scanning an uncatalogued root."""
    async with Client(create_server()) as client:
        result = await client.call_tool(
            "enrichitinerary",
            {"path": str(tmp_path / "unindexed"), "reverse_geocode": False},
        )
    assert result.is_error
    assert "index" in str(result.content).lower()
    assert not (tmp_path / "data" / "video-index.sqlite3").exists()


@pytest.mark.anyio
async def test_mcp_itinerary_prompt_json_uses_existing_export(tmp_path, monkeypatch):
    """Prepare JSON through the prompt and render it through the existing MCP tool."""
    import re

    from cli.mcp import run
    from itinerary.models import Itinerary
    from itinerary.rendering import ItineraryHtmlReader

    operation = Mock(side_effect=AssertionError("A prompt must not process an itinerary."))
    monkeypatch.setattr("cli.mcp.run", operation)
    source = "Day 1: visit the gardens."
    async with Client(create_server()) as client:
        prompts = (await client.list_prompts()).prompts
        result = await client.get_prompt("formatitinerary", {"itinerary": source})
    assert "formatitinerary" in {prompt.name for prompt in prompts}
    text = result.messages[0].content.text
    sample_json = re.search(r"```json\n(.*?)\n```", text, re.DOTALL).group(1)
    expected = Itinerary.from_dict(json.loads(sample_json))
    assert "```html" not in text
    assert text.endswith(source)
    operation.assert_not_called()
    monkeypatch.setattr("cli.mcp.run", run)
    input_path, output_path = tmp_path / "trip.json", tmp_path / "trip.html"
    input_path.write_text(sample_json, encoding="utf-8")
    async with Client(create_server()) as client:
        rendered = await client.call_tool(
            "exportitinerary", {"path": str(input_path), "output_path": str(output_path)}
        )
        extracted = await client.call_tool("extractitinerary", {"path": str(output_path)})
    assert not rendered.is_error
    assert not extracted.is_error
    assert extracted.structured_content == {"itinerary": expected.to_dict()}
    assert rendered.structured_content["output"] == str(output_path)
    html = output_path.read_text(encoding="utf-8")
    assert ItineraryHtmlReader.read(html) == expected
    assert all(f'<th scope="col">{period}</th>' in html for period in ("Morning", "Evening"))
    assert expected.days[1].activities[0].time_of_day is None
    assert (
        f'<td colspan="3"><span class="text">{expected.days[1].activities[0].description}' in html
    )
    assert not input_path.exists()


@pytest.mark.anyio
async def test_mcp_pan_defaults_return_output_without_media(monkeypatch):
    operation = Mock(return_value="pan.mp4")
    monkeypatch.setattr(commands.cropandpan, "pan", operation)
    async with Client(create_server()) as client:
        result = await client.call_tool("pan", {"path": "clip.mp4"})
    assert not result.is_error
    assert result.structured_content == {"output": "pan.mp4"}
    assert operation.call_args.args == ("clip.mp4",)
    assert all(value is None for value in operation.call_args.kwargs.values())


@pytest.mark.anyio
async def test_mcp_validation_failure_does_not_run_media(monkeypatch):
    operation = Mock()
    monkeypatch.setattr(commands.cropandpan, "crop", operation)
    async with Client(create_server()) as client:
        result = await client.call_tool("crop", {"path": "clip.mp4", "width": 10})
    assert result.is_error
    operation.assert_not_called()


@pytest.mark.anyio
async def test_mcp_surfaces_actionable_operation_error(monkeypatch):
    monkeypatch.setattr(commands.cropandpan, "pan", Mock(side_effect=ValueError("Invalid ratio")))
    async with Client(create_server()) as client:
        result = await client.call_tool("pan", {"path": "clip.mp4"})
    assert result.is_error
    assert "Invalid ratio" in str(result.content)


@pytest.mark.anyio
async def test_mcp_caption_loads_generated_html_without_text_inference(
    tmp_path, monkeypatch, catalogue_path
):
    """Load embedded itinerary records directly before caption generation."""
    from itinerary import Itinerary, ItineraryActivity, ItineraryDay, operations
    from itinerary.rendering import ItineraryHtmlRenderer
    from sampled_captioner import CaptionResult, SampledContactSheet
    from video_metadata.models.video import Video
    from video_metadata.storage.sqlite_store import SQLiteStore

    source, document = tmp_path / "clip.mp4", tmp_path / "trip.html"
    source.write_bytes(b"indexed")
    with SQLiteStore(str(catalogue_path)) as store:
        store.save(Video(path=str(source), name=source.name, content_hash="indexed"))
    itinerary = Itinerary(
        timezone="Asia/Kolkata",
        days=[
            ItineraryDay(
                date="2026-09-03", activities=[ItineraryActivity("morning", "Market walk")]
            )
        ],
    )
    document.write_text(ItineraryHtmlRenderer().render(itinerary), encoding="utf-8")
    backend = Mock(side_effect=AssertionError("HTML loading must not call a text model."))
    monkeypatch.setattr(operations, "OpenAICompatibleTextBackend", backend)
    captioner = Mock()
    captioner.return_value.caption_video.return_value = CaptionResult(
        str(source),
        "A market.",
        SampledContactSheet(str(source), None, (1,), 2, 176, 144, 0),
        "vision",
    )
    monkeypatch.setattr(commands, "SampledCaptioner", captioner)
    async with Client(create_server()) as client:
        result = await client.call_tool(
            "caption",
            {
                "path": str(source),
                "model": "vision",
                "itinerary": str(document),
            },
        )
    assert not result.is_error
    backend.assert_not_called()
    supplied = captioner.return_value.caption_video.call_args.kwargs["itinerary"]
    assert isinstance(supplied, Itinerary)
    assert supplied.days[0].activities[0].description == "Market walk"
    assert result.structured_content["caption"] == "A market."
    assert not list(tmp_path.rglob("*.json"))


@pytest.mark.anyio
@pytest.mark.parametrize(
    "command",
    [
        "downscale",
        "analyze",
        "slice",
        "pipeline",
        "merge",
        "index",
        "caption",
        "extractitinerary",
        "exportitinerary",
        "matchitinerary",
    ],
)
async def test_mcp_uses_shared_dispatch_for_other_commands(command, monkeypatch):
    operation = Mock(return_value={"result": command})
    monkeypatch.setattr(main, f"cmd_{command}", operation)
    arguments = {
        "merge": {"paths": ["first.mp4", "second.mp4"]},
        "index": {"root": "videos"},
        "caption": {"path": "clip.mp4", "model": "vision-model"},
        "extractitinerary": {"path": "trip.html"},
        "exportitinerary": {"path": "trip.json"},
        "matchitinerary": {"path": "clip.mp4", "itinerary": "trip.json"},
    }.get(command, {"path": "clip.mp4"})
    async with Client(create_server()) as client:
        result = await client.call_tool(command, arguments)
    assert not result.is_error
    assert result.structured_content == {"result": command}
    operation.assert_called_once()


@pytest.mark.anyio
@pytest.mark.parametrize(("probe", "geocode"), [(None, None), (None, False), (False, False)])
async def test_mcp_index_exports_scan_audit(tmp_path, monkeypatch, probe, geocode):
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"synthetic footage")
    report = tmp_path / "scan.json"
    reader = Mock(
        return_value={
            "format": {
                "tags": {
                    "creation_time": "2026-09-03T08:00:00+05:30",
                    "location": "+22.5+88.4/",
                }
            }
        }
    )
    monkeypatch.setattr("video_metadata.walkdir.run_ffprobe", reader)
    resolver = Mock()
    resolver.country.return_value = "India"
    monkeypatch.setattr("video_metadata.walkdir.default_geocoder", Mock(return_value=resolver))
    arguments = {"root": str(tmp_path), "report_path": str(report)}
    if probe is not None:
        arguments["probe"] = probe
    if geocode is not None:
        arguments["geocode"] = geocode
    async with Client(create_server()) as client:
        result = await client.call_tool("index", arguments)
    assert not result.is_error
    assert result.structured_content["scan"]["complete"]
    audit = json.loads(report.read_text(encoding="utf-8"))
    assert audit["probe"] is (probe is None)
    assert reader.call_count == (1 if probe is None else 0)
    assert result.structured_content["samples"][0]["country"] == (
        "India" if geocode is None else None
    )
    assert audit["files"] == [
        {
            "path": str(source),
            "status": "saved",
            "content_hash": result.structured_content["samples"][0]["content_hash"],
            "duplicate_in_scan": False,
        }
    ]


@pytest.mark.anyio
async def test_mcp_import_and_search_use_same_configured_catalogue(tmp_path, catalogue_path):
    from video_metadata.models.video import Video
    from video_metadata.storage.sqlite_store import SQLiteStore

    legacy = tmp_path / "legacy.sqlite3"
    with SQLiteStore(str(legacy)) as store:
        store.save(
            Video(
                path=r"E:\Arunachal\drone\clip.mp4",
                name="clip.mp4",
                content_hash="clip",
                country="India",
                state="Arunachal Pradesh",
                description="A mountain landscape.",
            )
        )
    async with Client(create_server()) as client:
        imported = await client.call_tool("importindex", {"paths": [str(legacy)]})
        found = await client.call_tool("search", {"query": "drone footage in Arunachal for nature"})
    assert not imported.is_error and not found.is_error
    assert (
        imported.structured_content["db"] == found.structured_content["db"] == str(catalogue_path)
    )
    assert found.structured_content["results"][0]["content_hash"] == "clip"


@pytest.mark.anyio
async def test_mcp_index_migrates_legacy_schema_and_preserves_captions_tags_and_time(
    tmp_path, catalogue_path
):
    from video_metadata.walkdir import build_video

    source = tmp_path / "clip.mp4"
    source.write_bytes(b"synthetic footage")
    video = build_video(str(source))
    with closing(sqlite3.connect(catalogue_path)) as connection, connection:
        connection.execute(
            "CREATE TABLE videos (content_hash PRIMARY KEY,path UNIQUE,name,description,tags,"
            "creation_time,created_time,video_codec,audio_codec,raw_metadata)"
        )
        connection.execute(
            "INSERT INTO videos VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                video.content_hash,
                str(source),
                "clip.mp4",
                "A courtyard.",
                '["Tawang Monastery"]',
                "2025-03-01T10:20:30+05:30",
                1700000000,
                "hevc",
                "aac",
                "must be ignored",
            ),
        )
    async with Client(create_server()) as client:
        indexed = await client.call_tool("index", {"root": str(tmp_path)})
        found = await client.call_tool("search", {"query": "Tawang Monastery"})
    assert not indexed.is_error and not found.is_error
    schema = indexed.structured_content["schema"]
    assert {"video_codec", "audio_codec", "raw_metadata", "created_time"} <= set(
        schema["removed_columns"]
    )
    record = found.structured_content["results"][0]
    assert record["tags"] == ["Tawang Monastery"]
    assert record["description"] == "A courtyard."
    assert record["creation_time"] == "2025-03-01T10:20:30+05:30"
    with closing(sqlite3.connect(catalogue_path)) as connection:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(videos)")}
    assert columns == set(schema["columns"]) == record.keys() - {"score", "exists", "matches"}
