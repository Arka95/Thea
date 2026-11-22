"""Connect shared CLI/MCP arguments to itinerary services and generated artifacts.

Adapters resolve configured output locations, read endpoint credentials and
invoke extraction, enrichment, rendering or matching. Exclusive file creation
protects existing outputs, and successful HTML export triggers JSON cleanup.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from uuid import uuid4

from itinerary.browser_search import PlaywrightMcpWebSearch
from itinerary.enrichment import ItineraryEnricher
from itinerary.extraction import ItineraryExtractor, OpenAICompatibleTextBackend
from itinerary.matching import ItineraryMatcher, MediaCapture
from itinerary.models import Itinerary
from itinerary.rendering import ItineraryHtmlRenderer
from utils.settings import get_location_accuracy_offset, resolve_data_dir

logger = logging.getLogger("thea")


def load_itinerary(path: str) -> Itinerary:
    """Read UTF-8 JSON and reconstruct its validated itinerary models for reuse."""
    with Path(path).expanduser().open(encoding="utf-8-sig") as handle:
        return Itinerary.from_dict(json.load(handle))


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


def _backend(args, *, model: str | None = None):
    """Create a text-backend adapter from endpoint arguments and an environment credential."""
    return OpenAICompatibleTextBackend(
        model=model if model is not None else args.model,
        base_url=args.base_url,
        api_key=os.environ.get(args.api_key_env),
        timeout_sec=args.timeout_sec,
    )


def load_caption_itinerary(args) -> Itinerary:
    """Load supplied JSON or extract a document into the captioner's typed context.

    Document extraction uses the selected text model on the caption endpoint
    and keeps its structured result in memory for the entire caption batch.
    """
    if Path(args.itinerary).suffix.lower() == ".json":
        return load_itinerary(args.itinerary)
    return ItineraryExtractor(
        _backend(args, model=args.itinerary_model or args.model)
    ).extractItinerary(
        args.itinerary,
        start_date=args.itinerary_start_date,
        timezone=args.itinerary_timezone,
    )


def cmd_extractitinerary(args, config):
    """Run document extraction and save its typed result as reusable JSON.

    The response includes both the artifact path and structured fields so CLI
    and MCP callers can continue with rendering, enrichment or matching.
    """
    output = _output_path(args.output_path, ".json")
    itinerary = ItineraryExtractor(_backend(args)).extractItinerary(
        args.path,
        start_date=args.start_date,
        timezone=args.timezone,
    )
    _save(output, str(itinerary))
    return {"output": str(output), "itinerary": itinerary.to_dict()}


def cmd_exportitinerary(args, config):
    """Write rendered HTML, then remove its intermediate source JSON.

    Cleanup runs after successful persistence. Deletion errors become warning
    logs so the completed HTML remains a successful export result.
    """
    output = _output_path(args.output_path, ".html")
    itinerary = load_itinerary(args.path)
    _save(output, ItineraryHtmlRenderer().render(itinerary))
    try:
        Path(args.path).expanduser().unlink(missing_ok=True)
    except OSError as error:
        logger.warning("Itinerary JSON cleanup failed (%s).", type(error).__name__)
    return {"output": str(output)}


def cmd_enrichitinerary(args, config):
    """Load a trip, generate sourced web suggestions and save the enriched JSON.

    Playwright supplies public search snippets through the workspace MCP config.
    The text endpoint interprets those snippets into separately cited suggestions.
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
