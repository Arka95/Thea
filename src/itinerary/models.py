"""Define the typed records shared by itinerary extraction and downstream services.

Dataclass construction normalizes dates, coordinates and nested records.
Validation checks schedule consistency and field types so document extraction,
web enrichment, caption matching and HTML rendering share one data contract.
Recursive serialization represents dates as ISO strings and records as mappings.
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, field, fields, is_dataclass
from datetime import date as Date
from typing import Any, get_args, get_origin, get_type_hints
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

PERIODS = ("morning", "afternoon", "evening", "night")


def parse_date(value: str | Date | None) -> Date | None:
    """Convert ISO text to a calendar date, preserving an absent value as None."""
    if value is None or type(value) is Date:
        return value
    if not isinstance(value, str):
        raise TypeError("Dates must be ISO YYYY-MM-DD strings or null.")
    return Date.fromisoformat(value)


def validate_coordinates(value) -> tuple[float, float] | None:
    """Check geographic bounds and return a latitude/longitude float tuple."""
    if value is None:
        return None
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ValueError("Coordinates must contain latitude and longitude.")
    if any(type(number) not in (int, float) or not math.isfinite(number) for number in value):
        raise ValueError("Coordinates must be finite numbers.")
    latitude, longitude = value
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        raise ValueError("Coordinates are out of range.")
    return float(latitude), float(longitude)


def _validate_text_fields(instance, names, *, optional=False):
    """Check named text fields against their required or nullable string contract."""
    for name in names:
        value = getattr(instance, name)
        if not isinstance(value, str) and not (optional and value is None):
            raise ValueError(f"{name} must be a string" + (" or null." if optional else "."))


def _clean_details(details):
    """Keep string-valued document details after filtering accommodation URL keys."""
    if not isinstance(details, dict) or any(
        not isinstance(key, str) or not isinstance(value, str) for key, value in details.items()
    ):
        raise ValueError("extra_details must map strings to strings.")
    return {
        key: value
        for key, value in details.items()
        if not (
            any(
                name in "".join(filter(str.isalnum, key.casefold()))
                for name in ("accommodation", "hotel")
            )
            and any(name in key.casefold() for name in ("link", "url", "website"))
        )
    }


class JsonModel:
    """Share recursive JSON conversion across itinerary dataclasses.

    Dataclass traversal handles nested records, while ISO formatting preserves
    calendar dates in a reusable interchange format.
    """

    def to_dict(self) -> dict[str, Any]:
        """Traverse nested dataclasses and convert dates and tuples to JSON-ready values."""
        return json.loads(json.dumps(asdict(self), default=lambda value: value.isoformat()))

    def __str__(self) -> str:
        """Format the recursively converted record as indented UTF-8-capable JSON text."""
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2)

    @classmethod
    def json_schema(cls) -> dict:
        """Describe the dataclass fields for constrained structured generation."""

        def describe(annotation):
            primitives = {
                str: "string",
                int: "integer",
                float: "number",
                bool: "boolean",
                dict: "object",
                type(None): "null",
            }
            if annotation is Any:
                return {}
            if annotation in primitives:
                return {"type": primitives[annotation]}
            if annotation is Date:
                return {"type": "string", "format": "date"}
            if is_dataclass(annotation):
                hints = get_type_hints(annotation)
                properties = {item.name: describe(hints[item.name]) for item in fields(annotation)}
                if "time_of_day" in properties:
                    nullable = type(None) in get_args(hints["time_of_day"])
                    properties["time_of_day"] = {
                        "enum": [*PERIODS, None] if nullable else list(PERIODS)
                    }
                return {
                    "type": "object",
                    "properties": properties,
                    "required": list(properties),
                    "additionalProperties": False,
                }
            origin, arguments = get_origin(annotation), get_args(annotation)
            if origin in (list, tuple):
                result = {"type": "array", "items": describe(arguments[0])}
                if origin is tuple:
                    result.update(minItems=len(arguments), maxItems=len(arguments))
                return result
            if origin is dict:
                return {
                    "type": "object",
                    "additionalProperties": describe(arguments[1]),
                }
            return {"anyOf": [describe(item) for item in arguments]}

        return describe(cls)


@dataclass
class ItineraryActivity(JsonModel):
    """Associate one planned activity with a time period and geographic location.

    Activity-specific coordinates let a travelling day represent distinct stops
    for geographic matching and time-of-day presentation.
    """

    time_of_day: str = "morning"
    description: str = ""
    location_name: str | None = None
    coordinates: tuple[float, float] | None = None

    def __post_init__(self):
        """Check the period and text fields, then normalize optional coordinates."""
        if self.time_of_day not in PERIODS:
            raise ValueError(f"time_of_day must be one of {PERIODS}.")
        _validate_text_fields(self, ("description",))
        _validate_text_fields(self, ("location_name",), optional=True)
        self.coordinates = validate_coordinates(self.coordinates)


@dataclass
class ItineraryDay(JsonModel):
    """Collect a day's schedule, base location and accommodation details.

    Period fields hold the documented plan, activities describe individual
    stops, and summary holds the day-level plan.
    The numbered day supports trips whose calendar dates are resolved later.
    """

    date: Date | None = None
    morning: str = ""
    afternoon: str = ""
    evening: str = ""
    night: str = ""
    day_number: int = 1
    location_base_name: str | None = None
    location_base_coordinates: tuple[float, float] | None = None
    accommodation_name: str | None = None
    room_details: str | None = None
    activities: list[ItineraryActivity] = field(default_factory=list)
    extra_details: dict[str, str] = field(default_factory=dict)
    summary: str = ""

    def __post_init__(self):
        """Normalize the date, coordinates and activities, then validate day metadata."""
        self.date = parse_date(self.date)
        if type(self.day_number) is not int or self.day_number < 1:
            raise ValueError("day_number must be a positive integer.")
        _validate_text_fields(self, (*PERIODS, "summary"))
        _validate_text_fields(
            self,
            ("location_base_name", "accommodation_name", "room_details"),
            optional=True,
        )
        self.location_base_coordinates = validate_coordinates(self.location_base_coordinates)
        if not isinstance(self.activities, list):
            raise TypeError("activities must be an array.")
        self.activities = [
            item if isinstance(item, ItineraryActivity) else ItineraryActivity(**item)
            for item in self.activities
        ]
        self.extra_details = _clean_details(self.extra_details)


@dataclass
class ItineraryEnrichment(JsonModel):
    """Attach a sourced activity recommendation or place lookup to a numbered day.

    Source URLs preserve the evidence used to form a suggestion, while its kind
    distinguishes proposed activities from geographic reference information.
    """

    day_number: int
    description: str
    source_urls: list[str]
    kind: str = "recommendation"
    time_of_day: str | None = None
    location_name: str | None = None
    coordinates: tuple[float, float] | None = None

    def __post_init__(self):
        """Validate the suggestion kind, target period, coordinates and HTTP(S) sources."""
        if type(self.day_number) is not int or self.day_number < 1:
            raise ValueError("day_number must be a positive integer.")
        if self.kind not in {"recommendation", "place_lookup"}:
            raise ValueError("kind must be recommendation or place_lookup.")
        if self.time_of_day is not None and self.time_of_day not in PERIODS:
            raise ValueError("Invalid enrichment time_of_day.")
        _validate_text_fields(self, ("description",))
        _validate_text_fields(self, ("location_name",), optional=True)
        self.coordinates = validate_coordinates(self.coordinates)
        if not isinstance(self.source_urls, list) or not self.source_urls:
            raise ValueError("Enrichment requires source_urls.")
        for url in self.source_urls:
            if not isinstance(url, str) or urlparse(url).scheme not in {
                "http",
                "https",
            }:
                raise ValueError("Enrichment sources must be HTTP(S) URLs.")
            if not urlparse(url).netloc:
                raise ValueError("Enrichment source URL needs a host.")


@dataclass
class Itinerary(JsonModel):
    """Aggregate trip dates, timezone, daily records and sourced suggestions.

    Nested models provide a consistent representation for extraction, matching
    and presentation. Optional dates and locations support partially specified
    trips, and validation ties suggestions to their documented days.
    """

    start_date: Date | None = None
    end_date: Date | None = None
    trip_name: str | None = None
    days: list[ItineraryDay] = field(default_factory=list)
    timezone: str | None = None
    extra_details: dict[str, str] = field(default_factory=dict)
    enrichment: list[ItineraryEnrichment] = field(default_factory=list)

    def __post_init__(self):
        """Build nested records and check timezone, day uniqueness and date-range consistency."""
        self.start_date, self.end_date = (
            parse_date(self.start_date),
            parse_date(self.end_date),
        )
        _validate_text_fields(self, ("trip_name", "timezone"), optional=True)
        self.extra_details = _clean_details(self.extra_details)
        if self.timezone is not None:
            ZoneInfo(self.timezone)
        if not isinstance(self.days, list) or not isinstance(self.enrichment, list):
            raise TypeError("days and enrichment must be arrays.")
        self.days = [
            day if isinstance(day, ItineraryDay) else ItineraryDay(**day) for day in self.days
        ]
        self.enrichment = [
            item if isinstance(item, ItineraryEnrichment) else ItineraryEnrichment(**item)
            for item in self.enrichment
        ]
        numbers = [day.day_number for day in self.days]
        dates = [day.date for day in self.days if day.date]
        if len(set(numbers)) != len(numbers) or len(set(dates)) != len(dates):
            raise ValueError("Itinerary day numbers and known dates must be unique.")
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("start_date must not follow end_date.")
        for day in self.days:
            if day.date and (
                (self.start_date and day.date < self.start_date)
                or (self.end_date and day.date > self.end_date)
            ):
                raise ValueError("Day date falls outside the trip date range.")
        if any(item.day_number not in numbers for item in self.enrichment):
            raise ValueError("Enrichment must reference an existing day_number.")

    @classmethod
    def from_dict(cls, data: dict) -> Itinerary:
        """Construct typed trip records from a mapping and report structural errors as ValueError."""
        try:
            if not isinstance(data, dict):
                raise TypeError("Itinerary must be a JSON object.")
            data = {key: value for key, value in data.items() if key != "notes"}
            days = data.get("days")
            if isinstance(days, list):
                data["days"] = []
                for day in days:
                    if isinstance(day, dict):
                        day = dict(day)
                        legacy_notes = day.pop("notes", "")
                        if not day.get("summary"):
                            day["summary"] = legacy_notes
                    data["days"].append(day)
            return cls(**data)
        except (TypeError, KeyError) as error:
            raise ValueError("Invalid itinerary structure or unknown field.") from error


def extraction_example() -> dict:
    """Serialize representative models to keep the LLM's example aligned with the schema."""
    return Itinerary(days=[ItineraryDay(activities=[ItineraryActivity()])]).to_dict() | {
        "enrichment": []
    }


def field_label(name: str) -> str:
    """Convert an underscored field name into a readable presentation label."""
    return name.replace("_", " ").capitalize()


def detail_fields(model, excluded: set[str]):
    """Yield populated dataclass fields selected for the renderer's detail panels."""
    for item in fields(model):
        value = getattr(model, item.name)
        if item.name not in excluded and value is not None and value != "" and value != []:
            yield item.metadata.get("label", field_label(item.name)), value
