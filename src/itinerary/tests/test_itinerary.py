"""Exercise document extraction, typed serialization and itinerary presentation.

Four Ladakh source records anchor the reading and rendering cases. Controlled
model responses, synthetic edge cases and fake conversion requests exercise
validation and format handling reproducibly.
"""

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from itinerary.documents import ItineraryDocumentReader
from itinerary.extraction import ItineraryExtractor, OpenAICompatibleTextBackend
from itinerary.models import (
    Itinerary,
    ItineraryActivity,
    ItineraryDay,
    ItineraryEnrichment,
)
from itinerary.rendering import ItineraryColumn, ItineraryHtmlRenderer


@pytest.fixture
def ladakh_records():
    """Load the four-day Ladakh document and expected typed records from packaged fixtures."""
    folder = Path(__file__).parent / "fixtures"
    expected = json.loads((folder / "ladakh_four_days.json").read_text(encoding="utf-8"))
    return folder / "ladakh_four_days.html", Itinerary.from_dict(expected)


def test_itinerary_round_trip_supports_native_dict_and_recursive_json(ladakh_records):
    """Assert date and day-field preservation through the JSON serialization round trip."""
    _, itinerary = ladakh_records
    itinerary.days[0].summary = "Arrive and explore Srinagar"
    restored = Itinerary.from_dict(json.loads(str(itinerary)))
    assert restored == itinerary
    assert restored.__dict__["start_date"] == date(2026, 9, 3)
    assert restored.to_dict()["days"][3]["accommodation_name"] == "Hotel Zanang"
    assert all(day.night == "" and day.location_base_coordinates is None for day in restored.days)


def test_ladakh_document_extraction_and_html_export(ladakh_records, tmp_path):
    """Compare source text and rendered HTML with four expected Ladakh itinerary records."""
    source, expected = ladakh_records
    backend = Mock()
    backend.generate_object.return_value = expected.to_dict()
    extracted = ItineraryExtractor(backend).extractItinerary(str(source))
    backend.generate_object.assert_called_once()
    document_text = backend.generate_object.call_args.args[1]
    schema = Itinerary.json_schema()
    schema["properties"]["enrichment"]["maxItems"] = 0
    schema["properties"]["days"]["minItems"] = 1
    assert backend.generate_object.call_args.kwargs["schema"] == schema
    assert extracted == expected
    assert len(extracted.days) == 4
    for day in expected.days:
        assert day.accommodation_name in document_text
        assert day.location_base_name in document_text
        assert f"Day {day.day_number}" in document_text
        for period in ("morning", "afternoon", "evening"):
            for line in getattr(day, period).splitlines():
                assert line in document_text
    output = tmp_path / "ladakh.html"
    output.write_text(ItineraryHtmlRenderer().render(extracted), encoding="utf-8")
    rendered_text = ItineraryDocumentReader().read(str(output))
    for day in expected.days:
        assert f"Day {day.day_number} - {day.date.isoformat()}" in rendered_text
        for period in ("morning", "afternoon", "evening"):
            assert getattr(day, period) in rendered_text
        assert day.accommodation_name in rendered_text
    assert "maps.app.goo.gl" not in rendered_text
    assert '<th scope="col">Night</th>' not in output.read_text(encoding="utf-8")
    assert extracted.timezone is None
    assert extracted.enrichment == []


@pytest.mark.parametrize("night", ["", "  ", "-", "\u2014", "N/A"])
def test_html_hides_only_empty_night_column(night):
    """Exercise Night-column visibility across blank placeholders and populated activities."""
    itinerary = Itinerary(
        days=[ItineraryDay(day_number=1, night=night), ItineraryDay(day_number=2)]
    )
    renderer = ItineraryHtmlRenderer()
    html = renderer.render(itinerary)
    assert '<th scope="col">Night</th>' not in html
    for period in ("Morning", "Afternoon", "Evening"):
        assert f'<th scope="col">{period}</th>' in html
    itinerary.days[1].night = "Stargazing"
    assert '<th scope="col">Night</th>' in renderer.render(itinerary)
    itinerary.days[1].night = ""
    assert '<th scope="col">Night</th>' not in renderer.render(itinerary)
    itinerary.days[1].activities = [ItineraryActivity("night", "Night photography")]
    assert '<th scope="col">Night</th>' in renderer.render(itinerary)


