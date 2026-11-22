"""Connect recorded video observations with geographically compatible itinerary entries.

The capture adapter reads indexed timestamps and coordinates. The matcher converts the
timestamp into the trip's local date and period, then compares planned locations
using great-circle distance. Match results carry candidates and selection status
for downstream caption context.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo

from itinerary.models import PERIODS, Itinerary, JsonModel, validate_coordinates


@dataclass(frozen=True)
class MediaCapture:
    """Represent the indexed recording timestamp and coordinates for a video.

    Optional values carry metadata availability into the matcher, which uses
    that information to report whether a recording can be associated with a plan.
    """

    captured_at: datetime | None
    coordinates: tuple[float, float] | None

    @classmethod
    def from_video(cls, path: str, capture_timezone: str | None = None) -> MediaCapture:
        """Read capture fields from the video's existing SQLite catalogue record.

        A supplied timezone resolves offset-free recording times. DST fold
        comparison identifies wall times that need a more specific UTC offset.
        """
        from tools.catalogue import indexed_videos

        video = indexed_videos(path)[0]
        raw_time = video.creation_time
        try:
            captured_at = datetime.fromisoformat(raw_time) if raw_time else None
        except (ValueError, TypeError):
            captured_at = None
        if captured_at and captured_at.tzinfo is None and capture_timezone:
            # Different fold offsets identify a repeated or skipped local wall time.
            zone = ZoneInfo(capture_timezone)
            first = captured_at.replace(tzinfo=zone, fold=0)
            second = captured_at.replace(tzinfo=zone, fold=1)
            captured_at = first if first.utcoffset() == second.utcoffset() else None
        coordinates = (
            (video.latitude, video.longitude)
            if video.latitude is not None and video.longitude is not None
            else None
        )
        return cls(captured_at, validate_coordinates(coordinates))


@dataclass
class ItineraryMatch(JsonModel):
    """Describe candidate selection using a status, reason and matching entries.

    The structured result exposes successful associations, ambiguous candidates
    and metadata gaps to both interactive callers and caption generation.
    """

    status: str
    reason: str
    candidates: list[dict] = field(default_factory=list)
    itinerary_context: dict | None = None

    def caption_context(self) -> str | None:
        """Format a unique planned match as visually qualified caption context."""
        if self.status != "matched":
            return None
        return (
            "The following planned itinerary entry matches indexed date and coordinate vicinity. "
            "time_of_day is the planned period, not a matching requirement or verified activity time. "
            "recorded_time_of_day comes from the recording. The complete matching day is "
            "provided as background; other planned stops are not confirmed visits. "
            "It is context, not proof of attendance or a landmark identification. "
            "Use it only when consistent with visible frames. Do not assert unseen activities. "
            "Base-location proximity does not confirm individual stops in a travel route.\n"
            + str(self)
        )


def distance_km(first, second) -> float:
    """Apply the haversine formula to latitude/longitude pairs and return kilometres."""
    lat1, lon1 = map(math.radians, first)
    lat2, lon2 = map(math.radians, second)
    value = math.sin((lat2 - lat1) / 2) ** 2 + (
        math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 6371.0088 * 2 * math.asin(math.sqrt(min(1.0, max(0.0, value))))


def time_of_day(hour: int) -> str:
    """Map a local hour to morning 05-12, afternoon 12-17, evening 17-22 or night."""
    if 5 <= hour < 12:
        return "morning"
    if 12 <= hour < 17:
        return "afternoon"
    if 17 <= hour < 22:
        return "evening"
    return "night"


class ItineraryMatcher:
    """Associate a recording with the closest planned location on its local date.

    Activity coordinates provide stop-specific matches; day-base coordinates
    support days without activity-level places. Periods are reference information,
    not exclusion gates. Equally close locations remain ambiguous.
    """

    def __init__(self, location_accuracy_offset: float = 10.0):
        """Validate and store the positive kilometre radius used for geographic selection."""
        if type(location_accuracy_offset) not in (int, float) or not (
            math.isfinite(location_accuracy_offset) and location_accuracy_offset > 0
        ):
            raise ValueError("location_accuracy_offset must be a positive finite kilometre radius.")
        self.radius_km = location_accuracy_offset

    def match(self, itinerary: Itinerary, capture: MediaCapture) -> ItineraryMatch:
        """Find the closest documented location on the capture's date within the GPS radius.

        Recording metadata is checked first. Eligible activities or day-base
        entries are then distance-filtered, with selection status determined by
        the number of remaining candidates.
        """
        if not itinerary.timezone:
            return ItineraryMatch("missing_metadata", "Itinerary timezone is required.")
        if capture.captured_at is None or capture.captured_at.utcoffset() is None:
            return ItineraryMatch(
                "missing_metadata",
                "Timezone-aware indexed recording time is required; run index --probe "
                "or supply capture_timezone for an indexed local timestamp.",
            )
        coordinates = validate_coordinates(capture.coordinates)
        if coordinates is None:
            return ItineraryMatch(
                "missing_metadata",
                "Indexed latitude/longitude are required; run index --probe first.",
            )
        local_time = capture.captured_at.astimezone(ZoneInfo(itinerary.timezone))
        period = time_of_day(local_time.hour)
        candidates = []
        for day in itinerary.days:
            if day.date != local_time.date():
                continue
            activities = [item for item in day.activities if item.description.strip()]
            period_plan = getattr(day, period).strip()
            entries = (
                [
                    (
                        item.description,
                        item.location_name,
                        item.coordinates,
                        "activity",
                        item.time_of_day,
                    )
                    for item in activities
                ]
                if activities
                else [
                    (
                        period_plan
                        or day.summary.strip()
                        or "\n".join(getattr(day, name) for name in PERIODS if getattr(day, name)),
                        day.location_base_name,
                        day.location_base_coordinates,
                        "base",
                        period if period_plan else None,
                    )
                ]
            )
            represented = {item.location_name for item in activities}
            descriptions = [(name, getattr(day, name)) for name in PERIODS] + [(None, day.summary)]
            for lookup in itinerary.enrichment:
                if (
                    lookup.kind != "place_lookup"
                    or lookup.day_number != day.day_number
                    or not lookup.location_name
                    or lookup.location_name in represented
                ):
                    continue
                mentions = [
                    (name, text)
                    for name, text in descriptions
                    if lookup.location_name.casefold() in text.casefold()
                ]
                if mentions:
                    planned_period, description = mentions[0]
                    entries.append(
                        (
                            description,
                            lookup.location_name,
                            None,
                            "activity",
                            planned_period,
                        )
                    )
                    represented.add(lookup.location_name)
            for description, location, point, scope, planned_period in entries:
                lookups = (
                    [
                        item
                        for item in itinerary.enrichment
                        if item.kind == "place_lookup"
                        and item.day_number == day.day_number
                        and item.location_name == location
                        and item.coordinates is not None
                    ]
                    if point is None and location
                    else []
                )
                lookup_points = {item.coordinates for item in lookups}
                if point is None and len(lookup_points) == 1:
                    point = next(iter(lookup_points))
                if not point or not description:
                    continue
                distance = distance_km(coordinates, point)
                if distance <= self.radius_km:
                    candidates.append(
                        {
                            "day_number": day.day_number,
                            "date": day.date.isoformat(),
                            "time_of_day": planned_period,
                            "recorded_time_of_day": period,
                            "description": description,
                            "location_name": location,
                            "location_scope": scope,
                            "distance_km": round(distance, 3),
                            "location_source": "web_lookup" if lookups else "document",
                        }
                    )
        if not candidates:
            return ItineraryMatch("no_match", "No dated itinerary plan within the GPS radius.")
        closest = min(item["distance_km"] for item in candidates)
        candidates = [item for item in candidates if item["distance_km"] == closest]
        if len(candidates) > 1:
            return ItineraryMatch(
                "ambiguous",
                "Multiple itinerary locations are equally close.",
                candidates,
            )
        context = itinerary.to_dict()
        context["days"] = [
            day for day in context["days"] if day["day_number"] == candidates[0]["day_number"]
        ]
        context["enrichment"] = [
            item
            for item in context["enrichment"]
            if item["day_number"] == candidates[0]["day_number"] and item["kind"] == "place_lookup"
        ]
        return ItineraryMatch(
            "matched",
            "Closest planned location matches the recording date and GPS vicinity.",
            candidates,
            context,
        )
