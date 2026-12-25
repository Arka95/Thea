"""Exercise generated-HTML loading, typed serialization and itinerary presentation.

Four Ladakh source records anchor the reading and rendering cases. Controlled
payloads, synthetic edge cases and fake network requests exercise
validation and format handling reproducibly.
"""

import json
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from unittest.mock import Mock

import pytest

from itinerary.extraction import extractItinerary
from itinerary.models import (
    Itinerary,
    ItineraryActivity,
    ItineraryDay,
)
from itinerary.operations import load_itinerary
from itinerary.places import (
    adjacent_coordinates,
    description_coordinates,
    google_maps_coordinates,
    resolve_itinerary_places,
)
from itinerary.rendering import (
    ItineraryColumn,
    ItineraryHtmlReader,
    ItineraryHtmlRenderer,
)
from itinerary.text_backend import OpenAICompatibleTextBackend


@pytest.fixture
def ladakh_records(monkeypatch):
    """Load the four-day Ladakh document and expected typed records from packaged fixtures."""
    folder = Path(__file__).parent / "fixtures"
    expected = json.loads((folder / "ladakh_four_days.json").read_text(encoding="utf-8"))
    response = Mock()
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    response.geturl.return_value = (
        "https://www.google.com/maps/place/Kargil/data=!3d34.5538522!4d76.1348944"
    )
    opener = Mock()

    def open_maps(request, **kwargs):
        assert request.full_url == "https://maps.app.goo.gl/2gYaibUHSjQ9W5889"
        return response

    opener.open.side_effect = open_maps
    monkeypatch.setattr("itinerary.places.build_opener", Mock(return_value=opener))
    return folder / "ladakh_four_days.html", Itinerary.from_dict(expected)


@pytest.mark.parametrize("suffix", [".html", ".HTM"])
def test_extract_loads_embedded_class_data_without_inference(
    ladakh_records, tmp_path, monkeypatch, suffix
):
    """Reconstruct the complete class from generated HTML without network requests."""
    _, expected = ladakh_records
    network = Mock(side_effect=AssertionError("HTML loading must stay offline."))
    monkeypatch.setattr("itinerary.text_backend.urlopen", network)
    monkeypatch.setattr("itinerary.places.build_opener", network)
    source = tmp_path / f"trip{suffix}"
    source.write_text(ItineraryHtmlRenderer().render(expected), encoding="utf-8-sig")
    assert extractItinerary(str(source)) == expected
    network.assert_not_called()


@pytest.mark.parametrize("suffix", [".pdf", ".doc", ".docx", ".txt", ".md", ".json"])
def test_extract_rejects_non_html_inputs(tmp_path, suffix):
    """Reject document formats and raw JSON even if their content resembles generated HTML."""
    source = tmp_path / f"trip{suffix}"
    source.write_text(ItineraryHtmlRenderer().render(Itinerary()), encoding="utf-8")
    with pytest.raises(ValueError, match="Thea-generated itinerary HTML"):
        extractItinerary(str(source))


def test_extract_rejects_plain_html_without_embedded_data(tmp_path):
    """Require the versioned payload rather than interpreting readable HTML."""
    source = tmp_path / "trip.html"
    source.write_text("<p>Day 1: visit Leh.</p>", encoding="utf-8")
    with pytest.raises(ValueError, match="Thea itinerary payload"):
        extractItinerary(str(source))


@pytest.mark.parametrize("night", ["", "  ", "-", "\u2014", "N/A"])
def test_html_hides_only_empty_night_column(night):
    """Exercise Night-column visibility across blank placeholders and populated activities."""
    itinerary = Itinerary(
        days=[
            ItineraryDay(
                activities=[ItineraryActivity("morning", "Walk"), ItineraryActivity("night", night)]
            )
        ]
    )
    renderer = ItineraryHtmlRenderer()
    html = renderer.render(itinerary)
    assert '<th scope="col">Night</th>' not in html
    for period in ("Morning", "Afternoon", "Evening"):
        assert f'<th scope="col">{period}</th>' in html
    itinerary.days[0].activities[1].description = "Stargazing"
    assert '<th scope="col">Night</th>' in renderer.render(itinerary)
    itinerary.days[0].activities[1].description = ""
    assert '<th scope="col">Night</th>' not in renderer.render(itinerary)
    itinerary.days[0].activities[1].description = "Night photography"
    assert '<th scope="col">Night</th>' in renderer.render(itinerary)


