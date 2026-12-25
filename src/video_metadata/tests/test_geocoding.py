"""
Unit tests for geocoding without loading the bundled city dataset.
"""

import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

from video_metadata.geocoding import (
    NullGeocoder,
    OfflinePlaceGazetteer,
    OfflineReverseGeocoder,
)


def test_null_geocoder_returns_none():
    g = NullGeocoder()
    assert g.country(37.98, 23.72) is None
    assert g.country(None, None) is None


def test_offline_geocoder_missing_coords_returns_none():
    # No lat/lon -> no lookup, no library load required.
    g = OfflineReverseGeocoder()
    assert g.country(None, None) is None
    assert g.country(37.98, None) is None


def test_folder_region_lookup_uses_admin2_without_inventing_video_coordinates(
    tmp_path, monkeypatch
):
    from video_metadata.catalogue import enrich_locale
    from video_metadata.models.video import Video

    (tmp_path / "rg_cities1000.csv").write_text(
        "lat,lon,name,admin1,admin2,cc\n"
        "34.165,77.584,Leh,Kashmir,Ladakh,IN\n"
        "34.557,76.126,Kargil,Kashmir,Ladakh,IN\n",
        encoding="utf-8",
    )
    country = SimpleNamespace(name="India", alpha_2="IN", alpha_3="IND")
    countries = MagicMock()
    countries.__iter__.return_value = [country]
    countries.get.return_value = country
    monkeypatch.setitem(
        sys.modules,
        "reverse_geocoder",
        SimpleNamespace(__file__=str(tmp_path / "__init__.py")),
    )
    monkeypatch.setitem(sys.modules, "pycountry", SimpleNamespace(countries=countries))
    gazetteer = OfflinePlaceGazetteer()
    hit = gazetteer.lookup("Ladakh")
    assert hit.country == "India" and hit.kind == "region"
    video = enrich_locale(Video(path=r"E:\2026 Ladakh\Drone\clip.mp4", name="clip.mp4"), gazetteer)
    assert (video.country, video.state) == ("India", "Ladakh")
    assert video.latitude is None and video.longitude is None