def test_html_identity_uses_natural_names_and_explicit_coordinates(ladakh_records):
    """Assert natural identity text and coordinate formatting for populated base locations."""
    _, itinerary = ladakh_records
    itinerary.days[0].location_base_coordinates = (34.08565, 74.80555)
    html = ItineraryHtmlRenderer().render(itinerary)
    assert "Sahara Grand Hills" in html and "Srinagar" in html
    assert "<strong>Location:</strong>" in html
    assert "34.085650, 74.805550" in html
    assert html.count("<strong>Location:</strong>") == 1
    assert "Not provided" not in html
    for label in (
        "Location base name",
        "Accommodation name",
        "Location base coordinates",
    ):
        assert label not in html


def test_accommodation_links_are_not_retained_from_extraction(ladakh_records):
    """Assert accommodation URL filtering during extraction, serialization and HTML rendering."""
    source, expected = ladakh_records
    values = expected.to_dict()
    values["days"][0]["extra_details"] = {
        "Accommodation link": "https://example.test/hotel",
        "hotel_url": "https://example.test/map",
        "Transfer": "Private car",
    }
    backend = Mock()
    backend.generate_object.return_value = values
    itinerary = ItineraryExtractor(backend).extractItinerary(str(source))
    assert itinerary.days[0].extra_details == {"Transfer": "Private car"}
    assert "https://example.test" not in str(itinerary)
    assert "https://example.test" not in ItineraryHtmlRenderer().render(itinerary)


@pytest.mark.parametrize(
    "values",
    [
        {"days": [{"day_number": 1}, {"day_number": 1}]},
        {"start_date": "2026-09-10", "end_date": "2026-09-01"},
        {"days": [{"location_base_coordinates": [91, 77]}]},
        {"days": [{"location_base_coordinates": [float("nan"), 77]}]},
        {"days": [{"morning": ["unexpected array"]}]},
        {"days": [{"extra_details": {"price": 23}}]},
        {"unrecognized": "must not silently disappear"},
    ],
)
def test_invalid_model_output_is_rejected(values):
    """Assert validation errors for malformed fields and inconsistent trip records."""
    with pytest.raises(ValueError):
        Itinerary.from_dict(values)


def test_extraction_preserves_missing_information_and_explicit_start_date():
    """Exercise absent-date preservation and calendar offsets from a supplied trip start."""
    backend = Mock()
    backend.generate_object.return_value = {
        "days": [{"day_number": 2, "morning": "Transfer", "summary": "Dinner time unknown"}]
    }
    reader = Mock()
    reader.read.return_value = "Day 2: transfer; dinner, time unknown."
    extractor = ItineraryExtractor(backend, reader)
    incomplete = extractor.extractItinerary("source.txt")
    assert incomplete.days[0].date is None
    assert incomplete.days[0].evening == ""
    assert incomplete.days[0].summary == "Dinner time unknown"
    dated = extractor.extractItinerary(
        "source.txt", start_date="2026-09-03", timezone="Asia/Kolkata"
    )
    assert dated.days[0].date == date(2026, 9, 4)
    assert dated.timezone == "Asia/Kolkata"
    assert incomplete.days[0].date is None


def test_legacy_notes_load_into_summary_without_being_retained():
    """Keep older JSON readable while exporting only the current itinerary schema."""
    itinerary = Itinerary.from_dict(
        {
            "notes": "Old trip annotation",
            "days": [
                {"notes": "Explore Leh"},
                {"day_number": 2, "notes": "Old wording", "summary": "Current plan"},
            ],
        }
    )
    result = itinerary.to_dict()
    assert [day["summary"] for day in result["days"]] == ["Explore Leh", "Current plan"]
    assert "notes" not in result
    assert all("notes" not in day for day in result["days"])