@pytest.mark.parametrize("mixed", [False, True])
def test_html_uses_description_for_untimed_days_without_inventing_periods(mixed):
    """Choose one layout, retaining undisplayed summaries in the class payload."""
    itinerary = Itinerary(
        days=[ItineraryDay(activities=[ItineraryActivity(None, "Visit Thiksey Monastery")])]
    )
    if mixed:
        itinerary.days.append(
            ItineraryDay(
                day_number=2,
                activities=[
                    ItineraryActivity("morning", "Market walk"),
                    ItineraryActivity("evening", "Dinner"),
                ],
            )
        )
    html = ItineraryHtmlRenderer().render(itinerary)
    assert ('<th scope="col">Description</th>' in html) is not mixed
    assert "Visit Thiksey Monastery" in html
    assert ('colspan="3"' in html) is mixed
    assert ('<th scope="col">Morning</th>' in html) is mixed
    assert ('<th scope="col">Afternoon</th>' in html) is mixed
    assert ('<th scope="col">Evening</th>' in html) is mixed
    restored = ItineraryHtmlReader.read(html)
    assert restored == itinerary
    assert restored.days[0].activities[0].time_of_day is None
    details = ItineraryHtmlRenderer([ItineraryColumn("description", "Details")]).render(itinerary)
    assert '<th scope="col">Details</th>' in details
    assert ItineraryHtmlReader.read(details) == itinerary
    with pytest.raises(ValueError, match="not both"):
        ItineraryHtmlRenderer(
            [ItineraryColumn("description", "Details"), ItineraryColumn("morning", "Morning")]
        )


def test_html_identity_uses_natural_names_and_explicit_coordinates(ladakh_records):
    """Assert natural identity text and coordinate formatting for populated base locations."""
    _, itinerary = ladakh_records
    itinerary.days[0].location_base_coordinates = (34.08565, 74.80555)
    html = ItineraryHtmlRenderer().render(itinerary)
    assert "Sahara Grand Hills" in html and "Srinagar" in html
    assert "<strong>Location:</strong>" not in html
    assert "Srinagar [34.085650, 74.805550]" in html
    assert "Srinagar airport [34.0, 74.8]" in html
    identity_cells = re.findall(r'<th scope="row">(.*?)</th>', html, flags=re.DOTALL)
    assert len(identity_cells) == 4
    assert all(" activity:" not in cell and "location_url" not in cell for cell in identity_cells)
    assert all("<strong>Summary:</strong>" not in cell for cell in identity_cells)
    assert '<th scope="col">Description</th>' not in html
    assert itinerary.days[3].activities[0].description in html
    custom = ItineraryHtmlRenderer([ItineraryColumn("morning", "Morning")]).render(itinerary)
    custom_identity = re.findall(r'<th scope="row">(.*?)</th>', custom, flags=re.DOTALL)
    assert all(
        not any(
            f"<strong>{label}:</strong>" in cell
            for label in ("Summary", "Morning", "Afternoon", "Evening", "Night")
        )
        for cell in custom_identity
    )
    assert ItineraryHtmlReader.read(html) == itinerary
    assert "Not provided" not in html
    for label in (
        "Location base name",
        "Accommodation name",
        "Location base coordinates",
    ):
        assert label not in html


@pytest.mark.parametrize("period", [None, "morning", "afternoon", "evening", "night", " MoRnInG "])
def test_one_section_always_renders_as_description(period):
    """Choose the description layout from activity count, even for one explicitly timed section."""
    itinerary = Itinerary(days=[ItineraryDay(activities=[ItineraryActivity(period, "Local walk")])])
    html = ItineraryHtmlRenderer().render(itinerary)
    assert re.findall(r'<th scope="col">(.*?)</th>', html) == ["Day / Hotel / City", "Description"]
    assert ItineraryHtmlReader.read(html) == itinerary


def test_accommodation_links_are_not_retained_in_model_or_html(ladakh_records):
    """Assert accommodation URL filtering during construction, serialization and rendering."""
    _, expected = ladakh_records
    values = expected.to_dict()
    values["extra_details"] = {
        "Accommodation link": "https://example.test/hotel",
        "hotel_url": "https://example.test/map",
        "Transfer": "Private car",
    }
    itinerary = Itinerary.from_dict(values)
    assert itinerary.extra_details == {"Transfer": "Private car"}
    for url in ("https://example.test/hotel", "https://example.test/map"):
        assert url not in str(itinerary)
        assert url not in ItineraryHtmlRenderer().render(itinerary)
    assert "http" not in str(itinerary)


