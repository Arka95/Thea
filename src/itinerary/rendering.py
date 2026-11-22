"""Format structured itinerary facts into a printable day-wise HTML document.

Separate page, row and stylesheet assets define the layout. Escaped field values
populate configurable period columns and detail panels, allowing model additions
to appear through the shared dataclass-field renderer.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from html import escape
from importlib.resources import files
from string import Template

from itinerary.models import PERIODS, Itinerary, ItineraryDay, detail_fields


@dataclass(frozen=True)
class ItineraryColumn:
    """Pair a day-model field with its table heading for configurable period layouts."""

    field_name: str
    heading: str


class ItineraryHtmlRenderer:
    """Build a day/hotel/city table from typed itinerary records and packaged templates.

    Period columns present scheduled text, identity cells show accommodation and
    geographic details, and detail panels expose additional populated fields.
    Escaping keeps supplied text suitable for insertion into HTML.
    """

    def __init__(self, columns=None):
        """Store supplied columns or the default morning, afternoon, evening and night layout."""
        self.columns = (
            tuple(columns)
            if columns is not None
            else tuple(ItineraryColumn(period, period.capitalize()) for period in PERIODS)
        )

    def _text(self, value) -> str:
        """Serialize compound values and HTML-escape text inside a line-preserving span."""
        if isinstance(value, (dict, list, tuple)):
            value = json.dumps(value, ensure_ascii=False)
        return f'<span class="text">{escape(str(value))}</span>'

    def _details(self, pairs) -> str:
        """Format label/value pairs as escaped detail blocks for trip and day panels."""
        return "".join(
            f'<div class="detail"><strong>{escape(label)}:</strong> {self._text(value)}</div>'
            for label, value in pairs
        )

    def _has_night_information(self, itinerary: Itinerary) -> bool:
        """Detect meaningful night text or activity metadata to control Night visibility."""
        placeholders = {"", "-", "--", "\u2013", "\u2014", "n/a", "na"}
        return any(
            day.night.strip().casefold() not in placeholders
            or any(
                item.time_of_day == "night"
                and (
                    item.description.strip().casefold() not in placeholders
                    or item.location_name
                    or item.coordinates
                )
                for item in day.activities
            )
            for day in itinerary.days
        )

    def _day_identity(self, day: ItineraryDay) -> str:
        """Build a day's identity cell from date, accommodation, city and available coordinates."""
        date_text = f" - {day.date.isoformat()}" if day.date else ""
        result = f"<strong>Day {day.day_number}{date_text}</strong>"
        for value in (day.accommodation_name, day.location_base_name, day.room_details):
            if value:
                result += f'<div class="detail">{self._text(value)}</div>'
        if day.location_base_coordinates is not None:
            latitude, longitude = day.location_base_coordinates
            result += self._details([("Location", f"{latitude:.6f}, {longitude:.6f}")])
        return result

    def render(self, itinerary: Itinerary) -> str:
        """Populate page and row templates from documented trip and day fields.

        Night visibility follows the day's text and activities. Period content
        fills table cells, and remaining populated fields feed the detail panels
        so additional model attributes receive a readable default presentation.
        """
        assets = files("itinerary").joinpath("templates")
        row_template = Template(assets.joinpath("row.html").read_text(encoding="utf-8"))
        rows = []
        has_night = self._has_night_information(itinerary)
        columns = tuple(
            column for column in self.columns if column.field_name != "night" or has_night
        )
        displayed = {column.field_name for column in columns}
        for day in sorted(itinerary.days, key=lambda item: item.day_number):
            identity = self._day_identity(day)
            identity += self._details(
                detail_fields(
                    day,
                    displayed
                    | {
                        "day_number",
                        "date",
                        "activities",
                        "extra_details",
                        "accommodation_name",
                        "location_base_name",
                        "room_details",
                        "location_base_coordinates",
                    }
                    | (set() if has_night else {"night"}),
                )
            )
            identity += self._details(day.extra_details.items())
            cells = [f'<th scope="row">{identity}</th>']
            for column in columns:
                value = getattr(day, column.field_name, "")
                activity_text = "\n".join(
                    item.description
                    for item in day.activities
                    if item.time_of_day == column.field_name and item.description
                )
                if not value:
                    value = activity_text
                cells.append(f"<td>{self._text(value)}</td>")
            undisplayed = [item for item in day.activities if item.time_of_day not in displayed]
            activity_details = [
                (f"{item.time_of_day.capitalize()} activity", item.to_dict())
                for item in day.activities
                if item in undisplayed
                or item.location_name
                or item.coordinates
                or (
                    getattr(day, item.time_of_day)
                    and item.description not in getattr(day, item.time_of_day)
                )
            ]
            if activity_details:
                cells[0] = cells[0].replace("</th>", self._details(activity_details) + "</th>")
            rows.append(row_template.substitute(cells="".join(cells)))
        summary = self._details(
            detail_fields(itinerary, {"trip_name", "days", "enrichment", "extra_details"})
        ) + self._details(itinerary.extra_details.items())
        headings = '<th scope="col">Day / Hotel / City</th>' + "".join(
            f'<th scope="col">{escape(column.heading)}</th>' for column in columns
        )
        return Template(assets.joinpath("page.html").read_text(encoding="utf-8")).substitute(
            title=escape(itinerary.trip_name or "Travel itinerary"),
            summary=summary,
            headings=headings,
            rows="".join(rows),
            stylesheet=assets.joinpath("style.css").read_text(encoding="utf-8"),
        )
