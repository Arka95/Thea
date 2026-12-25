"""Verify itinerary CLI artifacts and optional caption integration without inference."""

import json
from unittest.mock import Mock

import pytest

import main
from cli import commands
from itinerary import Itinerary, ItineraryActivity, ItineraryDay, operations
from itinerary.rendering import ItineraryHtmlRenderer
from sampled_captioner import CaptionResult, SampledContactSheet
from video_metadata.models.video import Video
from video_metadata.storage.sqlite_store import SQLiteStore


def test_export_then_extract_returns_embedded_data_without_inference(tmp_path, monkeypatch):
    """Render structured JSON, then load the embedded class without creating new files."""
    itinerary = Itinerary(days=[ItineraryDay(activities=[ItineraryActivity("morning", "Arrive")])])
    backend = Mock(side_effect=AssertionError("HTML extraction must not call a model."))
    monkeypatch.setattr(operations, "_backend", backend)
    source = tmp_path / "itinerary.json"
    source.write_text(str(itinerary), encoding="utf-8")
    html = tmp_path / "itinerary.html"
    main.run_command("exportitinerary", path=str(source), output_path=str(html))
    assert "Arrive" in html.read_text(encoding="utf-8")
    assert not source.exists()
    assert main.run_command("extractitinerary", path=str(html)) == {
        "itinerary": itinerary.to_dict()
    }
    assert operations.load_itinerary(str(html)) == itinerary
    with pytest.raises(FileExistsError):
        main.run_command("exportitinerary", path=str(html), output_path=str(html))
    assert not list(tmp_path.rglob("*.json"))
    backend.assert_not_called()


def test_export_logs_cleanup_failure_without_failing(tmp_path, monkeypatch, caplog):
    """Return successful HTML even when the intermediate JSON cannot be deleted."""
    source, output = tmp_path / "trip.json", tmp_path / "trip.html"
    source.write_text(
        str(Itinerary(days=[ItineraryDay(activities=[ItineraryActivity("morning", "Arrive")])])),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        operations.Path, "unlink", Mock(side_effect=PermissionError("private filesystem detail"))
    )
    result = main.run_command("exportitinerary", path=str(source), output_path=str(output))
    assert result == {"output": str(output)}
    assert output.is_file() and source.is_file()
    assert "Itinerary JSON cleanup failed (PermissionError)" in caplog.text
    assert "private filesystem detail" not in caplog.text


def test_failed_html_export_retains_input_json(tmp_path, monkeypatch):
    """Keep the original itinerary available when HTML persistence fails."""
    source, output = tmp_path / "trip.json", tmp_path / "trip.html"
    source.write_text(
        str(Itinerary(days=[ItineraryDay(activities=[ItineraryActivity("morning", "Arrive")])])),
        encoding="utf-8",
    )
    monkeypatch.setattr(operations, "_save", Mock(side_effect=OSError("disk full")))
    with pytest.raises(OSError, match="disk full"):
        main.run_command("exportitinerary", path=str(source), output_path=str(output))
    assert source.is_file()


def test_enrichment_uses_browser_mcp_configuration_without_search_credentials(
    tmp_path, monkeypatch
):
    """Wire browser evidence into enrichment and persist the validated trip."""
    source, output = tmp_path / "trip.json", tmp_path / "enriched.json"
    itinerary = Itinerary(days=[ItineraryDay(location_base_name="Leh")])
    source.write_text(str(itinerary), encoding="utf-8")
    search = Mock()
    search.return_value.search.return_value = []
    monkeypatch.setattr(operations, "PlaywrightMcpWebSearch", search)
    monkeypatch.setattr(operations, "_backend", lambda args: Mock())
    response = main.run_command(
        "enrichitinerary",
        path=str(source),
        model="text",
        output_path=str(output),
        browser_mcp_config="browser.local.json",
    )
    search.assert_called_once_with("browser.local.json", timeout_sec=30)
    search.return_value.search.assert_called_once()
    assert response["itinerary"] == itinerary.to_dict()
    assert operations.load_itinerary(str(output)) == itinerary
    assert source.is_file()


