"""Expose the shared itinerary models and document-extraction entry points.

These imports provide one package-level API for building typed trips and
extracting them from documents. Enrichment, matching and rendering services
consume the same models through their respective modules.
"""

from itinerary.extraction import ItineraryExtractor, extractItinerary
from itinerary.models import (
    Itinerary,
    ItineraryActivity,
    ItineraryDay,
    ItineraryEnrichment,
)

__all__ = [
    "Itinerary",
    "ItineraryActivity",
    "ItineraryDay",
    "ItineraryEnrichment",
    "ItineraryExtractor",
    "extractItinerary",
]
