"""Format structured itinerary facts into a printable day-wise HTML document.

Separate page, row and stylesheet assets define the layout. Escaped field values
populate configurable period columns and detail panels, allowing model additions
to appear through the shared dataclass-field renderer.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from html import escape
from html.parser import HTMLParser
from importlib.resources import files
from string import Template

from itinerary.models import (
    PERIODS,
    Itinerary,
    ItineraryDay,
    detail_fields,
)


class ItineraryHtmlReader(HTMLParser):
    """Reconstruct typed itineraries from the versioned payload in generated HTML.

    The payload is authoritative for generated, unedited documents, independent
    of presentation columns and styles. No model or browser execution is needed.
    """

    def __init__(self):
        """Initialize a parser that collects only Thea's non-executable JSON block."""
        super().__init__(convert_charrefs=False)
        self.payloads = []
        self.collecting = False

    def handle_starttag(self, tag, attrs):
        """Recognize the generated itinerary block and reject incompatible encodings."""
        attributes = dict(attrs)
        if tag == "script" and attributes.get("id", "").casefold() == "thea-itinerary":
            if attributes.get("type", "").casefold() != "application/json":
                raise ValueError("Thea itinerary payload must use application/json.")
            self.payloads.append([])
            self.collecting = True

    def handle_endtag(self, tag):
        """Stop payload collection at its script boundary."""
        if tag == "script":
            self.collecting = False

    def handle_data(self, data):
        """Collect payload text without interpreting HTML entities or executing scripts."""
        if self.collecting:
            self.payloads[-1].append(data)

    @classmethod
    def read(cls, html: str) -> Itinerary:
        """Validate one supported payload and reconstruct its complete class structure."""
        parser = cls()
        parser.feed(html)
        parser.close()
        if len(parser.payloads) != 1 or parser.collecting:
            raise ValueError("Expected one complete Thea itinerary payload; export HTML again.")
        payload = json.loads("".join(parser.payloads[0]))
        if (
            not isinstance(payload, dict)
            or type(payload.get("version")) is not int
            or payload["version"] != 1
        ):
            raise ValueError("Unsupported Thea itinerary HTML version; export HTML again.")
        return Itinerary.from_dict(payload.get("itinerary"))


@dataclass(frozen=True)
class ItineraryColumn:
    """Pair a section period or virtual description column with its table heading."""

    field_name: str
    heading: str

    def __post_init__(self):
        """Normalize the matching key while preserving the requested visible heading."""
        object.__setattr__(self, "field_name", self.field_name.strip().casefold())


class ItineraryHtmlRenderer:
    """Build a day/hotel/city table from typed itinerary records and packaged templates.

    Period columns present scheduled text, identity cells show accommodation and
    geographic details, and detail panels expose additional populated fields.
    Escaping keeps supplied text suitable for insertion into HTML.
    """

    def __init__(self, columns=None):
        """Store explicit columns or adapt the standard layout to timed and untimed plans."""
        self.automatic_columns = columns is None
        self.columns = (
            tuple(columns)
            if columns is not None
            else tuple(ItineraryColumn(period, period.capitalize()) for period in PERIODS)
        )
        fields = {column.field_name for column in self.columns}
        if fields.intersection({"summary", "description"}) and fields.intersection(PERIODS):
            raise ValueError("Choose Description/Details or time-of-day columns, not both.")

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

    def _columns(self, itinerary: Itinerary, has_night: bool) -> tuple[ItineraryColumn, ...]:
        """Use Description for single-section days, otherwise the explicit period layout."""
        columns = tuple(
            column for column in self.columns if column.field_name != "night" or has_night
        )
        if self.automatic_columns and all(len(day.activities) <= 1 for day in itinerary.days):
            columns = (ItineraryColumn("description", "Description"),)
        return columns

    def _day_identity(self, day: ItineraryDay) -> str:
        """Build a day's identity cell from date, accommodation, city and available coordinates."""
        date_text = f" - {day.date.isoformat()}" if day.date else ""
        result = f"<strong>Day {day.day_number}{date_text}</strong>"
        city = day.location_base_name or ""
        if day.location_base_coordinates is not None:
            latitude, longitude = day.location_base_coordinates
            city += f" [{latitude:.6f}, {longitude:.6f}]"
        for value in (day.accommodation_name, city):
            if value:
                result += f'<div class="detail">{self._text(value)}</div>'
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
        has_night = any(
            item.time_of_day == "night"
            and item.description.strip().casefold()
            not in {"", "-", "--", "\u2013", "\u2014", "n/a", "na"}
            for day in itinerary.days
            for item in day.activities
        )
        columns = self._columns(itinerary, has_night)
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
                        "accommodation_name",
                        "location_base_name",
                        "location_base_coordinates",
                    }
                    | set(PERIODS),
                )
            )
            cells = [f'<th scope="row">{identity}</th>']
            if (
                len(day.activities) == 1
                and day.activities[0].time_of_day is None
                and len(columns) > 1
            ):
                cells.append(
                    f'<td colspan="{len(columns)}">{self._text(day.activities[0].description)}</td>'
                )
                rows.append(row_template.substitute(cells="".join(cells)))
                continue
            for column in columns:
                value = "\n".join(
                    item.description
                    for item in day.activities
                    if column.field_name in {"description", "summary"}
                    or item.time_of_day == column.field_name
                )
                cells.append(f"<td>{self._text(value)}</td>")
            rows.append(row_template.substitute(cells="".join(cells)))
        summary = self._details(
            detail_fields(itinerary, {"trip_name", "days", "extra_details"})
        ) + self._details(itinerary.extra_details.items())
        attribution = itinerary.extra_details.get("Map attribution", "").casefold()
        if "geoapify" in attribution:
            summary += '<div class="detail"><a href="https://www.geoapify.com/">Geoapify</a></div>'
        if "openstreetmap" in attribution:
            summary += (
                '<div class="detail"><a href="https://www.openstreetmap.org/copyright">'
                "OpenStreetMap contributors</a></div>"
            )
        headings = '<th scope="col">Day / Hotel / City</th>' + "".join(
            f'<th scope="col">{escape(column.heading)}</th>' for column in columns
        )
        return Template(assets.joinpath("page.html").read_text(encoding="utf-8")).substitute(
            title=escape(itinerary.trip_name or "Travel itinerary"),
            summary=summary,
            headings=headings,
            rows="".join(rows),
            stylesheet=assets.joinpath("style.css").read_text(encoding="utf-8"),
            payload=json.dumps({"version": 1, "itinerary": itinerary.to_dict()})
            .replace("&", "\\u0026")
            .replace("<", "\\u003c")
            .replace(">", "\\u003e"),
        )
