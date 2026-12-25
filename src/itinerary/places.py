"""Resolve documented references and optionally reverse-geocode indexed coordinates.

Google Maps place links take priority over coordinate pairs immediately beside
a named place. Geoapify and Nominatim adapters provide cached reverse lookups;
provider names never replace the original recording coordinates.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import threading
import time
from contextlib import closing
from html.parser import HTMLParser
from pathlib import Path
from typing import Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, unquote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from itinerary.models import Itinerary, validate_coordinates

_NUMBER = r"[+-]?\d+(?:\.\d+)?"
_PAIR = rf"({_NUMBER})\s*,\s*({_NUMBER})"

Coordinates = tuple[float, float]
logger = logging.getLogger("thea")
_NOMINATIM_LOCK = threading.Lock()
_NOMINATIM_LAST_REQUEST = float("-inf")


class ReverseGeocoder(Protocol):
    """Resolve unique recording coordinates into optional names without changing GPS values."""

    attribution: str

    def lookup(self, points: list[Coordinates]) -> dict[Coordinates, str | None]:
        """Return names keyed by the original latitude/longitude coordinates."""
        ...


class _NoGeocodingRedirects(HTTPRedirectHandler):
    """Keep API credentials and recording coordinates on their selected provider."""

    def redirect_request(self, request, response, code, message, headers, new_url):
        """Reject redirects instead of forwarding a lookup to another endpoint."""
        raise ValueError("Reverse-geocoding redirects are unsupported.")


def _geocoding_json(request: Request, timeout: float = 10):
    """Read bounded JSON from a provider without exposing credential-bearing errors."""
    try:
        with build_opener(_NoGeocodingRedirects()).open(request, timeout=timeout) as response:
            data = response.read(8 * 1024 * 1024 + 1)
        if len(data) > 8 * 1024 * 1024:
            raise ValueError("Reverse-geocoding response exceeded 8 MiB.")
        return json.loads(data)
    except HTTPError as error:
        raise RuntimeError(f"Reverse-geocoding HTTP failure ({error.code}).") from None
    except (URLError, OSError):
        raise RuntimeError("Reverse-geocoding transport failed.") from None


def _place_name(values: dict) -> str | None:
    """Select a supplied place/locality name, excluding URLs and coordinate-like delimiters."""
    for field in ("name", "city", "town", "village", "municipality", "county", "state", "country"):
        value = values.get(field)
        if (
            isinstance(value, str)
            and value.strip()
            and not re.search(r"https?://", value, re.IGNORECASE)
        ):
            return re.sub(r"[\[\]\r\n]+", " ", value).strip()
    return None


class _CachedReverseGeocoder:
    """Deduplicate requests and persist provider-specific lookup results in a local cache."""

    cache_batch_size = 1000

    def __init__(self, provider: str, cache_path: str | Path | None):
        """Store cache identity without accessing files or starting network requests."""
        self.provider = provider
        self.cache_path = Path(cache_path) if cache_path else None

    def lookup(self, points: list[Coordinates]) -> dict[Coordinates, str | None]:
        """Read cached names, resolve missing coordinates and atomically retain results."""
        points = list(dict.fromkeys(validate_coordinates(point) for point in points))
        if None in points:
            raise ValueError("Reverse geocoding requires coordinate pairs.")
        if not points:
            return {}
        from utils.settings import get_catalogue_path

        cache_path = self.cache_path or Path(get_catalogue_path()).with_name("places.sqlite3")
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(cache_path)) as connection, connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS places "
                "(provider TEXT, latitude REAL, longitude REAL, name TEXT, "
                "PRIMARY KEY (provider, latitude, longitude))"
            )
            result = {}
            for point in points:
                cached = connection.execute(
                    "SELECT name FROM places WHERE provider=? AND latitude=? AND longitude=?",
                    (self.provider, *point),
                ).fetchone()
                if cached is not None:
                    result[point] = cached[0]
            missing = [point for point in points if point not in result]
            for offset in range(0, len(missing), self.cache_batch_size):
                batch = missing[offset : offset + self.cache_batch_size]
                resolved = self._lookup_missing(batch)
                if set(resolved) != set(batch):
                    raise ValueError(
                        "Reverse-geocoding results do not match requested coordinates."
                    )
                connection.executemany(
                    "INSERT OR REPLACE INTO places VALUES (?,?,?,?)",
                    [(self.provider, *point, name) for point, name in resolved.items()],
                )
                connection.commit()
                result.update(resolved)
        return result


class GeoapifyReverseGeocoder(_CachedReverseGeocoder):
    """Resolve coordinates through Geoapify jobs in chunks of at most 1,000 unique points."""

    attribution = "Powered by Geoapify; \u00a9 OpenStreetMap contributors"
    endpoint = "https://api.geoapify.com/v1/batch/geocode/reverse"

    def __init__(
        self,
        *,
        api_key_env: str = "THEA_GEOAPIFY_API_KEY",
        cache_path: str | Path | None = None,
    ):
        """Read the selected environment credential and retain a durable English-name cache."""
        super().__init__("geoapify:en", cache_path)
        self._api_key = os.environ.get(api_key_env)
        if not self._api_key:
            raise ValueError(f"Set {api_key_env} before using Geoapify reverse geocoding.")

    def _lookup_missing(self, points: list[Coordinates]) -> dict[Coordinates, str | None]:
        """Submit sequential batch jobs, polling for at most two minutes per batch."""
        result = {}
        for offset in range(0, len(points), 1000):
            batch = points[offset : offset + 1000]
            query = urlencode({"apiKey": self._api_key, "lang": "en", "format": "json"})
            request = Request(
                f"{self.endpoint}?{query}",
                data=json.dumps([{"lat": lat, "lon": lon} for lat, lon in batch]).encode(),
                headers={"Content-Type": "application/json", "User-Agent": "Thea itinerary"},
            )
            deadline = time.monotonic() + 120
            response = _geocoding_json(request)
            job_id = response.get("id") if isinstance(response, dict) else None
            while isinstance(response, dict) and response.get("status") == "pending":
                if not isinstance(job_id, str) or not job_id:
                    raise ValueError("Geoapify returned no batch job ID.")
                remaining = deadline - time.monotonic()
                if remaining <= 5:
                    raise TimeoutError("Geoapify batch did not complete within 120 seconds.")
                time.sleep(5)
                query = urlencode({"apiKey": self._api_key, "id": job_id, "format": "json"})
                response = _geocoding_json(
                    Request(f"{self.endpoint}?{query}"), timeout=min(10, remaining - 5)
                )
            if not isinstance(response, list):
                raise TypeError("Geoapify returned an invalid batch result.")
            resolved = {}
            for row in response:
                query = row.get("query", {}) if isinstance(row, dict) else {}
                point = validate_coordinates((query.get("lat"), query.get("lon")))
                if point not in batch or point in resolved:
                    raise ValueError("Geoapify returned unexpected or duplicate query coordinates.")
                resolved[point] = _place_name(row)
            if len(resolved) != len(batch):
                raise ValueError("Geoapify returned an incomplete batch result.")
            result.update(resolved)
        return result


class NominatimReverseGeocoder(_CachedReverseGeocoder):
    """Resolve names sequentially with caching and a public-service-safe 15-second interval."""

    attribution = "\u00a9 OpenStreetMap contributors"
    cache_batch_size = 1

    def __init__(
        self,
        *,
        user_agent: str,
        cache_path: str | Path | None = None,
        endpoint: str = "https://nominatim.openstreetmap.org/reverse",
    ):
        """Require caller identification and permit switching the configured HTTPS service."""
        parts = urlsplit(endpoint)
        if (
            parts.scheme != "https"
            or not parts.hostname
            or parts.username
            or parts.password
            or parts.query
            or parts.fragment
        ):
            raise ValueError("Nominatim endpoint must be an uncredentialed HTTPS URL.")
        if not user_agent.strip():
            raise ValueError("Nominatim requires an identifying User-Agent.")
        super().__init__(f"nominatim:en:{endpoint}", cache_path)
        self.endpoint, self.user_agent = endpoint, user_agent

    def _lookup_missing(self, points: list[Coordinates]) -> dict[Coordinates, str | None]:
        """Resolve uncached points one at a time; no parallel or native batch requests."""
        global _NOMINATIM_LAST_REQUEST

        result = {}
        for latitude, longitude in points:
            query = urlencode(
                {
                    "lat": latitude,
                    "lon": longitude,
                    "format": "jsonv2",
                    "accept-language": "en",
                }
            )
            with _NOMINATIM_LOCK:
                delay = 15 - (time.monotonic() - _NOMINATIM_LAST_REQUEST)
                if delay > 0:
                    time.sleep(delay)
                try:
                    response = _geocoding_json(
                        Request(f"{self.endpoint}?{query}", headers={"User-Agent": self.user_agent})
                    )
                finally:
                    _NOMINATIM_LAST_REQUEST = time.monotonic()
            if not isinstance(response, dict):
                raise TypeError("Nominatim returned an invalid result.")
            if "error" in response:
                raise ValueError("Nominatim could not resolve the coordinate.")
            result[(latitude, longitude)] = _place_name(
                {**response.get("address", {}), "name": response.get("name")}
            )
        return result


def default_reverse_geocoder() -> ReverseGeocoder:
    """Choose Geoapify when configured, otherwise use the identified Nominatim adapter."""
    if os.environ.get("THEA_GEOAPIFY_API_KEY"):
        return GeoapifyReverseGeocoder()
    logger.warning("THEA_GEOAPIFY_API_KEY is not set; using Nominatim reverse geocoding.")
    return NominatimReverseGeocoder(user_agent="Thea itinerary/0.1")


def _is_google_maps(url: str) -> bool:
    """Recognize public Google Maps place/share hosts without accepting lookalike domains."""
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.username or parts.password:
        return False
    host = parts.hostname or ""
    if parts.port not in {None, 443}:
        return False
    if host in {"maps.app.goo.gl", "maps.google.com"}:
        return True
    if host == "goo.gl":
        return parts.path.startswith("/maps/")
    return bool(
        re.fullmatch(r"(?:www\.)?google\.(?:com|[a-z]{2}|co\.[a-z]{2}|com\.[a-z]{2})", host)
        and (parts.path == "/maps" or parts.path.startswith("/maps/"))
    )


def _map_coordinates(url: str) -> tuple[float, float] | None:
    """Read an explicit place pin, never a camera center, from a Google Maps URL."""
    if not _is_google_maps(url):
        return None
    decoded = unquote(url)
    pins = {
        validate_coordinates((float(latitude), float(longitude)))
        for latitude, longitude in re.findall(rf"!3d({_NUMBER})!4d({_NUMBER})", decoded)
    }
    if len(pins) > 1:
        raise ValueError("Google Maps link contains multiple place coordinates.")
    if pins:
        return pins.pop()
    query = parse_qs(urlsplit(url).query)
    if "query_place_id" in query or "destination_place_id" in query:
        return None
    for key in ("query", "q", "destination", "daddr"):
        for value in query.get(key, []):
            match = re.fullmatch(rf"\s*(?:loc:)?{_PAIR}\s*", value)
            if match:
                return validate_coordinates(tuple(map(float, match.groups())))
    return None


class _MapsRedirects(HTTPRedirectHandler):
    """Keep place-link resolution on recognized public Google Maps endpoints."""

    max_redirections = 5

    def redirect_request(self, request, response, code, message, headers, new_url):
        """Validate each redirect before any request is sent to its destination."""
        if not _is_google_maps(new_url):
            raise ValueError("Google Maps redirected outside supported Maps endpoints.")
        return super().redirect_request(request, response, code, message, headers, new_url)


class _MapsPage(HTMLParser):
    """Collect canonical place links from a bounded Google Maps response."""

    def __init__(self):
        """Initialize canonical/metadata URL collection without executing page content."""
        super().__init__(convert_charrefs=True)
        self.urls = []

    def handle_starttag(self, tag, attrs):
        """Retain only canonical and Open Graph URL metadata for the selected page."""
        values = dict(attrs)
        if tag == "link" and "canonical" in values.get("rel", "").split():
            self.urls.append(values.get("href", ""))
        elif tag == "meta" and values.get("property") == "og:url":
            self.urls.append(values.get("content", ""))


def google_maps_coordinates(url: str) -> tuple[float, float]:
    """Resolve explicit pin coordinates locally or through one bounded Maps request."""
    if not _is_google_maps(url):
        raise ValueError("Expected a supported HTTPS Google Maps location URL.")
    point = _map_coordinates(url)
    if point is not None:
        return point
    opener = build_opener(_MapsRedirects())
    with opener.open(
        Request(url, headers={"User-Agent": "Thea itinerary"}), timeout=10
    ) as response:
        final_url = response.geturl()
        if not _is_google_maps(final_url):
            raise ValueError("Google Maps returned an unsupported location page.")
        point = _map_coordinates(final_url)
        if point is not None:
            return point
        page = _MapsPage()
        page.feed(response.read(262_144).decode("utf-8", errors="replace"))
    points = {point for link in page.urls if (point := _map_coordinates(link)) is not None}
    if len(points) == 1:
        return points.pop()
    raise ValueError("Google Maps did not resolve one explicit place coordinate pair.")


def _angle(text: str, hemispheres: str) -> float | None:
    """Parse decimal degrees or degrees/minutes/seconds with an axis-correct hemisphere."""
    match = re.fullmatch(
        rf"\s*(?P<degrees>{_NUMBER})\s*"
        rf"(?:\u00b0\s*(?:(?P<minutes>\d+(?:\.\d+)?)\s*['\u2032]\s*"
        rf'(?:(?P<seconds>\d+(?:\.\d+)?)\s*["\u2033]\s*)?)?)?'
        r"(?P<hemisphere>[NSEW])?\s*",
        text,
        flags=re.IGNORECASE,
    )
    if not match:
        return None
    degrees = float(match["degrees"])
    minutes, seconds = float(match["minutes"] or 0), float(match["seconds"] or 0)
    if minutes >= 60 or seconds >= 60:
        raise ValueError("Coordinate minutes and seconds must be less than 60.")
    hemisphere = (match["hemisphere"] or "").upper()
    if hemisphere and hemisphere not in hemispheres:
        raise ValueError("Coordinate hemisphere does not match the latitude/longitude axis.")
    if hemisphere in {"N", "E"} and match["degrees"].startswith("-"):
        raise ValueError("Coordinate sign conflicts with its hemisphere.")
    if hemisphere in {"S", "W"} and match["degrees"].startswith("+"):
        raise ValueError("Coordinate sign conflicts with its hemisphere.")
    magnitude = abs(degrees) + minutes / 60 + seconds / 3600
    return -magnitude if degrees < 0 or hemisphere in {"S", "W"} else magnitude


def adjacent_coordinates(name: str, text: str) -> tuple[float, float] | None:
    """Bind adjacent decimal/DMS coordinate pairs to the exact documented place name."""
    pattern = (
        rf"(?<!\w){re.escape(name)}(?!\w)[^\S\r\n]*"
        r"(?:\(([^()\[\]\r\n]*)\)|\[([^()\[\]\r\n]*)\])"
    )
    points = set()
    for match in re.finditer(pattern, text, flags=re.IGNORECASE):
        pair = next(value for value in match.groups() if value is not None).split(",")
        if len(pair) != 2:
            continue
        latitude, longitude = _angle(pair[0], "NS"), _angle(pair[1], "EW")
        if latitude is not None and longitude is not None:
            points.add(validate_coordinates((latitude, longitude)))
    if len(points) > 1:
        raise ValueError("A documented place has conflicting adjacent coordinate pairs.")
    return points.pop() if points else None


def description_coordinates(text: str) -> list[tuple[float, float]]:
    """Read distinct documented coordinate pairs without persisting parsed place records."""
    points = []
    for match in re.finditer(r"\(([^()\[\]\r\n]*)\)|\[([^()\[\]\r\n]*)\]", text):
        pair = next(value for value in match.groups() if value is not None).split(",")
        if len(pair) != 2:
            continue
        latitude, longitude = _angle(pair[0], "NS"), _angle(pair[1], "EW")
        if latitude is not None and longitude is not None:
            point = validate_coordinates((latitude, longitude))
            if point not in points:
                points.append(point)
    return points


def description_locations(text: str) -> dict[str, tuple[float, float]]:
    """Derive case-insensitively grouped names from adjacent coordinate references."""
    locations = {}
    names = {}
    previous_end = 0
    for match in re.finditer(r"\([^()\[\]\r\n]*\)|\[[^()\[\]\r\n]*\]", text):
        points = description_coordinates(match.group())
        if not points:
            continue
        prefix = text[previous_end : match.start()]
        name = re.split(r"[\n;:\u2192]|\bvia\b", prefix, flags=re.IGNORECASE)[-1].strip()
        name = re.sub(
            r"^(?:(?:visit|explore|and|then)\s+|stop\s+at\s+|arrive\s+in\s+)",
            "",
            name,
            flags=re.IGNORECASE,
        ).strip()
        previous_end = match.end()
        if not name:
            continue
        key = names.setdefault(name.casefold(), name)
        if key in locations and locations[key] != points[0]:
            raise ValueError("A documented place has conflicting adjacent coordinate pairs.")
        locations[key] = points[0]
    return locations


def normalize_description(text: str, resolved_urls: dict | None = None) -> str:
    """Replace source links with plain names and bracketed coordinates, retaining no URLs."""
    resolved_urls = {} if resolved_urls is None else resolved_urls

    def replace_link(match):
        name, url, suffix = match["name"], match["url"], match["suffix"] or ""
        if _is_google_maps(url):
            if url not in resolved_urls:
                resolved_urls[url] = google_maps_coordinates(url)
            latitude, longitude = resolved_urls[url]
            try:
                remaining = "" if description_coordinates(suffix) else suffix
            except ValueError:
                remaining = ""
            return f"{name} [{latitude}, {longitude}]{remaining}"
        points = description_coordinates(suffix)
        if points:
            latitude, longitude = points[0]
            return f"{name} [{latitude}, {longitude}]"
        return name + suffix

    text = re.sub(
        r"\[(?P<name>[^\]\r\n]+)\]\((?P<url>https?://[^\s)]+)\)"
        r"(?P<suffix>[ \t]*(?:\([^()\r\n]*\)|\[[^\[\]\r\n]*\]))?",
        replace_link,
        text,
        flags=re.IGNORECASE,
    )

    def replace_url(match):
        url = match.group().rstrip(".,;")
        punctuation = match.group()[len(url) :]
        if _is_google_maps(url):
            if url not in resolved_urls:
                resolved_urls[url] = google_maps_coordinates(url)
            latitude, longitude = resolved_urls[url]
            return f"[{latitude}, {longitude}]{punctuation}"
        return punctuation

    return re.sub(r"https?://[^\s<>\]\)]+", replace_url, text, flags=re.IGNORECASE).strip()


def resolve_itinerary_places(itinerary: Itinerary) -> Itinerary:
    """Normalize source references directly in descriptions before JSON or caption use."""
    resolved_urls = {}
    for day in itinerary.days:
        for activity in day.activities:
            activity.description = normalize_description(activity.description, resolved_urls)
    itinerary.extra_details = {
        key: normalize_description(value, resolved_urls)
        for key, value in itinerary.extra_details.items()
    }
    return itinerary