def test_caption_forwards_typed_itinerary_and_configured_radius(
    tmp_path, monkeypatch, catalogue_path
):
    """Keep caption context optional and pass the same typed object to the core API."""
    source = tmp_path / "source.mp4"
    source.write_bytes(b"synthetic footage")
    with SQLiteStore(str(catalogue_path)) as store:
        store.save(Video(path=str(source), name=source.name, content_hash="indexed"))
    path = tmp_path / "itinerary.html"
    itinerary = Itinerary(days=[ItineraryDay(activities=[ItineraryActivity("morning", "Market")])])
    path.write_text(ItineraryHtmlRenderer().render(itinerary), encoding="utf-8")
    captioner = Mock()
    captioner.return_value.caption_video.return_value = CaptionResult(
        str(source),
        "A market.",
        SampledContactSheet(str(source), None, (1,), 2, 176, 144, 0),
        "vision",
    )
    monkeypatch.setattr(commands, "SampledCaptioner", captioner)
    build = Mock(side_effect=AssertionError("Indexed itinerary media must be reused."))
    monkeypatch.setattr("video_metadata.walkdir.build_video", build)
    monkeypatch.setattr("video_metadata.catalogue.enrich_locale", build)
    monkeypatch.setattr(operations, "OpenAICompatibleTextBackend", build)
    monkeypatch.setattr(commands, "get_location_accuracy_offset", lambda: 3.0)
    main.run_command("caption", path=str(source), model="vision", itinerary=str(path))
    kwargs = captioner.return_value.caption_video.call_args.kwargs
    assert kwargs["itinerary"] == itinerary
    assert kwargs["location_accuracy_offset"] == 3.0
    assert kwargs["capture_timezone"] is None
    build.assert_not_called()


@pytest.mark.parametrize("suffix", [".json", ".html"])
def test_match_command_uses_indexed_capture_and_reports_missing_fields(
    tmp_path, catalogue_path, suffix
):
    """Read an existing catalogue record even when its source file is unavailable."""
    path = tmp_path / f"itinerary{suffix}"
    itinerary = Itinerary(timezone="Asia/Kolkata")
    path.write_text(
        ItineraryHtmlRenderer().render(itinerary) if suffix == ".html" else str(itinerary),
        encoding="utf-8",
    )
    video = tmp_path / "video.mp4"
    with SQLiteStore(str(catalogue_path)) as store:
        store.save(Video(path=str(video), name=video.name, content_hash="indexed"))
    result = main.run_command("matchitinerary", path=str(video), itinerary=str(path))
    assert result["status"] == "missing_metadata"
    assert json.dumps(result)


@pytest.mark.parametrize("directory", [False, True])
@pytest.mark.parametrize("with_itinerary", [False, True])
def test_caption_requires_index_before_processing(
    tmp_path, monkeypatch, catalogue_path, directory, with_itinerary
):
    """Reject unindexed files and directories before discovering media or running a model."""
    source = tmp_path / ("footage" if directory else "source.mp4")
    if directory:
        source.mkdir()
    else:
        source.write_bytes(b"unindexed footage")
    processing = Mock(side_effect=AssertionError("Indexing must be explicit."))
    monkeypatch.setattr(commands, "SampledCaptioner", processing)
    monkeypatch.setattr("video_metadata.walkdir.build_video", processing)
    monkeypatch.setattr(operations, "load_caption_itinerary", processing)
    with pytest.raises(LookupError, match="not indexed.*Run thea index"):
        main.run_command(
            "caption",
            path=str(source),
            model="vision",
            itinerary="trip.html" if with_itinerary else None,
        )
    processing.assert_not_called()
    assert not catalogue_path.exists()


@pytest.mark.parametrize("with_itinerary", [False, True])
def test_caption_directory_selects_only_indexed_videos(
    tmp_path, monkeypatch, catalogue_path, with_itinerary
):
    """Select recursive catalogue records without discovering unindexed files on disk."""
    source = tmp_path / "footage"
    source.mkdir()
    indexed, unindexed = source / "indexed.mp4", source / "unindexed.mp4"
    indexed.write_bytes(b"indexed")
    unindexed.write_bytes(b"unindexed")
    with SQLiteStore(str(catalogue_path)) as store:
        store.save(Video(path=str(indexed), name=indexed.name, content_hash="indexed"))
    itinerary = tmp_path / "trip.html"
    itinerary.write_text(ItineraryHtmlRenderer().render(Itinerary()), encoding="utf-8")
    scanner = Mock(side_effect=AssertionError("Directory selection must use SQLite."))
    monkeypatch.setattr("video_metadata.walkdir.find_video_paths", scanner)
    caption = Mock(return_value={"caption": "An indexed scene."})
    monkeypatch.setattr(commands, "_caption_file", caption)
    response = main.run_command(
        "caption",
        path=str(source),
        model="vision",
        itinerary=str(itinerary) if with_itinerary else None,
    )
    assert response["selected"] == response["saved"] == 1
    assert caption.call_args.args[0].path == str(indexed)
    scanner.assert_not_called()