def test_extraction_rejects_conflicting_dates_and_unsourced_enrichment():
    """Assert extraction errors for conflicting supplied dates and enrichment-bearing responses."""
    backend = Mock()
    backend.generate_object.return_value = {"days": [{"date": "2026-09-05", "day_number": 1}]}
    reader = Mock()
    reader.read.return_value = "Day 1"
    extractor = ItineraryExtractor(backend, reader)
    with pytest.raises(ValueError, match="conflicts"):
        extractor.extractItinerary("source.txt", start_date="2026-09-03")
    backend.generate_object.return_value = {
        "days": [{"day_number": 1}],
        "enrichment": [
            {
                "day_number": 1,
                "description": "Visit a lake",
                "source_urls": ["https://example.test/lake"],
            }
        ],
    }
    with pytest.raises(ValueError, match="must not produce enrichment"):
        extractor.extractItinerary("source.txt")


def test_html_reader_preserves_table_text_and_links_without_script_content(tmp_path):
    """Assert visible table text, decoded entities and link targets from controlled HTML."""
    source = tmp_path / "source.html"
    source.write_text(
        "<style>hidden styles</style><table><tr><th>Morning</th></tr>"
        '<tr><td>Day 1<br>Arrive &amp; rest <a href="https://example.test/hotel">'
        "Hotel</a></td></tr></table><script>hidden script</script>",
        encoding="utf-8",
    )
    text = ItineraryDocumentReader().read(str(source))
    assert "Morning:\nDay 1\nArrive & rest" in text
    assert "https://example.test/hotel" in text
    assert "hidden" not in text


def test_html_reader_keeps_schedule_column_labels_with_each_day(tmp_path):
    source = tmp_path / "trip.html"
    source.write_text(
        "<table><tr><th>Day</th><th>Morning</th><th>Afternoon</th><th>Evening</th></tr>"
        "<tr><td>Day 1</td><td>Airport arrival</td><td>Hotel check-in</td>"
        "<td>Market walk</td></tr>"
        "<tr><td>Day 2</td><td>Drive to Kargil</td><td>War memorial</td>"
        "<td>Hotel dinner</td></tr></table>",
        encoding="utf-8",
    )
    text = ItineraryDocumentReader().read(str(source))
    assert "Morning:\nAirport arrival\nAfternoon:\nHotel check-in\nEvening:\nMarket walk" in text
    assert "Morning:\nDrive to Kargil\nAfternoon:\nWar memorial\nEvening:\nHotel dinner" in text


def test_html_reader_does_not_assign_a_merged_plan_to_one_column(tmp_path):
    """Keep merged-cell content without mislabelling it as the first covered period."""
    source = tmp_path / "merged.html"
    source.write_text(
        "<table><tr><th>Morning</th><th>Evening</th></tr>"
        '<tr><td colspan="2">Full-day excursion to Leh</td></tr></table>',
        encoding="utf-8",
    )
    text = ItineraryDocumentReader().read(str(source))
    assert "Morning\nEvening" in text
    assert "Full-day excursion to Leh" in text
    assert "Morning:\nFull-day" not in text


def test_extraction_rejects_empty_model_output():
    """Reject an empty itinerary even when a backend does not enforce the schema."""
    reader = Mock()
    reader.read.return_value = "Arrive in Leh and visit Thiksey Monastery."
    backend = Mock()
    backend.generate_object.return_value = Itinerary().to_dict()
    with pytest.raises(ValueError, match="No itinerary days"):
        ItineraryExtractor(backend, reader).extractItinerary("source.html")


