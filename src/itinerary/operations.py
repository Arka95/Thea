"""Connect shared CLI/MCP arguments to itinerary services and generated artifacts.

Adapters resolve configured output locations, read endpoint credentials and
invoke extraction, enrichment, rendering or matching. Exclusive file creation
protects existing outputs, and successful HTML export triggers JSON cleanup.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

from itinerary.browser_search import PlaywrightMcpWebSearch
from itinerary.enrichment import ItineraryEnricher
from itinerary.extraction import extractItinerary
from itinerary.matching import ItineraryMatcher, MediaCapture
from itinerary.models import Itinerary, parse_date
from itinerary.places import resolve_itinerary_places
from itinerary.rendering import ItineraryHtmlRenderer
from itinerary.text_backend import OpenAICompatibleTextBackend
from utils.settings import get_location_accuracy_offset, resolve_data_dir

logger = logging.getLogger("thea")


def load_itinerary(path: str) -> Itinerary:
    """Load generated HTML or structured JSON into validated models without inference."""
    source = Path(path).expanduser()
    if source.suffix.lower() in {".html", ".htm"}:
        return extractItinerary(path)
    if source.suffix.lower() != ".json":
        raise ValueError("Use Thea-generated HTML or structured itinerary JSON.")
    return resolve_itinerary_places(
        Itinerary.from_dict(json.loads(source.read_text(encoding="utf-8-sig")))
    )


def _output_path(path: str | None, suffix: str) -> Path:
    """Resolve a supplied destination or unique data-directory filename and check availability."""
    if path:
        result = Path(path).expanduser().resolve()
    else:
        result = Path(resolve_data_dir(".")) / "itineraries" / f"{uuid4().hex}{suffix}"
    if result.suffix.lower() != suffix:
        raise ValueError(f"output_path must end in {suffix}.")
    if result.exists():
        raise FileExistsError(f"Output already exists: {result}")
    return result


def _save(path: Path, text: str):
    """Create parent directories and persist UTF-8 text using exclusive file creation."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as handle:
        handle.write(text)


def _backend(args):
    """Create a text-backend adapter from endpoint arguments and an environment credential."""
    return OpenAICompatibleTextBackend(
        model=args.model,
        base_url=args.base_url,
        api_key=os.environ.get(args.api_key_env),
        timeout_sec=args.timeout_sec,
    )


def load_caption_itinerary(args) -> Itinerary:
    """Load generated HTML once for the complete caption batch without inference.

    HTML preserves the complete class payload and needs no text model. The same
    typed result stays in memory across the entire caption batch.
    """
    itinerary = extractItinerary(args.itinerary)
    start = parse_date(args.itinerary_start_date)
    if start:
        if itinerary.start_date and itinerary.start_date != start:
            raise ValueError("Supplied start date conflicts with the document.")
        itinerary.start_date = start
        for day in itinerary.days:
            expected = start + timedelta(days=day.day_number - 1)
            if day.date and day.date != expected:
                raise ValueError("Supplied start date conflicts with a documented day.")
            day.date = expected
    if args.itinerary_timezone:
        if itinerary.timezone and itinerary.timezone != args.itinerary_timezone:
            raise ValueError("Supplied timezone conflicts with the document.")
        itinerary.timezone = args.itinerary_timezone
    return Itinerary.from_dict(itinerary.to_dict())


def cmd_extractitinerary(args, config):
    """Return the embedded itinerary from generated HTML without creating an artifact."""
    return {"itinerary": extractItinerary(args.path).to_dict()}


def cmd_exportitinerary(args, config):
    """Write rendered HTML, then remove its intermediate source JSON.

    Cleanup runs after successful persistence. Deletion errors become warning
    logs so the completed HTML remains a successful export result.
    """
    output = _output_path(args.output_path, ".html")
    itinerary = load_itinerary(args.path)
    _save(output, ItineraryHtmlRenderer().render(itinerary))
    if Path(args.path).suffix.lower() == ".json":
        try:
            Path(args.path).expanduser().unlink(missing_ok=True)
        except OSError as error:
            logger.warning("Itinerary JSON cleanup failed (%s).", type(error).__name__)
    return {"output": str(output)}


def cmd_enrichitinerary(args, config):
    """Load a trip, fill activity/day details from web evidence and save new JSON.

    Playwright supplies public search snippets through the workspace MCP config.
    The text endpoint proposes additions applied directly to the typed itinerary.
    """
    output = _output_path(args.output_path, ".json")
    itinerary = load_itinerary(args.path)
    search = PlaywrightMcpWebSearch(args.browser_mcp_config, timeout_sec=30)
    enriched = ItineraryEnricher(search, _backend(args)).enrich(itinerary)
    _save(output, str(enriched))
    return {"output": str(output), "itinerary": enriched.to_dict()}


def cmd_matchitinerary(args, config):
    """Read indexed capture fields and return matches within the configured location radius."""
    itinerary = load_itinerary(args.itinerary)
    capture = MediaCapture.from_video(args.path, args.capture_timezone)
    return ItineraryMatcher(get_location_accuracy_offset()).match(itinerary, capture).to_dict()