def test_caption_loads_generated_html_once_in_memory_for_directory(
    tmp_path, monkeypatch, catalogue_path
):
    """Share the exact exported itinerary across clips without invoking text inference."""
    root = tmp_path / "footage"
    root.mkdir()
    with SQLiteStore(str(catalogue_path)) as store:
        for number in (1, 2):
            source = root / f"{number}.mp4"
            source.write_bytes(b"indexed")
            store.save(Video(path=str(source), name=source.name, content_hash=str(number)))
    document = tmp_path / "trip.html"
    itinerary = Itinerary(
        days=[ItineraryDay(activities=[ItineraryActivity("morning", "Leh market")])]
    )
    document.write_text(ItineraryHtmlRenderer().render(itinerary), encoding="utf-8")
    factory = Mock(side_effect=AssertionError("Generated HTML must not invoke a text model."))
    monkeypatch.setattr(operations, "OpenAICompatibleTextBackend", factory)
    monkeypatch.setenv("THEA_CAPTION_API_KEY", "test-key")
    caption = Mock(return_value={"caption": "A market."})
    monkeypatch.setattr(commands, "_caption_file", caption)
    response = main.run_command(
        "caption",
        path=str(root),
        model="qwen/qwen3.5-0.8b",
        itinerary=str(document),
        itinerary_start_date="2026-09-03",
        itinerary_timezone="Asia/Kolkata",
    )
    assert response["saved"] == 2
    factory.assert_not_called()
    first, second = [call.args[0]._itinerary for call in caption.call_args_list]
    assert all(call.args[0].model == "qwen/qwen3.5-0.8b" for call in caption.call_args_list)
    assert first is second and isinstance(first, Itinerary)
    assert first.timezone == "Asia/Kolkata"
    assert first.days[0].date.isoformat() == "2026-09-03"
    assert not list(tmp_path.rglob("*.json"))
    assert document.is_file()


@pytest.mark.parametrize(
    "overrides",
    [
        {"itinerary_start_date": "2026-09-04"},
        {"itinerary_timezone": "UTC"},
    ],
)
def test_generated_html_rejects_conflicting_caption_metadata(tmp_path, overrides):
    """Keep caller defaults from silently replacing dates or timezone in generated HTML."""
    document = tmp_path / "trip.html"
    itinerary = Itinerary(
        start_date="2026-09-03",
        timezone="Asia/Kolkata",
        days=[ItineraryDay(date="2026-09-03")],
    )
    document.write_text(ItineraryHtmlRenderer().render(itinerary), encoding="utf-8")
    args = main.build_parser().parse_args(
        ["caption", "video.mp4", "--model", "vision", "--itinerary", str(document)]
    )
    for key, value in overrides.items():
        setattr(args, key, value)
    with pytest.raises(ValueError, match="conflicts"):
        operations.load_caption_itinerary(args)


@pytest.mark.parametrize("suffix", [".html", ".pdf", ".doc", ".docx", ".json"])
def test_caption_invalid_itinerary_stops_before_vision_inference(
    tmp_path, monkeypatch, catalogue_path, suffix
):
    """Keep extraction errors actionable and preserve stored descriptions on failure."""
    source = tmp_path / "source.mp4"
    source.write_bytes(b"indexed")
    video = Video(
        path=str(source), name=source.name, content_hash="indexed", description="Keep this."
    )
    with SQLiteStore(str(catalogue_path)) as store:
        store.save(video)
    document = tmp_path / f"trip{suffix}"
    document.write_text("<p>Day 1: market</p>", encoding="utf-8")
    backend = Mock(side_effect=AssertionError("Invalid HTML must not trigger inference."))
    monkeypatch.setattr(operations, "OpenAICompatibleTextBackend", backend)
    captioner = Mock()
    monkeypatch.setattr(commands, "SampledCaptioner", captioner)
    with pytest.raises(ValueError, match="Thea"):
        main.run_command("caption", path=str(source), model="vision", itinerary=str(document))
    captioner.assert_not_called()
    backend.assert_not_called()
    with SQLiteStore(str(catalogue_path)) as store:
        assert store.get("videos", "indexed")["description"] == "Keep this."
    assert not [path for path in tmp_path.rglob("*.json") if path != document]