@pytest.mark.parametrize("suffix", [".html", ".pdf", ".docx"])
def test_extraction_accepts_documents_without_numbered_days_or_schedule_columns(
    tmp_path, monkeypatch, suffix
):
    """Pass varied document layouts to the LLM and retain its typed day/field mapping."""
    title = "Ladakh break"
    first = "2026-09-07: Leh; Hotel Zanang, twin room; visit Thiksey Monastery, time unspecified."
    second = "2026-09-08: Kargil; evening market walk; stay at Summit Hotel."
    source = tmp_path / f"source{suffix}"
    if suffix == ".html":
        source.write_text(
            f"<article><h3>{title}</h3><section>{first}</section>"
            "<table><tr><th>Stay</th><th>Visit</th><th>When</th><th>Base</th></tr>"
            "<tr><td>Summit Hotel</td><td>Evening market walk</td>"
            "<td>2026-09-08</td><td>Kargil</td></tr></table></article>",
            encoding="utf-8",
        )
    elif suffix == ".pdf":
        pypdf = pytest.importorskip("pypdf")
        source.write_bytes(b"synthetic pdf")
        pages = [
            SimpleNamespace(extract_text=Mock(return_value=paragraph))
            for paragraph in (title, first, second)
        ]
        monkeypatch.setattr(pypdf, "PdfReader", Mock(return_value=SimpleNamespace(pages=pages)))
    else:
        Document = pytest.importorskip("docx").Document
        document = Document()
        document.add_heading(title, level=3)
        document.add_paragraph(first)
        document.add_paragraph(second)
        document.save(source)
    expected = Itinerary(
        start_date=date(2026, 9, 7),
        end_date=date(2026, 9, 8),
        trip_name=title,
        days=[
            ItineraryDay(
                date=date(2026, 9, 7),
                location_base_name="Leh",
                accommodation_name="Hotel Zanang",
                room_details="twin room",
                summary="Visit Thiksey Monastery, time unspecified.",
            ),
            ItineraryDay(
                day_number=2,
                date=date(2026, 9, 8),
                location_base_name="Kargil",
                accommodation_name="Summit Hotel",
                evening="Market walk",
            ),
        ],
    )
    backend = Mock()
    backend.generate_object.return_value = expected.to_dict()
    result = ItineraryExtractor(backend).extractItinerary(str(source))
    assert result == expected
    assert result.days[0].morning == ""
    backend.generate_object.assert_called_once()
    document_text = backend.generate_object.call_args.args[1]
    assert f"{title}\n2026-09-07" in document_text
    for value in ("Thiksey Monastery", "Summit Hotel", "2026-09-08", "Kargil"):
        assert value in document_text


def test_docx_reader_preserves_paragraph_table_and_nested_table_order(tmp_path):
    """Assert reading order across Word paragraphs, table rows and nested cells."""
    Document = pytest.importorskip("docx").Document

    source = tmp_path / "source.docx"
    document = Document()
    document.add_paragraph("Trip begins")
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Day 1"
    table.cell(0, 1).text = "Morning walk"
    table.cell(0, 1).add_table(rows=1, cols=1).cell(0, 0).text = "Room: twin"
    document.add_paragraph("Trip ends")
    document.save(source)
    text = ItineraryDocumentReader().read(str(source))
    assert text.index("Trip begins") < text.index("Day 1") < text.index("Trip ends")
    assert "Morning walk" in text and "Room: twin" in text


def test_pdf_reader_joins_text_pages_and_rejects_image_only_documents(tmp_path, monkeypatch):
    """Exercise ordered page-text assembly and empty-document validation with fake PDF pages."""
    pypdf = pytest.importorskip("pypdf")

    source = tmp_path / "source.pdf"
    source.write_bytes(b"synthetic pdf")
    pages = [SimpleNamespace(extract_text=Mock(return_value=value)) for value in ("Day 1", "Day 2")]
    monkeypatch.setattr(pypdf, "PdfReader", Mock(return_value=SimpleNamespace(pages=pages)))
    assert ItineraryDocumentReader().read(str(source)) == "Day 1\nDay 2"
    for page in pages:
        page.extract_text.return_value = ""
    with pytest.raises(ValueError, match="no extractable text"):
        ItineraryDocumentReader().read(str(source))


