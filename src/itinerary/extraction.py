"""Reconstruct typed itineraries from Thea-generated HTML.

The versioned embedded JSON is authoritative; loading requires no model,
document conversion, layout interpretation or network access.
"""

from pathlib import Path

from itinerary.models import Itinerary
from itinerary.rendering import ItineraryHtmlReader


def extractItinerary(path: str) -> Itinerary:
    """Load an HTML/HTM artifact and validate its embedded itinerary class data.

    Other file formats and HTML without a supported Thea payload fail explicitly.
    """
    source = Path(path).expanduser()
    if source.suffix.lower() not in {".html", ".htm"}:
        raise ValueError("Use Thea-generated itinerary HTML (.html or .htm).")
    return ItineraryHtmlReader.read(source.read_text(encoding="utf-8-sig"))