def test_legacy_day_extra_details_are_discarded_from_the_public_model():
    """Load older artifacts without retaining the retired field in days, JSON or schema."""
    itinerary = Itinerary.from_dict(
        {
            "days": [
                {
                    "activities": [{"time_of_day": None, "description": "Market walk"}],
                    "extra_details": {"Unrequested": "Legacy day metadata"},
                }
            ]
        }
    )
    day = itinerary.days[0]
    assert day.activities == [ItineraryActivity(None, "Market walk")]
    assert "extra_details" not in day.__dict__
    assert "extra_details" not in day.to_dict()
    assert "extra_details" not in ItineraryDay.json_schema()["properties"]
    assert "Legacy day metadata" not in ItineraryHtmlRenderer().render(itinerary)


@pytest.mark.parametrize(
    "values",
    [
        {"days": [{"day_number": 1}, {"day_number": 1}]},
        {"start_date": "2026-09-10", "end_date": "2026-09-01"},
        {"days": [{"location_base_coordinates": [91, 77]}]},
        {"days": [{"location_base_coordinates": [float("nan"), 77]}]},
        {"days": [{"morning": ["unexpected array"]}]},
        {"extra_details": {"price": 23}},
        {
            "days": [
                {
                    "activities": [
                        {"time_of_day": None, "description": "Walk"},
                        {"time_of_day": "evening", "description": "Dinner"},
                    ]
                }
            ]
        },
        {
            "days": [
                {
                    "activities": [
                        {"time_of_day": "morning", "description": "Walk"},
                        {"time_of_day": "morning", "description": "Transfer"},
                    ]
                }
            ]
        },
        {"unrecognized": "must not silently disappear"},
    ],
)
def test_invalid_model_output_is_rejected(values):
    """Assert validation errors for malformed fields and inconsistent trip records."""
    with pytest.raises(ValueError):
        Itinerary.from_dict(values)


def test_legacy_notes_load_into_description_without_being_retained():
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
    assert [day["activities"][0]["description"] for day in result["days"]] == [
        "Explore Leh",
        "Current plan",
    ]
    assert "notes" not in result
    assert all("notes" not in day for day in result["days"])


@pytest.mark.parametrize("html_input", [False, True])
def test_legacy_room_details_are_discarded_without_losing_activities(html_input):
    """Load existing artifacts without retaining the removed field or changing activity timing."""
    data = {
        "days": [
            {
                "room_details": "Twin",
                "accommodation_name": "Hotel",
                "activities": [
                    {"time_of_day": "night", "description": "Stargazing"},
                    {"time_of_day": "morning", "description": "Local walk"},
                ],
            }
        ]
    }
    if html_input:
        itinerary = ItineraryHtmlReader.read(
            '<script id="thea-itinerary" type="application/json">'
            + json.dumps({"version": 1, "itinerary": data})
            + "</script>"
        )
    else:
        itinerary = Itinerary.from_dict(data)
    assert itinerary.days[0].accommodation_name == "Hotel"
    assert [item.time_of_day for item in itinerary.days[0].activities] == ["night", "morning"]
    assert "room_details" not in itinerary.days[0].__dict__
    assert "Twin" not in str(itinerary)
    assert "Twin" not in ItineraryHtmlRenderer().render(itinerary)


def test_html_export_escapes_content_and_renders_new_fields():
    """Assert text escaping, factual field selection and rendering of an additive model field."""

    @dataclass
    class ExtendedDay(ItineraryDay):
        """Supply transport metadata to exercise automatic rendering of additional fields."""

        transport: str = "Private car"

    itinerary = Itinerary(
        trip_name='Trip </script><script>alert("x")</script> & snow',
        days=[
            ExtendedDay(
                activities=[
                    ItineraryActivity("morning", "Walk <lake>\nOptional market"),
                    ItineraryActivity("night", "Stars"),
                ],
                accommodation_name="Hotel & Spa",
            )
        ],
    )
    html = ItineraryHtmlRenderer().render(itinerary)
    assert "<script>" not in html
    assert "&lt;script&gt;alert" in html
    assert '</script><script>alert("x")' not in html
    assert "Walk &lt;lake&gt;" in html
    assert "Hotel &amp; Spa" in html
    assert "Night" in html and "Stars" in html and "Private car" in html
    custom = ItineraryHtmlRenderer([ItineraryColumn("morning", "Start of day")]).render(itinerary)
    assert "Start of day" in custom
    assert "Stars" not in custom.split('<script id="thea-itinerary"')[0]


