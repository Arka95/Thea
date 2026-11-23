"""Expose shared itinerary models and generated-HTML loading.

These imports provide one package-level API for building typed trips and
loading them from generated HTML. Enrichment, matching and rendering services
consume the same models through their respective modules.
"""

from itinerary.enrichment import enrichFromDirectory
from itinerary.extraction import extractItinerary
from itinerary.models import (
    Itinerary,
    ItineraryActivity,
    ItineraryDay,
)

__all__ = [
    "Itinerary",
    "ItineraryActivity",
    "ItineraryDay",
    "enrichFromDirectory",
    "extractItinerary",
]
