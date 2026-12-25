"""Prevent native command units from touching the user's catalogue or datasets."""

from types import SimpleNamespace

import pytest


@pytest.fixture(autouse=True)
def catalogue_path(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setattr("utils.settings.resolve_data_dir", lambda source: str(data))
    monkeypatch.setattr("cli.commands.resolve_data_dir", lambda source: str(data))
    monkeypatch.setattr("itinerary.operations.resolve_data_dir", lambda source: str(data))
    monkeypatch.setattr("video_metadata.walkdir.run_ffprobe", lambda path: None)
    monkeypatch.setattr(
        "video_metadata.walkdir.default_geocoder",
        lambda: SimpleNamespace(country=lambda latitude, longitude: None),
    )
    monkeypatch.setattr(
        "video_metadata.catalogue.default_gazetteer", lambda: SimpleNamespace(lookup=lambda name: None)
    )
    monkeypatch.setattr("video_search.search.load_encoder", _no_search_model)
    return data / "video-index.sqlite3"


def _no_search_model(name):
    raise ImportError("Units never download the semantic search model.")