@pytest.mark.parametrize(
    "block",
    [
        "",
        '<script id="thea-itinerary" type="application/json">{bad}</script>',
        '<script id="thea-itinerary" type="application/json">{"version":2}</script>',
        '<script id="thea-itinerary" type="text/javascript">{}</script>',
        '<script id="thea-itinerary" type="application/json">{"version":1}</script>',
    ],
)
def test_generated_html_rejects_missing_invalid_or_unsupported_payloads(block):
    """Report unsupported documents instead of silently falling back to LLM extraction."""
    with pytest.raises(ValueError):
        ItineraryHtmlReader.read(f"<html><body>{block}</body></html>")
    valid = ItineraryHtmlRenderer().render(Itinerary())
    with pytest.raises(ValueError, match="one complete"):
        ItineraryHtmlReader.read(valid + valid)


@pytest.mark.parametrize(
    ("index", "field", "opening", "closing", "gap", "link"),
    [
        (0, "morning", "(", ")", " ", "https://maps.google.com/?q=34.0%2C74.8"),
        (0, "morning", "[", "]", "", "HTTPS://maps.google.com/?q=34.0%2C74.8"),
        (1, "afternoon", "(", ")", "", None),
        (2, "evening", "[", "]", " ", "https://example.test/places/kartse-khar"),
        (3, "description", "[", "]", "", None),
    ],
)
def test_place_reference_normalization_prefers_maps_then_inline_coordinates(
    ladakh_records, monkeypatch, index, field, opening, closing, gap, link
):
    """Prefer Maps pins; otherwise bind adjacent coordinate pairs to the exact named stop."""
    _, itinerary = ladakh_records
    itinerary.timezone = "Asia/Kolkata"
    day = itinerary.days[index]
    for other in itinerary.days:
        if other is not day:
            other.activities = []
    name = "Reference place"
    reference = f"[{name}]({link})" if link else name
    latitude = "91" if link and "maps.google.com" in link else "34.43"
    text = f"Visit {reference}{gap}{opening}{latitude}, 75.83{closing}."
    day.activities = [
        ItineraryActivity(
            time_of_day=None if field == "description" else field,
            description=text,
        )
    ]
    network = Mock(side_effect=AssertionError("Explicit references need no network."))
    monkeypatch.setattr("itinerary.places.build_opener", network)
    expected = (34.0, 74.8) if link and "maps.google.com" in link else (34.43, 75.83)
    restored = resolve_itinerary_places(itinerary)
    assert description_coordinates(restored.days[index].activities[0].description) == [expected]
    assert "http" not in str(restored)
    assert name in restored.days[index].activities[0].description
    network.assert_not_called()


@pytest.mark.parametrize("canonical", [False, True])
def test_google_maps_short_links_resolve_pin_not_viewport(monkeypatch, canonical):
    """Follow a mocked share link and use selected-place metadata instead of map center."""
    pin_url = "https://www.google.com/maps/place/Dras/@0,0,12z/data=!3d34.43!4d75.83"
    response = Mock()
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    response.geturl.return_value = (
        "https://www.google.com/maps/place/Dras/" if canonical else pin_url
    )
    response.read.return_value = f'<link rel="canonical" href="{pin_url}">'.encode()
    opener = Mock()
    opener.open.return_value = response
    monkeypatch.setattr("itinerary.places.build_opener", Mock(return_value=opener))
    assert google_maps_coordinates("https://maps.app.goo.gl/example") == (34.43, 75.83)
    assert opener.open.call_args.kwargs["timeout"] == 10
    if canonical:
        response.read.assert_called_once_with(262_144)


@pytest.mark.parametrize(
    ("name", "pair", "expected"),
    [
        ("Lamayuru", "34.28\u00b0 N, 76.77\u00b0 E", (34.28, 76.77)),
        (
            "Dras War Memorial",
            " 34\u00b025\u203249.945\u2033N, 75\u00b045\u20325.126\u2033E",
            (34.43054027777778, 75.75142388888889),
        ),
    ],
)
@pytest.mark.parametrize(("opening", "closing", "gap"), [("(", ")", " "), ("[", "]", "")])
def test_user_place_coordinate_notations(name, pair, expected, opening, closing, gap):
    """Resolve the supplied hemisphere and DMS examples with either adjacent bracket form."""
    assert adjacent_coordinates(
        name, f"{name.swapcase()}{gap}{opening}{pair.swapcase()}{closing}"
    ) == pytest.approx(expected)


