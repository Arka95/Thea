"""Load the itinerary-based mock catalogue in ``resources/mock_travel_videos.csv``.

The CSV holds 174 videos from real two-week itineraries for Japan, Vietnam,
Thailand, Bali, South Korea and Malaysia: two clips per activity. Each row has
every catalogue column, as indexing and captioning would store them:

* phone clips (``IMG_``) carry GPS, a caption description and tags;
* drone clips (``DJI_``) carry GPS and tags only, including "drone" and "aerial";
* action-camera clips (``GX01``) carry a description but no GPS;
* camera clips (``C``) carry neither GPS, description nor tags.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

from video_metadata.models.video import Video
from video_metadata.storage.sqlite_store import SQLiteStore

CSV_PATH = Path(__file__).with_name("resources") / "mock_travel_videos.csv"
_INTEGERS = {"size_bytes", "width", "height"}
_FLOATS = {"latitude", "longitude", "fps", "duration_sec"}


def load_rows() -> list[Video]:
    """Return the CSV rows as ``Video`` records; empty cells become ``None``."""
    with CSV_PATH.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    videos = []
    for row in rows:
        values = {key: (value if value != "" else None) for key, value in row.items()}
        for key in _INTEGERS & values.keys():
            values[key] = int(values[key]) if values[key] is not None else None
        for key in _FLOATS & values.keys():
            values[key] = float(values[key]) if values[key] is not None else None
        values["tags"] = json.loads(values["tags"] or "[]")
        videos.append(Video(**values))
    return videos


def save_rows(catalogue: Path) -> list[Video]:
    """Write the mock catalogue into ``catalogue`` and return its records."""
    videos = load_rows()
    with SQLiteStore(str(catalogue)) as store:
        for video in videos:
            store.save(video)
    return videos
