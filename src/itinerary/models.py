"""Define the typed records shared by itinerary extraction and downstream services.

Dataclass construction normalizes dates, coordinates and nested records.
Validation checks schedule consistency and field types so HTML loading,
web enrichment, caption matching and HTML rendering share one data contract.
Recursive serialization represents dates as ISO strings and records as mappings.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import asdict, dataclass, field, fields, is_dataclass
from datetime import date as Date
from typing import Any, get_args, get_origin, get_type_hints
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
    """Hold one schedule section, retaining place coordinates inside its description."""

    time_of_day: str | None = None
    description: str = ""

    def __post_init__(self):
        """Validate an explicit period or an untimed day description without inferring a time."""
        if isinstance(self.time_of_day, str):
            self.time_of_day = self.time_of_day.strip().casefold()
        if self.time_of_day is not None and self.time_of_day not in PERIODS:
            raise ValueError(f"time_of_day must be one of {PERIODS} or null.")
        _validate_text_fields(self, ("description",))

    @property
    def locations(self) -> dict[str, tuple[float, float]]:
        """Read named inline references on demand without adding fields to serialized data."""
        from itinerary.places import description_locations

        return description_locations(self.description)


@dataclass
class ItineraryDay(JsonModel):
    """Collect a day's schedule, base location and accommodation details.

    A single activity is the day's Description/Details. Multiple activities
    represent uniquely labelled morning, afternoon, evening or night sections.
    """

    date: Date | None = None
    day_number: int = 1
    location_base_name: str | None = None
    location_base_coordinates: tuple[float, float] | None = None
    accommodation_name: str | None = None
    activities: list[ItineraryActivity] = field(default_factory=list)

    def __post_init__(self):
        """Normalize the date, coordinates and activities, then validate day metadata."""
        self.date = parse_date(self.date)
        if type(self.day_number) is not int or self.day_number < 1:
            raise ValueError("day_number must be a positive integer.")
        _validate_text_fields(
            self,
            ("location_base_name", "accommodation_name"),
            optional=True,
        )
        self.location_base_coordinates = validate_coordinates(self.location_base_coordinates)
        if not isinstance(self.activities, list):
            raise TypeError("activities must be an array.")
        self.activities = [
            item if isinstance(item, ItineraryActivity) else ItineraryActivity(**item)
            for item in self.activities
        ]
        periods = [item.time_of_day for item in self.activities]
        if len(periods) > 1 and (None in periods or len(set(periods)) != len(periods)):
            raise ValueError("Multiple activities require unique explicit time_of_day labels.")

    def enrich_activity(self, activity: ItineraryActivity):
        """Append missing details to the matching section without replacing its existing plan."""
        target = next(
            (item for item in self.activities if item.time_of_day == activity.time_of_day), None
        )
        if target is None:
            if activity.time_of_day is None and self.activities:
                raise ValueError("Choose an explicit period when enriching a timed day.")
            if len(self.activities) == 1 and self.activities[0].time_of_day is None:
                target = self.activities[0]
            else:
                self.activities.append(activity)
                return
        target.description = append_description(target.description, activity.description)


def append_description(existing: str, addition: str) -> str:
    """Append a new sourced detail without replacing or repeating existing description text."""
    return (
        existing
        if not addition or addition.casefold() in existing.casefold()
        else "\n".join(text for text in (existing, addition) if text)
    )


def _legacy_day(data: dict) -> dict:
    """Fold retired period fields and per-place records into description-only schedule sections."""
    data = dict(data)
    data.pop("room_details", None)
    data.pop("extra_details", None)
    notes = data.pop("notes", "")
    summary = data.pop("summary", "") or notes
    sections = {period: data.pop(period, "") for period in PERIODS}
    activities = data.get("activities", [])
    legacy = any(
        isinstance(item, dict) and set(item) - {"time_of_day", "description"} for item in activities
    )
    if any(
        isinstance(item, dict)
        and set(item)
        - {"time_of_day", "description", "location_name", "coordinates", "location_url"}
        for item in activities
    ):
        raise ValueError("Unknown activity field.")
    if not any(sections.values()) and not legacy:
        if summary:
            if not activities:
                data["activities"] = [{"time_of_day": None, "description": summary}]
            else:
                data["activities"] = [dict(item) for item in activities]
                last = data["activities"][-1]
                last["description"] = append_description(last.get("description", ""), summary)
        return data
    untimed = summary
    for item in activities:
        text = item.get("description", "")
        name, point, url = (
            item.get("location_name"),
            item.get("coordinates"),
            item.get("location_url"),
        )
        if name:
            reference = f"[{name}]({url})" if url else name
            if point is not None:
                latitude, longitude = validate_coordinates(point)
                reference += f" [{latitude}, {longitude}]"
            text = (
                re.sub(
                    re.escape(name),
                    lambda match, value=reference: value,
                    text,
                    count=1,
                    flags=re.IGNORECASE,
                )
                if name.casefold() in text.casefold()
                else append_description(text, reference)
            )
        period = item.get("time_of_day")
        if isinstance(period, str):
            period = period.strip().casefold()
        if period is None and name:
            period = next(
                (key for key, value in sections.items() if name.casefold() in value.casefold()),
                None,
            )
        if period in PERIODS:
            sections[period] = append_description(sections[period], text)
        else:
            untimed = append_description(untimed, text)
    if any(sections.values()):
        if untimed:
            last = next(period for period in reversed(PERIODS) if sections[period])
            sections[last] = append_description(sections[last], untimed)
        data["activities"] = [
            {"time_of_day": period, "description": text}
            for period, text in sections.items()
            if text
        ]
    else:
        data["activities"] = [{"time_of_day": None, "description": untimed}] if untimed else []
    return data


@dataclass
class Itinerary(JsonModel):
    """Aggregate trip dates, timezone and daily records with directly enriched descriptions.

    Nested models provide a consistent representation for extraction, matching
    and presentation. Optional dates and locations support partially specified
    trips. Enrichment updates these same records rather than a parallel model.
    """

    start_date: Date | None = None
    end_date: Date | None = None
    trip_name: str | None = None
    days: list[ItineraryDay] = field(default_factory=list)
    timezone: str | None = None
    extra_details: dict[str, str] = field(default_factory=dict)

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
        if not isinstance(self.days, list):
            raise TypeError("days must be an array.")
        self.days = [
            day if isinstance(day, ItineraryDay) else ItineraryDay(**day) for day in self.days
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

    @classmethod
    def from_dict(cls, data: dict) -> Itinerary:
        """Construct typed trip records from a mapping and report structural errors as ValueError."""
        try:
            if not isinstance(data, dict):
                raise TypeError("Itinerary must be a JSON object.")
            data = {key: value for key, value in data.items() if key != "notes"}
            legacy_enrichment = data.pop("enrichment", [])
            if isinstance(data.get("days"), list):
                data["days"] = [
                    _legacy_day(day) if isinstance(day, dict) else day for day in data["days"]
                ]
            result = cls(**data)
            if not isinstance(legacy_enrichment, list):
                raise TypeError("Legacy enrichment must be an array.")
            for item in legacy_enrichment:
                day = next(
                    (day for day in result.days if day.day_number == item["day_number"]), None
                )
                if day is None:
                    raise ValueError("Legacy enrichment must reference an existing day.")
                description = item["description"]
                name = item.get("location_name")
                point = validate_coordinates(item.get("coordinates"))
                if name and point:
                    description = append_description(
                        description, f"{name} [{point[0]}, {point[1]}]"
                    )
                if (
                    item.get("kind") == "place_lookup"
                    and name
                    and day.location_base_name
                    and name.casefold() == day.location_base_name.casefold()
                ):
                    if day.location_base_coordinates is None:
                        day.location_base_coordinates = point
                else:
                    period = item.get("time_of_day")
                    if period is None and len(day.activities) > 1:
                        period = next(
                            (
                                activity.time_of_day
                                for activity in day.activities
                                if name and name.casefold() in activity.description.casefold()
                            ),
                            None,
                        )
                    day.enrich_activity(ItineraryActivity(period, description))
            return result
        except (TypeError, KeyError) as error:
            raise ValueError("Invalid itinerary structure or unknown field.") from error


def field_label(name: str) -> str:
    """Convert an underscored field name into a readable presentation label."""
    return name.replace("_", " ").capitalize()


def detail_fields(model, excluded: set[str]):
    """Yield populated dataclass fields selected for the renderer's detail panels."""
    for item in fields(model):
        value = getattr(model, item.name)
        if item.name not in excluded and value is not None and value != "" and value != []:
            yield item.metadata.get("label", field_label(item.name)), value