def test_coordinate_references_do_not_borrow_nearby_or_invalid_points(monkeypatch):
    """Reject nonadjacent/ambiguous points and never substitute brackets for failed Maps."""
    assert adjacent_coordinates("Leh", "Leh Palace (34.1, 77.5)") is None
    assert adjacent_coordinates("Leh", "Leh, near the river (34.1, 77.5)") is None
    assert adjacent_coordinates("Leh", "Leh (34.1, 77.5]") is None
    with pytest.raises(ValueError, match="range"):
        adjacent_coordinates("Leh", "Leh[91, 77.5]")
    with pytest.raises(ValueError, match="conflicting"):
        adjacent_coordinates("Leh", "Leh[34.1,77.5]; Leh(34.2,77.5)")
    opener = Mock()
    opener.open.side_effect = TimeoutError()
    monkeypatch.setattr("itinerary.places.build_opener", Mock(return_value=opener))
    itinerary = Itinerary(
        days=[
            ItineraryDay(
                activities=[
                    ItineraryActivity(
                        time_of_day=None,
                        description="[Leh](https://maps.app.goo.gl/example)[34.1,77.5]",
                    )
                ],
            )
        ]
    )
    with pytest.raises(TimeoutError):
        resolve_itinerary_places(itinerary)


@pytest.mark.parametrize("layout", ["timed", "description"])
def test_example_html_json_class_round_trip_reproduces_identical_html(layout, tmp_path):
    """Round-trip both actual sample documents through JSON and classes with identical output."""
    folder = Path(__file__).parent / "fixtures"
    html = (folder / f"ladakh_{layout}_generated.html").read_text(encoding="utf-8")
    itinerary = ItineraryHtmlReader.read(html)
    expected = Itinerary.from_dict(
        json.loads((folder / "ladakh_four_days.json").read_text(encoding="utf-8"))
    )
    if layout == "description":
        for day in expected.days:
            day.activities = [
                ItineraryActivity(None, "\n".join(item.description for item in day.activities))
            ]
    assert itinerary == expected
    output = tmp_path / "trip.json"
    output.write_text(str(itinerary), encoding="utf-8")
    restored = load_itinerary(str(output))
    assert restored == expected
    assert all(isinstance(day, ItineraryDay) for day in restored.days)
    assert all(
        isinstance(item, ItineraryActivity) for day in restored.days for item in day.activities
    )
    assert restored.__dict__["start_date"] == date(2026, 9, 3)
    assert set(restored.days[0].activities[0].to_dict()) == {"time_of_day", "description"}
    kargil = next(
        item for item in restored.days[1].activities if "Kargil [34.5538522" in item.description
    )
    assert kargil.locations["Kargil"] == (34.5538522, 76.1348944)
    assert re.findall(r'<th scope="col">(.*?)</th>', html) == (
        ["Day / Hotel / City", "Description"]
        if layout == "description"
        else ["Day / Hotel / City", "Morning", "Afternoon", "Evening"]
    )
    assert ItineraryHtmlRenderer().render(restored) == html
    assert "http" not in str(restored)


def test_activity_locations_refresh_and_group_reference_names_case_insensitively():
    """Keep transient locations current without introducing JSON/schema fields or duplicate names."""
    activity = ItineraryActivity(None, "Visit Leh [34.15, 77.58]; LEH (34.15, 77.58)")
    assert activity.locations == {"Leh": (34.15, 77.58)}
    activity.description += "; Kargil [34.55, 76.13]"
    assert activity.locations["Kargil"] == (34.55, 76.13)
    assert "locations" not in activity.to_dict()
    assert "locations" not in ItineraryActivity.json_schema()["properties"]
    activity.description += "; leh [35, 78]"
    with pytest.raises(ValueError, match="conflicting"):
        _ = activity.locations


def test_text_endpoint_sends_selected_model_and_rejects_truncation(monkeypatch):
    """Assert endpoint payload construction and completion checks through a fake HTTP response."""
    response = Mock()
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    response.read.return_value = json.dumps(
        {"choices": [{"finish_reason": "stop", "message": {"content": '{"days": []}'}}]}
    )
    request = Mock(return_value=response)
    monkeypatch.setattr("itinerary.text_backend.urlopen", request)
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