def test_legacy_word_conversion_is_bounded_and_preserves_source(tmp_path, monkeypatch):
    """Assert temporary conversion, timeout settings and source preservation using a fake converter."""
    Document = pytest.importorskip("docx").Document

    source = tmp_path / "source.doc"
    source.write_bytes(b"old document")
    monkeypatch.setattr("itinerary.documents.shutil.which", lambda name: "soffice.exe")

    def convert(arguments, **kwargs):
        """Write a DOCX result at the requested destination to simulate successful conversion."""
        assert kwargs["timeout"] == 60 and kwargs["check"]
        output = arguments[arguments.index("--outdir") + 1]
        document = Document()
        document.add_paragraph("Day 1: arrive")
        document.save(f"{output}\\source.docx")

    monkeypatch.setattr("itinerary.documents.subprocess.run", convert)
    assert ItineraryDocumentReader().read(str(source)) == "Day 1: arrive"
    assert source.read_bytes() == b"old document"


def test_html_export_escapes_content_excludes_suggestions_and_renders_new_fields():
    """Assert text escaping, factual field selection and rendering of an additive model field."""

    @dataclass
    class ExtendedDay(ItineraryDay):
        """Supply transport metadata to exercise automatic rendering of additional fields."""

        transport: str = "Private car"

    itinerary = Itinerary(
        trip_name="<script>Trip</script>",
        days=[
            ExtendedDay(
                morning="Walk <lake>\nOptional market",
                summary="Lake & market exploration",
                night="Stars",
                accommodation_name="Hotel & Spa",
                room_details="Twin",
            )
        ],
        enrichment=[
            ItineraryEnrichment(
                1, "SUGGESTED_ONLY", ["https://example.test"], time_of_day="evening"
            )
        ],
    )
    html = ItineraryHtmlRenderer().render(itinerary)
    assert "<script>" not in html
    assert "&lt;script&gt;Trip&lt;/script&gt;" in html
    assert "Walk &lt;lake&gt;" in html
    assert "Lake &amp; market exploration" in html
    assert "Hotel &amp; Spa" in html and "Twin" in html
    assert "Night" in html and "Stars" in html and "Private car" in html
    assert "SUGGESTED_ONLY" not in html
    custom = ItineraryHtmlRenderer([ItineraryColumn("morning", "Start of day")]).render(itinerary)
    assert "Start of day" in custom
    assert "Stars" in custom  # Non-column facts remain in the details panel.


def test_text_endpoint_sends_selected_model_and_rejects_truncation(monkeypatch):
    """Assert endpoint payload construction and completion checks through a fake HTTP response."""
    response = Mock()
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    response.read.return_value = json.dumps(
        {"choices": [{"finish_reason": "stop", "message": {"content": '{"days": []}'}}]}
    )
    request = Mock(return_value=response)
    monkeypatch.setattr("itinerary.extraction.urlopen", request)
    backend = OpenAICompatibleTextBackend("text-model", api_key="test-key")
    schema = Itinerary.json_schema()
    assert backend.generate_object("instructions", "document", schema=schema) == {"days": []}
    payload = json.loads(request.call_args.args[0].data)
    assert payload["model"] == "text-model"
    assert payload["response_format"]["type"] == "json_schema"
    assert payload["response_format"]["json_schema"]["schema"] == schema
    assert payload["messages"][1]["content"] == "document"
    response.read.return_value = json.dumps(
        {"choices": [{"finish_reason": "length", "message": {"content": '{"days": []}'}}]}
    )
    with pytest.raises(ValueError, match="incomplete.*finish_reason=length"):
        backend.generate_object("instructions", "document")
